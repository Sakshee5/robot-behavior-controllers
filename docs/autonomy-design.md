# Autonomy with concurrent behaviors

Design proposal for Companion and other profiles. The examples below describe proposed settings. The current implementation still uses one ticket and a periodic idle choice.

Remove the global 12-second idle draw. Let each profile define what creates a choice, which actions can satisfy it, and when the robot has had enough. The same engine can serve a duck that explores, a lamp that looks around, or a profile that stays still until something happens.

## One decision can last thousands of ticks

At 50 Hz, a 20-second walk spans 1,000 updates. It needs one start request. The brain can still notice a ball, update energy, or choose an independent action during that walk.

Pollen's [drive loop](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/main.rs#L1053-L1095) sends continuous movement targets and separately checks whether soccer needs switching. Its [brain](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/brain.rs#L1933-L2045) uses the previous state to influence the next choice. Here the adapter handles continuous movement. The controller can keep its existing tick rate.

## From motivation to action

1. Integrate rates using elapsed time and timestamped activity facts. Apply costs once per actual operation, including human and scheduled work. Pause costs when motion yields. A goal wrapping a search pays for the current step once.
2. Open one choice when a drive crosses a threshold, a fresh encounter arrives, or a configured activity ends. Evaluate initial conditions once at launch. A steady high value keeps the same choice open. A stable profile can remain quiet indefinitely.
3. Filter the profile's enabled, delegated options by readiness, current evidence, simulated fatigue and human stops. If nothing qualifies, stay still. A temporary blocker can leave a choice waiting. A stale sighting or withdrawn motivation closes it.
4. Pick once among eligible alternatives for the same purpose. Use a weighted random choice when there are several. A profile can offer staying still as an explicit alternative. A deliberate decline consumes that opportunity. A blocked choice keeps its preference order until conditions change.
5. Consider other purposes in the same tick. Submit each compatible winner once. Keep the ticket from submission through preparation, running, suspension and cleanup. A paused run is still owned. Never issue another start just because its operation is temporarily inactive.
6. On completion, update memory and consume the opportunity. A drive rearms after dropping below its reset level. An encounter rearms on observed absence. A failed search may have an explicit retry delay. A high drive alone cannot immediately restart a failed run.

Use a small record per open choice with its rule, occurrence number, evidence, selected option, blockers and optional ticket. An occurrence number changes only on a new opportunity. Keep at most one open occurrence per rule by default and coalesce repeated evidence. Map accepted requests to their exact root run IDs. A reused run or a replacement owned by another requester never grants cancellation rights.

Make boredom and cooldown optional. If a walk lowers curiosity from 80% to 30% and curiosity recovers at 0.003 per second, it takes about 167 seconds to reach 80% again. That already spaces out walks. Use a retry delay for a failed search that leaves playfulness high, or activity-specific memory when repeated play remains a problem.

## Resource conflicts

The [autonomy handler](../src/behavior_controllers/behaviors/autonomy/handler.py) currently tracks one ticket and gates idle choices on a globally idle robot. Replace both restrictions. Keep the [resource manager](../src/behavior_controllers/runtime/resource_manager.py) as the sole authority for claims, loans, optional operations and cleanup.

| Situation | Decision |
| --- | --- |
| Two options satisfy the same curiosity trigger | Pick one, even if both could physically run. |
| Two independent triggers use compatible resources | Admit both, including shared reads. |
| Two new winners need the same exclusive resource | Give foreground work precedence. Among background choices use profile preference, then waiting time, then a stable rule ID. Retain the loser only while its evidence and motivation hold. |
| A committed action already owns the resource | Let it finish by default. Reconsider on release. New motivation alone cannot cancel it. |
| Soccer wants the legs while Wander holds them optionally | Allow the existing yield mechanism. A requested walk can resume. Recheck an autonomous walk's purpose before resuming it. |
| A declared loan is possible | Follow the runtime's existing permission and handoff rules. |

