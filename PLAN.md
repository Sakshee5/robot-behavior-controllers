# How several decision makers share one robot

**How do we make several independent sources of intelligence produce one coherent robot?**

Imagine MicroDuck exploring the apartment. It sees a ball just as a reminder comes due. You say “stop playing” and a minute later ask it to find the ball. What should it do, what should it remember, and what should it tell you?

The same action can have very different reasons. A person brushes their teeth as part of a routine, says hello almost instinctively, and might kick a pebble on a walk just because they feel like it. We want the robot to have that range while remaining predictable when someone asks it to do something.

| Why act? | Example | Who decides? |
| --- | --- | --- |
| Someone asked | “Find the ball and play.” | A person through voice, Studio or the API |
| It is time | Remind someone to drink water or begin a morning patrol | The scheduler |
| Something happened | Greet a person who just arrived | A direct reaction configured for that robot |
| The robot feels like it | Explore out of curiosity, or play with a ball it happens to see | Autonomy, using internal state and observations |

**Motivation determines what the robot wants to do. Authority determines whose request takes precedence. Resources determine what can run together.** A scheduled task can take the legs without changing the robot's curiosity. A human can ask a robot with low simulated energy to play. A failed safety check still prevents motion.

This is the design for the [HRI architecture](docs/project-vision.md) across robots. [MicroDuck Companion](profiles/microduck/companion.yaml) is the first full example. Start with [how requests coexist](#how-the-decision-makers-coexist), [the decision loop](#target-decision-loop) or [the implementation tracker](#implementation-tracker).

## What we learned from Pollen

Pollen's [`autod` at 40f02ee](https://github.com/pollen-robotics/microduck/tree/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src) gives us a useful distinction between **updating the brain** and **choosing a new activity**.

- The [default 50 Hz loop](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/main.rs#L737-L1081) reads the world, advances the current state with elapsed time and produces targets or one-shot actions. Busy skills freeze much of this update. The duck can stay in one state for hundreds of ticks.
- [State transitions](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/brain.rs#L1833-L2045) create choices. The initial Chill lasts 3 seconds, later ones 3–7 seconds. Walking can end on arrival, lack of progress or timeout. After a turn the duck often walks. From a standing state it samples a wider pool shaped by energy, surroundings and memory. [Petting, laser sightings and voice](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/brain.rs#L882-L952) have their own reaction rules. A voice can prompt a chirp after 0.35–0.8 seconds with a four-second cooldown.
- The duck can **decide to look for a ball before seeing one**. After 60 seconds of brain time, with energy above 35% and [retry allowed](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/brain.rs#L1569-L1593), BallPlay can enter the general pool with relative weight `0.08 × (1 − ball_boredom) × energy`. Choosing it lets `robotd` search. [Search and play](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/brain.rs#L1472-L1535) have different endings. A 20-second miss backs off for 3–30 minutes across retries. Loss, kick count, fatigue or elapsed time can end a game. The break after play is 4–8 minutes scaled by `1 + ball_boredom`.
- [Gamepad takeover](https://github.com/pollen-robotics/microduck/blob/40f02ee9a4d21d5dd97a4194ff83a688341cf137/autod/src/main.rs#L876-L918) makes autonomy yield and stops its soccer game. After a one-second grace period it returns to Chill with energy and exploration memory intact.

We keep elapsed-time state, memory, decisions at meaningful transitions, weighted alternatives and the ability to yield. We change who executes the choice. Our brain requests a catalog behavior through the same controller as everyone else. Only the adapter talks to the robot. We avoid a second motor controller competing with the HRI runtime. Curiosity, playfulness, the immediate sighting route and the five-minute human stop are our design choices.

## How the decision makers coexist

![Human commands, observations and time feed independent decision makers. One runtime arbitrates access to behaviors. Outcomes update internal state and can inform voice.](docs/architecture.png)

[View the simpler autonomy diagram](docs/autonomy-architecture.png) · [Communication contracts](docs/communication.md) · [Resource rules](docs/lifecycle.md#which-behavior-gets-control)

The diagrams show the target architecture across robots. A box such as `greet_person` represents a request for that behavior. Its execution still goes through the runtime. Gamepad control, social need and some catalog examples are future possibilities.

### One catalog, several ways to request work

**General behaviors** describe what they do, their inputs, preconditions, resource claims, results and failure modes. **Perception behaviors** report what they observe. **Decision-making behaviors** such as `voice_session_live`, `scheduler` and `autonomy` can request other behaviors allowed by the profile. A direct reaction needs no decision service. Studio and the API are external requesters.

| Origin | Authority today | What it can initiate |
| --- | --- | --- |
| Studio or API | `explicit` | A human starts or cancels a task directly. |
| Voice acting for a person | `explicit` | The same user authority through a permitted tool call, including stopping a Studio task. |
| Scheduler | `automatic` | A due routine requests an allowed finite action. A reminder can notify Studio and voice, with an optional permitted cue. |
| Direct event | `automatic` | A qualifying observation requests the configured target, such as a greeting. |
| Autonomy | `background` | A sighting that passes the brain's checks or an activity initiated by a drive. |
| Held gamepad input | Proposed manual control | Take over the controlled resources while held. Release and resumption policy remain open. |

Keep the trigger, origin, authority and run identity distinct. A delegated request gets its own **root run** with the requesting service, source run ID and call ID. Its children inherit the root's authority. A cancellation records who stopped it separately. A person can stop a game started by autonomy, and an old autonomy ticket must never cancel the person's replacement game.

### Three routes from seeing or wanting something

| Route | Example | Meaning |
| --- | --- | --- |
| Direct | `detect_face → greet_person` on a configured robot | The profile keeps the response armed. The detector owns encounter rules and the runtime checks whether the greeting can run. |
| Through autonomy | `detect_ball → ball_detected → autonomy → play_soccer` | Seeing a ball creates one opportunity. Autonomy can accept, decline or keep doing what it was doing. |
| Initiated by autonomy | Curiosity rises → `wander`. Playfulness rises with no ball in view → `find_and_play_soccer`. | The robot can initiate work without a detector event, a schedule or a person. |

Use one execution route per reaction. An observation may also inform another service. A notice lets voice add a relevant response without starting a second greeting or game. A future profile could make a greeting depend on social energy. A time-based routine that is optional because the robot is tired would likewise need an explicit policy. Ordinary reminders and human requests stay independent of motivation.

### What happens when requests overlap?

1. Validate the behavior, permissions, rest state, fresh inputs and preconditions. Independent resources can run concurrently. A reminder can reach Studio while the legs are busy.
2. Both explicit and automatic work take precedence over conflicting background work. A pending background choice can lose before it starts. For active work, first use the existing optional-operation, loan and suspension rules. If necessary, interrupt a conflicting background owner and wait for cleanup.
3. **Optional motion** can yield while its root stays alive. Requested Wander can pause, let soccer use the legs and resume once upright and free. **A loan** suspends the lender for a declared borrower, such as a nod during soccer. Background borrowing needs explicit permission. **Interruption** ends a run. Resuming a loan and choosing a new activity after interruption are different decisions.
4. Human requests have the same rights through Studio and voice. Conflicts with other foreground work follow declared replacement, wait and interrupt rules. An automatic interruption of another foreground owner needs an automatic rule. Otherwise a busy request can fail. There is no universal right to seize the robot or a fixed ordering between a greeting and a reminder.
5. A committed kick must reach a safe stopping point. Until cleanup releases the claim, the next owner waits or gets a truthful rejection. A Studio click expresses one request. Continuous manual takeover would need its own release rules.

**Optional services stay optional.** A voice-free profile can still run perception, direct reactions, Studio, autonomy and configured routines. Without the scheduler, no routine needs to be simulated by the brain. Without autonomy, explicit requests and direct reactions still work. A profile that removes a service must also remove or deliberately reroute its dependent rules. Disabling autonomy must never silently turn a discretionary response into an unconditional one.

## How the brain should choose

The [brain](src/behavior_controllers/behaviors/autonomy/brain.py) holds bounded drives and activity memory. The [autonomy service](src/behavior_controllers/behaviors/autonomy/handler.py) supplies time, observations and lifecycle facts, submits requests and tracks its own runs. The profile supplies robot-specific actions and tuning. The SDK supplies capabilities such as depth-guided steering. The brain can decide to explore without choosing the next heading or assuming the robot has a map.

### How behavior changes motivation

Any enabled behavior can have effects, including one started by a person, the scheduler or a direct reaction. A behavior can affect several drives, and several behaviors can affect one drive. Configure the relationship once in the profile. The LLM has no tool for changing drives or setting boredom.

| State in Companion | How it changes | How it affects choices |
| --- | --- | --- |
| Energy | Starts at 80%. Recovers when unused. Walking, exploration, play and expressions cost different amounts. | Gates and scales autonomous activity. Wander and visible-ball play require at least 35%, search and play 55%. At 20% the service stops its own activity. |
| Curiosity | Starts at 70%. Recovers by 0.003 per second. Wander and search spend it. | Favors exploring. High curiosity should create an opportunity to wander. |
| Playfulness | Starts at 50%. Recovers by 0.002 per second. Play spends it. A successful cheer raises it and a failed search lowers it. | Favors accepting a sighting. Stronger motivation can justify looking for a ball. |
| Boredom | Builds during an activity and fades away from it. Search and play share one group. | Reduces the group's weight and shortens autonomous bouts. Low boredom means openness to play. Seeking still needs a reason. |

Integrate rates by elapsed time, sum concurrent effects per drive and clamp to `[0, 1]`. Recover a drive when no active effect supplies its rate. Apply one-time effects on the configured lifecycle transition (`on_start`, `on_success`, `on_failure`, `on_cancel`). Pause continuous effects when work yields. Count actual work once across a goal and its steps. An utterance, proposal or rejected start alone spends no energy. Additional drives such as social need or restlessness can follow the same model.

### When to choose and how to choose are separate decisions

**Companion today** advances drives continuously. A detection can trigger an immediate evaluation of matching activities. Otherwise `idle_interval_s: 12` schedules a periodic draw among activities without event routes. `priority_at` promotes eligible candidates at that draw. The highest weighted promoted candidate wins. Below those thresholds an activity can still win a draw against rest. In the current profile the promotion thresholds are 40% playfulness for visible-ball play, 90% playfulness for search and 90% curiosity for Wander. This explains both early starts and a high drive that appears to do nothing. We introduced that interval in the controller. Pollen uses state transitions instead.

### Target decision loop

The [concurrent autonomy proposal](docs/autonomy-design.md) describes how to track each choice, check resource availability and avoid repeated requests. Choose one alternative per motivation. Independent motivations can start compatible actions in the same tick. Use profile preferences, waiting time and a stable rule ID to resolve competing background requests. Profiles can omit boredom and ordinary cooldowns when satisfying a drive already spaces out the activity.

1. Update drives, memory and observations on the existing controller loop. Identify a meaningful change such as a fresh encounter, a drive crossing its start condition, an activity ending, recovery from fatigue or a relevant blocker clearing. Remove the global idle draw. Keep local timers for specific purposes such as a quiet gesture, search timeout or retry delay.
2. Form candidates only from configured opportunities. Seeing a ball can offer play. Strong playfulness with a fresh, clear camera and no current encounter can offer a search. A high score alone cannot invent a sighting. Check readiness, minimum energy, human stops, cooldowns and relevant quiet windows. Explain each exclusion.
3. Separate **eligibility** from **preference**. A hard start threshold creates a reason to act. When one such action is due and eligible, request it once. When several alternatives qualify, compare their utility. For discretionary choices a weighted draw can include staying still. Do this once per opportunity. A repeated tick with unchanged evidence must not turn a low probability into a certainty.
4. Submit the choice through the runtime. Recheck an outstanding intent when a temporary blocker clears, provided the intent and evidence are still valid. Discard stale observations and withdrawn goals. A declined encounter stays consumed. Define how each drive rearms, for example by falling below a reset threshold before rising again.
5. Observe the outcome. Stop autonomous activity at its own completion, fatigue limit or time budget. Use the outcome to distinguish a failed search, a completed game and a busy robot. Reconsider the remaining opportunities with updated state.

**For example**, with only Wander enabled for autonomous selection, curiosity starting at 0.70 and rising at 0.003/s crosses 0.90 after `(0.90 − 0.70) / 0.003 ≈ 66.67 s`. With all other conditions satisfied, the first tick at or after that point should issue one request. Doubling the loop frequency should give the same result within one tick. Voice being connected should make no difference.

### How to read a weighted choice

Imagine a richer profile with energy 85%, curiosity 70%, social need 30%, ball boredom 10%, a visible ball and no visible person. Suppose the following alternatives have been offered together. These are example weights, separate from the shipped Companion settings.

| Candidate | Relative weight | Eligible? |
| --- | ---: | --- |
| Play soccer | 0.76 | Yes |
| Wander | 0.59 | Yes |
| Look around | 0.25 | Yes |
| Chill | 0.15 | Yes |
| Nap | 0.04 | Yes |
| Approach person | 0.00 | No person in view |

In this draw, soccer has about a 42% chance (`0.76 / 1.79`). A weight of 0.76 does not mean a 76% chance or higher authority than a human. Today's scoring starts with `base weight × energy × (1 − group boredom)` and applies configured drive factors. For example, a fresh Companion with 80% energy, 50% playfulness and zero soccer boredom scores visible-ball play at `3 × 0.8 × 1 × 0.5 = 1.2`. Its 40% promotion threshold is already met. Given an eligible sighting and no blocker, today’s controller selects soccer. That score never competes with a scheduled task or a human command.

## One afternoon in the apartment

Companion ships with voice and autonomy enabled and scheduling off. For this walkthrough, add a scheduled reminder. A scheduled movement would take a different path.

| Moment | Expected response | What the person should be able to tell |
| --- | --- | --- |
| Curiosity reaches its start threshold | Autonomy requests Wander. The adapter steers locally using depth and odometry. | Studio distinguishes a running root from actual walking, turning, waiting for posture or a blocked path. Camera motion alone cannot prove walking. |
| A ball stays visible for 0.35 s while the duck is ready | The detector offers one encounter. If play wins, autonomous exploration can end and soccer takes over. A declined sighting cannot be retried immediately as a search. | Studio shows why the brain played or declined. Conversation alone should not inhibit ball play. A gesture may have its own quiet window. |
| A reminder comes due | Deliver the notice. The game continues while the message appears in Studio. | If a scheduled walk came due instead, it would take precedence over autonomous soccer after safe release. That interruption would leave the human stop timer untouched. |
| You say “stop playing” during a search or game | Voice resolves the active root and cancels it, even if Studio or autonomy started it. Finish any committed kick and record the explicit stop. | The duck can explain what is stopping, when it has stopped and why it will leave the ball alone. |
| A minute later you say “go play with the ball” | A fresh visible ball permits `play_soccer`. Otherwise use `find_and_play_soccer` for a search of up to 25 seconds and a handoff on a confirmed sighting. | One cancellable goal. Report a failed search honestly. A kick attempt cannot establish contact. |
| You ask for a nod during play | The declared loan lets the duck nod and return control to the game. | The same game resumes. No new encounter or human stop occurred. |

### What does “stop” mean?

Cancellation ends a particular run. Suppression records a person's instruction for future autonomous choices. The runtime reports cancellation facts even when autonomy is disabled. The brain applies the restriction only to configured activity groups. There is no suppression flag to maintain on every behavior and no need for a separate LLM call.

| Independent condition | What clears it in Companion today |
| --- | --- |
| **Human stop** from voice, Studio or API | Five minutes after explicit cancellation by default (`human_cancel_cooldown_s: 300`), or an actual explicit start in the group. A rejected attempt cannot clear it. |
| **Ordinary activity cooldown** | Soccer's 240 seconds elapse after an ordinary end or explicit cancellation. This clock runs concurrently with the human stop. Interruption and replacement are distinct outcomes. |
| **Ball encounter** | After play, observe three continuous seconds of absence and then a new qualifying sighting. Lost camera time supplies no evidence. A ball remaining in view cannot retrigger just because a timer expired. |

`play_soccer`, `find_ball` and `find_and_play_soccer` share the stop group. A human can explicitly restart sooner. Autonomous retries still require all applicable conditions, including present motivation. “Stop playing” leaves unrelated activities available. It does not set boredom to 100%, disable scheduled reminders or cancel a separate Wander root.

**Proposed change.** After a person cancels autonomous soccer, keep the five-minute deadline for autonomous search and play even if someone explicitly starts another game. Human commands and permitted routines can still run during that window. The deadline applies only to autonomy.

### Voice is both a requester and a listener

- **Request.** Generate tools from allowed delegations. The behavior description tells the planner when to use an action, its prerequisites, what it can achieve and its limits. The [live planner](src/behavior_controllers/behaviors/helpers/voice/session_templates/live_planner.md) handles sequencing and results. [Expressive delegation guidance](src/behavior_controllers/behaviors/helpers/voice/prompts/expressive/delegation.md) adds interaction style. Prefer a supported goal that handles prerequisites. Otherwise sequence permitted steps and wait for the result each next step depends on.
- **Listen.** Event descriptions explain what was observed. A confirmed activity can provide `activity_notice` and a speech policy. A greeting or an autonomous game can invite a short spoken response. A reminder can be delivered as a message. Keep context silent by default, ignore stale notices and avoid duplicating a tool result. Receiving a notice grants no authority to launch the behavior again.
- **Verify.** “I'll wander” is insufficient. Track the tool call, root receipt, operation, progress and terminal outcome. “Stop wandering” can target a unique permitted root by name across sources, including a suspended one. If ambiguous, inspect active runs and clarify. Never report success from a proposal or claim motion while waiting.

## Implementation tracker

Baseline reviewed on `feature/microduck-camera-soccer` at controller `065abf8` and adapter `a79eff8`. Check an item when there is code or test evidence. Keep the examples and decisions above in sync as the implementation changes.

### Already in place

- [x] Companion is the sole MicroDuck profile. [Direct reaction tests](tests/test_soccer.py) use its inventory without voice or autonomy. [Autonomy tests](tests/test_autonomy.py) exercise the gated path and a second robot without camera, voice or a state stream.
- [x] [Requests](src/behavior_controllers/runtime/requests.py), [resource arbitration](src/behavior_controllers/runtime/resource_manager.py) and [activity facts](src/behavior_controllers/runtime/events.py) support origin, authority, loans, cancellation and feedback. Tests cover scheduled work taking precedence over autonomy and a voice tool stopping Studio's Wander.
- [x] [Companion behaviors](src/behavior_controllers/behaviors/soccer/behavior.py) support visible-ball play, bounded search, a combined goal and optional Wander motion. [Studio](docs/microduck.md#autonomy-in-studio) exposes drives, weights, recent decisions and suppression. Tool simulations establish controller behavior. Live speech and physical progress need separate evidence.

### 1. Make drives initiate decisions

- [ ] First write failing clock-controlled tests for the 66.67-second crossing, different tick rates, continuous conversation, voice disabled and a drive that stays high. Cover clock jumps, rest, fatigue, recovery, simultaneous candidates, a declined sighting and failed acquisition.
- [ ] In the profile and [autonomy configuration](src/behavior_controllers/behaviors/autonomy/behavior.py), distinguish perception, drive and completion conditions from utility weights. Specify rearming and the rule for simultaneous choices. Verify the same model on a second robot.
- [ ] Implement the decision loop above. Remove `idle_interval_s`, periodic draws and their countdown together. Retain per-activity quiet windows. Verify one valid request per opportunity and no stale retry after a blocker clears.

### 2. Exercise competing requests and recovery

- [ ] Replay the apartment walkthrough with a fake clock. Cover same-tick requests, independent resources, optional motion, loans, interruption, committed cleanup and a new owner replacing an old run. Check energy accounting during search, play, suspension and resumption.
- [ ] Verify that a failed or successful manual restart leaves the autonomous stop deadline intact. Cover suppression shorter than cooldown, cross-source restart, a ball left in view and camera loss. Measure search failures separately from normal play before selecting retry delays.
- [ ] Run with each decision service enabled independently, in pairs and together. Check that a scheduled message and a direct greeting each produce at most one intended action. Document any necessary profile dependencies.

### 3. Make decisions observable and verify the experience

- [ ] In Studio replace the idle countdown with the next meaningful condition, current value, threshold, eligible alternatives, rejected reasons and outstanding restrictions. Show origin, authority, root, current step, owner and outcome. Distinguish “no decision yet”, “declined”, “requested”, “waiting”, “moving” and “ended”.
- [ ] Trace real speech through planning, tool, receipt, adapter and MuJoCo for “wander”, “stop wandering”, “find the ball and play” and “stop playing” during search and play. Compare head camera, depth, pose and actual displacement. Verify a blocked route turns, recovers or reports failure.
- [ ] Run controller and adapter suites, export affected profiles and verify Studio. Record commands, traces and remaining limitations here. Update [MicroDuck](docs/microduck.md) and [communication](docs/communication.md) alongside the changes.

### Decisions still open

- Which reset thresholds work well for each drive in Companion? Check that short actions satisfy their drive enough to rearm it.
- Which goals, if any, resume after manual takeover? Define the controlled resources, disconnect behavior and release conditions before integrating a gamepad.
- Should a profile be able to mark a routine as discretionary or apply a social drive to a greeting? Keep direct reactions and ordinary schedules predictable until a concrete use case needs that option.
