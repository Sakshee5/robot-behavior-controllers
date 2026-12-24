# Microduck in Behavior Studio

The [companion profile](../profiles/microduck/companion.yaml) runs Microduck in Pollen's local MuJoCo simulation with its pretrained policies and six community policies. Request actions by voice, in Studio or through the HTTP API.

## Play soccer in the apartment

The `soccer` profile uses a simulated head camera and a movable purple ball. It runs without
voice, a microphone, or an API key. Install the adapter's GStreamer dependencies first.
In WSL, start the apartment and leave this terminal open.

```bash
bash ~/microduck_adapter/studio.sh soccer --adapter-only
```

After `READY microduck/soccer`, start the controller from this checkout in PowerShell.

```powershell
uv run --locked behaviors serve microduck/soccer
```

Open [Studio](http://127.0.0.1:8765/) to see the head camera and behavior trace. The duck
starts playing as soon as the controller is running and the ball stays in view for 0.35 seconds.
With both checkouts in Linux, run `bash ~/microduck_adapter/studio.sh soccer` from the
controller directory.

- `detect_ball` reads Pollen's `media.ball` observations. One sighting emits one
  `ball_detected` event. Three seconds of observed absence rearm automatic play.
- `play_soccer` reserves the head and legs. Pollen's controller tracks the ball, aligns
  a foot and attempts one kick. A successful run confirms a kick and recovery to standing.
  Check the viewer for ball movement. The sensor stream cannot confirm contact.
- **Neutral** interrupts the approach. A kick already underway finishes first.
  Use **Play soccer** to retry with the ball in view, or restart the simulator to reset it.
- The game runs in the open living-room area. The adapter limits approach time and
  displacement. Pollen's soccer mode has no obstacle avoidance. Supervise the simulation.
  If the viewer slows physics down, prefix the WSL launch with `DUCK_SIM_VIEWER=0`.
  The camera remains available in Studio.

Stop the controller first, then the adapter with Ctrl+C. The original `companion`
profile keeps its voice and expression controls and its original choice of scenes.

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

Keep the same controller profile and select the scene at launch. For the Windows controller, use this command in WSL.

```bash
DUCK_SIM_SCENE=apartment bash ~/microduck_adapter/studio.sh companion --adapter-only
```

For a Linux controller in the same environment, run

```bash
DUCK_SIM_SCENE=apartment bash ~/microduck_adapter/studio.sh
```

The first apartment launch downloads [Pollen's original six-room layout](https://github.com/pollen-robotics/microduck_rl/blob/96a6d9b4b4947d7d96ab5957dfef2029bbb77a73/src/mjlab_microduck/robot/microduck/apartment.xml). The adapter combines its static walls, floors and furniture with the current robot model. The scene omits loose objects to preserve the robot's keyframes. The duck can hit furniture, drift or fall near stairs. Use short walks here and the flat floor for gait tests.

Use the mouse in the MuJoCo window to orbit and zoom. The duck state stream supplies motion feedback to Studio.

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

Try “I just won my first race!”, “Do a cheer” or “Show me a little hop.” Watch the behavior trace for delegated actions. The [expressive prompt set](../src/behavior_controllers/behaviors/helpers/voice/prompts/expressive) encourages a fitting reaction and reserves tricks and travel for explicit requests. The 26 available actions use the same descriptions as Studio. The model receives audio and tool results without camera or depth input.

If the duck cannot hear you, check `pactl info` on the adapter host. A default source of `auto_null.monitor` indicates a dummy device. Select a working microphone and output before launching.

## Growing the same controller across embodiments

Keep the robot, scene, sensor sources and conversational endpoint independently selectable.

| Capability | Boundary to reuse | Microduck integration still needed |
| --- | --- | --- |
| Conversation | `voice_session_live` reads ordered `audio.input` and writes `stream_audio` | The adapter supplies laptop audio. A hardware deployment can bind another provider to these interfaces. |
| Expression sounds | Native expressions borrow `audio.output` for the full timeline. | Keep the shared speaker claim when routing native calls to a hardware speaker that also plays conversation. |
| Vision and range | Shared `camera.rgb` frames and a separate timestamped range stream | Publish the rendered or physical camera through the same image contract. Preserve zone validity, units, capture times and sensor pose on depth frames. Keep overhead simulator coordinates outside the planner. |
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

The [saved inventory](../profiles/microduck/companion.manifest.json) includes the duck's operations and state stream as well as laptop audio. Offline export opens no devices and needs no API key.

```bash
uv run --locked python scripts/render_behavior_diagram.py microduck/companion
```

Run the optional provider contract tests with both local packages installed in a temporary environment.

```bash
uv run --locked --with-editable ./behavior_adapter --with-editable "$HOME/microduck_adapter" python -m unittest discover -s tests -p test_microduck.py
```