For example, [Companion's manifest](../profiles/microduck/companion.manifest.json) gives both Wander and Curious Chirp write access to the head and legs. Chirp also needs the speaker. Walking would have to yield for that expression. A sound using only an available speaker could play during the walk.

Expose a read-only admission check through the behavior context. Extract the decision portion of resource acquisition so preview and acquisition share the same rules. Include pending claims, concurrency limits and the optional operation needed to produce motion. Preview must never stop a run or suspend a lender. During serialized dispatch, recheck each candidate against earlier admissions in that tick. A preview cannot reserve a resource.

If a race still causes a busy rejection, record the blocker and wait for a relevant ownership or availability change. Revalidate the original evidence before trying again. Do not retry on every tick. An accepted ticket already waiting for acquisition needs no further submission. Surface permanent configuration failures separately.

## Profile example

This example proposes two choices for Companion. The profile must enable the referenced behaviors and delegate the selectable actions to autonomy.

```yaml
choices:
  explore:
    trigger: {drive: curiosity, above: 0.80, rearm_below: 0.60}
    require: {energy_at_least: 0.40}
    options:
      - behavior: wander
        weight: 3
        stop_when: {drive: curiosity, below: 0.30}
      - behavior: ponder
        weight: 1
  react_to_ball:
    trigger: {source: detect_ball, event: ball_detected}
    require: {energy_at_least: 0.35, playfulness_at_least: 0.40}
    options:
      - behavior: play_soccer
        weight: 1
        stop_when: {drive: playfulness, below: 0.20}
effects:
  wander:
    while_running: {curiosity: -0.015, energy: -0.009}
  ponder:
    on_success: {curiosity: -0.45}
  play_soccer:
    while_running: {playfulness: -0.01, energy: -0.014}
preferences:
  - {after_success: cheer, favor: ponder, multiplier: 2, within_s: 10}
recovery: {enter_energy: 0.20, leave_energy: 0.60}
```

The preference doubles Ponder's weight for ten seconds after a successful Cheer, only when Ponder is already eligible. To offer a gesture immediately after play, declare a separate completion trigger. Use the last relevant outcome for that choice, so an unrelated sound ending cannot overwrite movement history. Validate references against the selected profile at launch. Another profile can omit Ponder and its rules entirely.

Recovery stops only the brain's own affected actions and inhibits new autonomous motion until energy recovers. It leaves perception and voice available. Physical limits and device sleep remain runtime responsibilities.

## One movement, several reasons to stop

| Request | Who decides when it ends? |
| --- | --- |
| “Go wander” | The person can stop it. Motion failure and device constraints still apply. |
| Explore out of curiosity | The brain stops its own walk once curiosity is satisfied or recovery starts. |
| Look for a ball out of playfulness | The brain can end its own search when interest fades. A confirmed sighting advances the goal to play. |
| “Find the ball” | The search goal stops walking on a sighting, confirms sustained visibility, and ends with a result or a timeout. |
| “Find the ball and play” | One cancellable soccer goal owns the search and play phases. It checks visibility again before play. |

Keep the distinction between an operation and its goal. The existing [search handler](../src/behavior_controllers/behaviors/soccer/behavior.py) already reuses the adapter's Wander operation. A reusable search step must support stopping on a tentative sighting, resuming after a false alarm, enforcing a deadline and reporting confirmed success. Preserve the current handler until composition can express those semantics. Use detector state for the search. The current detector intentionally suppresses spontaneous play events during a search.

For Companion, a separate drive rule could offer a search when playfulness crosses 90% and fresh camera data confirms the ball is absent. Keep the 25-second search limit. A declined encounter must first reset through three observed seconds of absence. Missing camera data cannot reset it. If a search times out, report that the duck did not confirm a sighting. The search cannot establish that there is no ball in the apartment.

All runs can affect drives. Only autonomous runs inherit motivational stop conditions. Ball interest applies to a soccer goal, never to an unrelated walk. An explicit human cancellation of autonomous soccer blocks autonomous search and play for five minutes. Voice, Studio, API and permitted routines can still request work. Keep that deadline through manual restarts. Expiry alone never creates a new ball encounter.

## Contract changes and verification

- Extend the autonomy settings schema with named choices, trigger and rearm conditions, alternatives, effects, preferences and stop rules. Keep robot-specific drive names out of the shared behavior definition.
- Remove `idle_interval_s` and Studio's countdown together. Replace the single owned ticket with per-choice tracking. Preserve human and scheduled priority over conflicting background work, including requests submitted in the same tick.
- Reuse existing behavior arguments, execution type, results, activity facts and resolved claims. Add a runtime admission query and structured reasons for waiting. Use a separate composition extension only when a second search goal needs it.
- In Studio show multiple pending and running activities, the trigger for each, its owner, actual operation status, blockers and stop condition. Record decisions on transitions.
- Replay the same timestamped inputs at 1 Hz and 50 Hz with a seeded random source. For sustained evidence, expect the same choice and request count within one tick of the threshold crossing. Short camera encounters need their original timestamped samples, even when decisions are evaluated slowly.
- Test a sustained high drive, two compatible starts, two conflicting starts, a stale sighting while blocked, a same-tick human request, optional motion yielding and resuming, a failed search, a cancelled search and an unrelated manual walk. Verify a second profile without soccer or voice.
