# Drive-based autonomy and human control

**Goal** — A robot can initiate purposeful activity without a voice session or scheduler. People can tell why it acted, stop it, and ask it to resume. The same behavior and resource contracts apply to every requester.

**Baseline** — `feature/microduck-camera-soccer` at `9ee1006`. Checked items have implementation or test evidence. Open items are planned work. Update this file in the same change as each milestone, with the verifying test or trace. The next implementation step is **1**.

## What Pollen actually does

Verified against the installed [MicroDuck source at 40f02ee](https://github.com/pollen-robotics/microduck/tree/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src). The line references below also work in the local WSL checkout under `~/microduck/autod/src`.

| Question | Observed behavior |
| --- | --- |
| What runs at 50 Hz? | The default loop samples the world and advances the current state using elapsed time. It can emit continuous targets and one-shot events. Busy skills freeze most brain updates. See [main.rs lines 737–1081](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/main.rs#L737-L1081) and `brain.rs:732–808`. |
| What makes it switch? | The initial Chill lasts 3 seconds. Later Chill bouts last 3–7 seconds. A walk can finish on arrival, lack of progress, or a time limit. At a transition, the previous state, energy, surroundings, and randomness shape the next choice. See [brain.rs lines 1833–2045](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/brain.rs#L1833-L2045). |
| What can happen sooner? | Petting and an eligible laser sighting can interrupt. Hearing a voice can schedule a chirp after 0.35–0.8 seconds, with a 4-second reply cooldown. These are separate reactions. See `brain.rs:882–952`. |
| Why seek a ball? | After the first 60 seconds of brain time, with energy above 35% and retry allowed, the general selection pool can include BallPlay with weight `0.08 × (1 − ball_boredom) × energy`. This is a relative weight. Choosing it turns on soccer search in `robotd`. A sighting is not a prerequisite. See `brain.rs:564–569, 1569–1593, 2000–2036`. |
| Why stop or retry? | Search lasts up to 20 seconds. Misses back off from 3 to 30 minutes. After finding the ball, loss, kick count, time or fatigue can end play. The next break is a random 4–8 minutes multiplied by `1 + ball_boredom`. See [brain.rs lines 1472–1535](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/brain.rs#L1472-L1535). |
| What about human control? | Gamepad input makes autonomy yield and stop its own soccer game. After a one-second grace period the brain re-enters Chill, preserving energy and exploration memory. See `main.rs:876–918` and `brain.rs:716–730`. |

Pollen uses a randomized state machine with energy, memory, events and local timers. Our named curiosity and playfulness drives, immediate ball-sighting route, and five-minute human stop are Companion design choices. We use the HRI runtime to execute actions. Running a second autonomous motor controller alongside it would create competing owners.

## Architecture to preserve

```mermaid
flowchart LR
    Perception -->|direct reaction| Request
    Perception -->|observation| Autonomy
    Drives --> Autonomy
    Autonomy -->|background| Request
    Studio -->|explicit| Request
    Voice -->|explicit| Request
    Scheduler -->|automatic| Request
    Scheduler -->|reminder| Voice
    Request --> Runtime[Lifecycle and resource arbitration]
    Runtime --> Behavior[Behavior and children]
    Behavior -->|confirmed activity facts| Drives
    Behavior -->|optional context| Voice
```

- [x] Profiles choose direct or autonomy-gated reactions. Microduck ships only Companion, which routes ball sightings through autonomy. [Direct reaction tests](tests/test_soccer.py) use its inventory without voice or autonomy.
- [x] Independent requests carry origin and authority. Children inherit the root's authority. The runtime owns acquisition, loans, suspension, interruption and cleanup.
- [x] [Brain](src/behavior_controllers/behaviors/autonomy/brain.py) applies configured drive effects from actual behavior transitions, including human-initiated actions. Pausing stops continuous effects. The LLM has no drive-editing tool.
- [x] [Companion](profiles/microduck/companion.yaml) supports local Wander, visible-ball soccer, and a bounded search that hands off to play under one cancellable root.

## 1. Make drives initiate decisions

**Gap** — I introduced a 12-second quiet period in `2edd662` to space out choices. In `9ee1006` it became a global idle interval plus separate gesture quiet periods. The [service](src/behavior_controllers/behaviors/autonomy/handler.py) advances drives continuously, but an idle threshold crossing still waits for the next draw. A weighted draw can also start an activity before its threshold.

- [ ] Write failing fake-clock tests before changing the policy. With curiosity at 0.70, recovery of 0.003/s and a test threshold of 0.90, an otherwise idle robot should request Wander on the first eligible tick at or after 66.67 seconds. Verify this at multiple tick rates and with voice disabled.
- [ ] Give the profile distinct ways to specify a drive crossing, a perception event, and a behavior-specific completion or rest condition. Separate a hard start threshold from a weight used to choose among eligible actions. Keep all robot-specific names and tuning in profiles.
- [ ] Evaluate these conditions in the existing controller loop. Remove `idle_interval_s`, the periodic idle draw and its countdown together. Preserve optional quiet windows for individual expressive behaviors. Avoid a fresh random draw every tick.
- [ ] Issue one request per qualifying opportunity. Define the rearm condition for each trigger. If blocked, recheck eligibility when the blocker clears. Discard expired observations and withdrawn intent. Never queue repeated starts.
- [ ] Test simultaneous candidates, a sustained high drive, conflicting work, rest, fatigue, recovery, clock jumps and failed acquisition. Document the tie-break and the reason for each rejected candidate.

## 2. Keep three kinds of inhibition separate

- [x] **Human stop** — Explicit cancellation by voice, Studio or API suppresses automatic retries for the activity group. The current configurable default is 300 seconds. An explicit restart can clear it. An interruption or loan does not count as a human stop.
- [x] **Encounter** — After play, the ball must be absent for three observed seconds and return for a fresh sighting. Camera outages do not count. An idle search cannot bypass a latched encounter.
- [x] **Ordinary cooldown** — Companion currently applies a 240-second soccer cooldown on normal end and explicit cancellation. Both timers run concurrently. Human cancellation does not set boredom to 100%.
- [ ] Test a shorter human stop than the normal cooldown, expiry with the ball still visible, a failed explicit restart, and cross-source restart. Make each remaining restriction visible. Keep all related search and play actions in the same stop group.
- [ ] Decide retry behavior separately for a failed search, a finished game and a temporarily busy robot. Use measured simulator results before adopting Pollen's specific delays.

## 3. Verify explicit control end to end

- [x] Test tool-driven Wander, a named voice stop of a Studio run, command priority, and scheduled interruption. See [autonomy tests](tests/test_autonomy.py). MuJoCo checks used simulated tool events.
- [ ] Verify real spoken commands with an authorized live session. Trace speech → planner → tool → accepted run → actual motion → confirmed stop. Include “wander”, “stop wandering”, “find the ball and play”, and “stop playing” during both search and play. Check that an acknowledgment never substitutes for action.
- [ ] Test voice, scheduler and autonomy independently enabled and disabled. Verify that spoken conversation leaves nonverbal reactions available and optional notices never cause duplicate execution.
- [ ] Specify gamepad takeover and release separately from Studio clicks. Preserve safety checks and define whether an interrupted goal should resume. Gamepad integration remains open.

## 4. Make the result inspectable and repeatable

- [ ] Replace the idle countdown in Studio with the next meaningful condition, current value, threshold and blocker. Distinguish a proposed action, a waiting request, actual motion, and a terminal result.
- [ ] Replay a deterministic timeline on Companion and a second robot fixture without camera or voice. Run controller and adapter suites, export the affected profiles and verify Studio. Record test commands, results and remaining limitations here.
- [ ] Update [MicroDuck](docs/microduck.md) and [communication](docs/communication.md) docs. Remove obsolete settings and code paths. Keep one arbitration mechanism and one decision model.
