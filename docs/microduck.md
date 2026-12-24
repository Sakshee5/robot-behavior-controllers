# Microduck in Behavior Studio

The [companion profile](../profiles/microduck/companion.yaml) runs Microduck in Pollen's local MuJoCo simulation with its pretrained policies and six community policies. Request actions by voice, in Studio or through the HTTP API.

## Autonomy in Studio

Companion starts the [autonomy service](../src/behavior_controllers/behaviors/autonomy/handler.py) alongside perception and voice. Open **Autonomy** above the behavior trace. The panel shows energy, curiosity, playfulness, the current activity and step, who initiated it, and any human stop countdowns. Expand **Decision details** for per-activity boredom, cooldowns, energy requirements, priority thresholds, the last selection and recent decisions. The same snapshot is available in `GET /api/v1/state?pose=0` under `autonomy`.

The [decision model](../src/behavior_controllers/behaviors/autonomy/brain.py) runs locally. It starts with 80% simulated energy. It spends energy while an activity runs and recovers during quiet time. Rest means remaining idle and balanced with voice and perception available. It leaves the device sleep schedule alone. Motivations reset on restart.

Companion checks for an idle activity every 12 seconds while free. A fresh ball encounter gets a separate decision immediately. Conversation delays only **Curious chirp** and **Ponder**. The following priorities apply after energy, cooldown, posture, resource and human-stop checks.

- When a ball is detected, playfulness of at least 40% favors **Play soccer** over resting. The initial value is 50%.
- At an idle check, curiosity of at least 90% gives **Wander** priority. Playfulness of at least 90% gives **Find and play soccer** priority. If both qualify, the higher weighted score wins.
- Below those thresholds, the eligible options still compete in a weighted draw that includes resting. A declined sighting stays latched until the ball leaves view. Studio shows the chances for a draw or the drive threshold for a priority choice.

Voice and Studio requests bypass motivational limits and take precedence over conflicting autonomous motion. A committed action still needs time to settle. **Sit** keeps the duck parked until it stands again.

| Activity | Energy needed | Typical time budget | Cooldown |
| --- | ---: | ---: | ---: |
| Soccer | 35% | 30–90 s | 240 s |
| Find and play soccer | 55% | 45–90 s including search | Shared with soccer |
| Wander | 35% | 12–35 s | 25 s |
| Curious chirp | 25% | One expression | 65 s |
| Ponder | 25% | One expression | 90 s |

These are profile settings. Boredom reduces both the weight and the time budget. At 20% energy the brain ends its own activity. Human-requested games and walks have no motivational time limit. The brain can also finish early when a behavior reports a sensor or motion failure.

## Play soccer in the apartment

Start **Companion** using the [commands below](#windows-controller-with-wsl-simulation). Install the [GStreamer dependencies](https://github.com/Sakshee5/microduck-adapter#camera-and-automatic-soccer) first. The apartment, head camera, voice, expressions and automatic soccer all run together. The ball starts in the living room, so play can start as soon as the controller connects.

- **Detect ball** watches Pollen's local `media.ball` observations. A 0.35 second sighting while standing and free to move gives autonomy a chance to select **Play soccer**.
- Choose **Find ball** for a local search or **Find and play soccer** for the whole task. The duck walks and turns using depth-guided exploration, stops on a sighting and waits for sustained visibility. The search times out after 25 seconds. It has no map and cannot guarantee coverage. A timeout means the search did not confirm a sighting.
- Pollen's controller tracks, lines up, kicks and turns to search again. A kick attempt does not confirm contact.
- Say “Stop playing soccer” or cancel the active root in Studio, including while **Find and play soccer** is searching. **Neutral**, **Sit** and **Devastated** also end play. Allow an in-progress kick to finish.
- A human cancellation suppresses automatic play and goal-directed search together for five minutes. An explicit start in the same group clears the stop. Normal interruption, loans and low energy do not count as human stops. The detector also requires three observed seconds without the ball to rearm. A ball left in view cannot retrigger play when a timer expires. A fresh encounter must still pass the cooldown and motivation checks.
- Ask for a standing expression such as **Nod** during play. The game pauses for the expression and resumes after it. Voice stays connected.
- Supervise the simulation. Soccer has no obstacle avoidance. Each approach is limited to 20 seconds and 1.25 m of displacement. Restart the simulator to reset the ball.

For a voice-free camera test without a microphone or API key, substitute `soccer` for `companion` in both WSL and PowerShell commands below. On Linux use `bash ~/microduck_adapter/studio.sh soccer`.

## Run the voice companion

Follow the [Microduck adapter setup](https://github.com/Sakshee5/microduck-adapter#setup) in Linux or WSL 2. Keep the [runtime](https://github.com/pollen-robotics/microduck) and [simulation assets](https://github.com/pollen-robotics/microduck_rl) beside the adapter. Set `OPENAI_API_KEY` in the controller environment or its local `.env` file. The adapter supplies microphone and speaker audio through PulseAudio. WSLg routes these devices through Windows.

The `voice_session_live` service starts automatically and sends microphone audio to OpenAI, even with Studio closed. API charges can apply. Stop the launcher with Ctrl+C to end the session.

The launcher opens a native MuJoCo window by default. Use Studio for controls and the behavior trace. To run without graphics, set `DUCK_SIM_VIEWER=0` on the launcher command. Closing the native window stops the simulated body. Use Ctrl+C in the terminals to shut everything down.

### Windows controller with WSL simulation

In an Ubuntu terminal, start the simulation and adapter. These examples assume the adapter lives in your Linux home directory.

```bash
bash ~/microduck_adapter/studio.sh companion --adapter-only
```

Wait for `READY microduck/companion` and leave that terminal open. In PowerShell, from the Windows controller checkout, run

```powershell
uv run --locked behaviors serve microduck/companion
```

After the controller prints `READY microduck`, open [Studio](http://127.0.0.1:8765/). Stop the Windows controller with Ctrl+C first, then stop the WSL launcher with Ctrl+C. To check connectivity without starting voice, use `uv run --locked behaviors check microduck/companion` in place of `serve`.

Windows reaches the WSL adapter on localhost port 8764. A controller on another computer needs forwarding for that port. MuJoCo displays on the simulator host through WSLg. The API key and controller data belong on the controller host. Audio stays with the adapter.

### Linux controller and simulator together

From the configured Linux controller checkout, run

```bash
bash ~/microduck_adapter/studio.sh
```

Wait for `READY microduck`, then open [Studio](http://127.0.0.1:8765/) or [Explorer](http://127.0.0.1:8765/explorer). Press Ctrl+C in the launcher terminal to stop the session.

## Explore the apartment

Say “Go wander” or start **Wander** in Studio for ongoing exploration. Autonomy can initiate shorter walks. The adapter uses the simulated 8×8 time-of-flight depth sensor and odometry to choose short forward legs and turns. It looks for floor ahead and turns toward the more open side when blocked. It has no room map, route planner or guarantee of avoiding stairs and furniture.

Requested Wander yields the head and legs to soccer, expressions and other motions. It resumes when the duck is standing and free again. Say “Stop wandering” or cancel **Wander** to end the current run.

The first launch downloads [Pollen's six-room layout](https://github.com/pollen-robotics/microduck_rl/blob/96a6d9b4b4947d7d96ab5957dfef2029bbb77a73/src/mjlab_microduck/robot/microduck/apartment.xml). The adapter combines static floors, walls and furniture with the current robot and one movable purple ball. For gait tests on the flat training floor, prefix the launcher with `DUCK_SIM_SCENE=backlash`.

Use the mouse in the MuJoCo window to orbit and zoom. The duck state stream supplies motion feedback to Studio.

## Reuse autonomy on another robot

Enable `autonomy` in the profile and delegate only behaviors it may initiate. Give each delegate a matching entry in `settings.autonomy.activities`. See the [Companion profile](../profiles/microduck/companion.yaml). A robot without voice can use the same service. Omit `ready_state` if no posture check is needed. A behavior must accept an empty argument object with its defaults.

- Add a `reactions` rule with `source`, `event`, `target` and `policy: autonomy` for an observation-driven choice. Other activities compete at idle decision points. Use `policy: direct` for an unconditional event route as in the soccer demo.
- Define `drives` with an initial value and per-second recovery. `energy` is required. Configure `effects` on any enabled action, regardless of who initiated it. `while_running` applies signed rates per second of active time. `on_start`, `on_success`, `on_failure` and `on_cancel` apply once at the corresponding transition. Rates add across simultaneous actions. An unaffected drive recovers toward 1. Voice has no tool to set drives.
- `idle_interval_s` schedules idle decisions. Per-activity `quiet_s` excludes that activity briefly after an interaction. `priority_at` promotes an eligible candidate when all listed drive thresholds are met. A detector-driven activity still needs a fresh event.
- Each activity starts with `weight × energy × (1 − boredom)`. A positive drive coefficient multiplies this by the drive raised to that power. A negative coefficient uses the remaining fraction raised to the absolute power. Rest has weight `0.25 + 0.75 × (1 − energy)`.
- Use `groups` to share boredom, cooldown and human stops across related goals and steps. Set `boredom_s` and `cooldown_s` on the primary activity. `forget_s` controls decay during inactivity. `human_cancel_cooldown_s` defaults to 300. These timers live in the autonomy service and reset on restart.
- See [decision routes and scheduled routines](communication.md#how-decisions-reach-the-controller) and [resource arbitration](lifecycle.md#which-behavior-gets-control).

## Checking a voice command

Open **Voice session live** in the behavior trace. Speech detection, planner activity, tool calls and run results appear as separate events. A spoken acknowledgment alone cannot establish that a tool ran. A planner response with no new tool call may simply be the follow-up after a result. Check for an earlier run or stop in the same exchange.

“Stop wandering” can cancel a single active **Wander** by name, including one started in Studio. A paused Wander and a soccer game are separate tasks. Stopping Wander leaves the game alone. A **Find and play soccer** search also walks, but its root is the soccer goal.

## Watching Wander

MuJoCo opens above the living room. Studio shows the world through the duck's head camera. Head motion alone can change the preview. Check the **Wander** run for the `wander` operation under optional resources. It pauses when another task owns the head or legs.

**Wander** and **Find ball** read `duck.depth`, the 8×8 time-of-flight grid. The controller turns toward open space and checks for clear depth and visible floor before walking. It keeps sweeping in one direction when blocked and stops after 20 seconds without forward progress. A depth failure also stops movement. The smaller soccer demo uses the color camera without the depth requirement.

## When the duck moves without a run

Pollen's `robotd` balances at zero commanded velocity, looks around and yawns between requests. The policy label `walk` also means standing balance. Check the velocity and active runs before interpreting it as travel.

The adapter separately subscribes to `robot.state`. A stale or disconnected stream blocks new motion requests from Studio, voice and the API before acquisition. Voice can still answer questions. The adapter reopens both sockets and waits for fresh feedback. A motion interrupted by connection loss stays bound to the old session and fails. It is never replayed. Check the current posture before repeating it, since a native expression or skill already sent to the daemon may still finish.

## Give the duck a reaction

Hover over an action in Studio to see its cue. Try **Curious chirp**, **Nod fast**, **Laugh** and **Cheer**, one at a time.

| Situation | Behaviors |
| --- | --- |
| Explore a surprising idea or think it over | Curious chirp, Ponder |
| Agree, eagerly accept or decline | Nod, Nod fast, Shake head |
| Share a joke or celebrate | Laugh, Cheer for a happy call, Happy hop for jumps |
| Act out a character during a game | Angry, Defiant, Impatient, Mock |
| React to a small loss or stage a dramatic defeat | Sad, Devastated |
| Perform a trick | Flamingo, Polite bow, Moonwalk, Mad spin, Running |
| Play with a prop | Kick left, Kick right, Ground pick |
| Move or change posture | Walk, Sit, Stand, Neutral |

The 13 native expressions play with a synchronized beak and voice. **Devastated** leaves the duck seated. Use **Stand** before another expression or trick. If you stop a committed expression, the run stays in `FINALIZING` and keeps the speaker until the motion settles. Running is a short burst and can veer off course. Kicks and ground picks have no object detection or success sensor.

## Talk to Microduck

Once the controller reports ready, speak directly to the laptop. Each voiced expression borrows `audio.output` from `voice_session_live` while the simulator plays the call. The session keeps listening, discards queued speech and ignores speech audio generated during the loan. New speech can play once the expression finishes. Silent movements such as walking and hopping leave speech uninterrupted.

Try “I just won my first race!”, “Do a cheer” or “Show me a little hop.” Watch the behavior trace for delegated actions. The [expressive prompt set](../src/behavior_controllers/behaviors/helpers/voice/prompts/expressive) encourages a fitting reaction and reserves tricks and travel for explicit requests. Voice tools use the same descriptions as Studio. The model receives audio and tool results without camera or depth input.

If the duck cannot hear you, check `pactl info` on the adapter host. A default source of `auto_null.monitor` indicates a dummy device. Select a working microphone and output before launching.

## Growing the same controller across embodiments

Keep the robot, scene, sensor sources and conversational endpoint independently selectable.

| Capability | Boundary to reuse | Microduck integration still needed |
| --- | --- | --- |
| Conversation | `voice_session_live` reads ordered `audio.input` and writes `stream_audio` | The adapter supplies laptop audio. A hardware deployment can bind another provider to these interfaces. |
| Expression sounds | Native expressions borrow `audio.output` for the full timeline. | Keep the shared speaker claim when routing native calls to a hardware speaker that also plays conversation. |
| Vision and range | `camera.rgb` and `camera.ball` supply frames and local sightings. Wander reads ToF inside the adapter. | For other depth behaviors, expose timestamped ranges with zone validity, units and sensor pose. |
| Named destinations | `base.pose` with `localized-pose2d.v1` and `navigate_to` with `map-pose2d.v1` | Supply localization, map identity, path following, obstacle checks, loss handling and cancellation. Claim the same legs as walking and tricks. |
| Decisions | [Voice delegations and named places](turtlebot3.md) | Enable only behaviors whose dependencies the current profile satisfies. The planner requests a destination or reaction. The adapter owns continuous motion and stopping. |

For “go to the kitchen and cheer”, use the named-place behavior with a confirmed map pose. Wait for successful arrival and a stable stance before Cheer. On a blocked goal or lost localization, stop and report the failure. A timed Walk cannot certify arrival.

## Try the motions

Update the controller and adapter together. In Microduck API calls and saved scripts, replace `excited` with `happy_hop` and `curious` with `curious_chirp`. The lamp and SO101 still use `excited` and `curious`.

1. Choose **Stand** if seated. **Sit** lowers the duck back down. Let each transition finish.
2. Choose **Happy hop**. The duck centers for a second, then does a short burst of two-foot hops using [Happy Hop](https://huggingface.co/joanfox/microduck-happy-hop). The adapter downloads and verifies the model on first launch. This simulation produces smaller, repeated hops because the runtime lacks the model's one-step action delay.
3. Start **Walk**. The default is three seconds forward. Use the options button to choose a left or right turn, or change the duration between 0.5 and 8 seconds.
4. Use **Neutral** to stop walking and center the duck. It can cancel Happy hop during preparation. Once hopping starts, it waits for the landing. Sit and Stand also finish their transitions when cancelled.

To test a turn using the [HTTP API](api.md):

```bash
curl -sS http://127.0.0.1:8765/api/v1/actions/run_behavior \
  -H 'Content-Type: application/json' \
  -d '{"name":"walk","arguments":{"direction":"turn_left","duration_s":2}}'
```

Inspect `GET /api/v1/state` for the current policy, velocity request, applied velocity, head pose, safety flags, odometry and loop rate. The `walk` policy also balances the stationary duck. Walking is time-based and travel varies with the simulated gait. A completed walk means the command interval ended and the adapter requested a stop. It does not certify a distance traveled.

## Offline Explorer

The [saved inventory](../profiles/microduck/companion.manifest.json) includes the duck's operations, state stream, camera, ball sightings and laptop audio. Offline export opens no devices and needs no API key.

```bash
uv run --locked python scripts/render_behavior_diagram.py microduck/companion
```

Run the optional provider contract tests with both local packages installed in a temporary environment.

```bash
uv run --locked --with-editable ./behavior_adapter --with-editable "$HOME/microduck_adapter" python -m unittest discover -s tests -p test_microduck.py
```
