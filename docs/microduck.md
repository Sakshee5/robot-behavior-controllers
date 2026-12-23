# Microduck in Behavior Studio

The [companion profile](../profiles/microduck/companion.yaml) runs Microduck in Pollen's local MuJoCo simulation with its pretrained policies and six community policies. Request actions by voice, in Studio or through the HTTP API.

## Run

Follow the [Microduck adapter setup](https://github.com/Sakshee5/microduck-adapter#setup) in Linux or WSL 2. Keep the [runtime](https://github.com/pollen-robotics/microduck) and [simulation assets](https://github.com/pollen-robotics/microduck_rl) beside the adapter. Set `OPENAI_API_KEY` in the controller environment or its local `.env` file. The adapter supplies microphone and speaker audio through PulseAudio. WSLg routes these devices through Windows.

The `voice_session_live` service starts automatically and sends microphone audio to OpenAI, even with Studio closed. API charges can apply. Stop the launcher with Ctrl+C to end the session.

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

Both connections use localhost. Windows reaches the WSL adapter on port 8764 and the embedded viewer on 8766. A controller and browser on another computer need forwarding for both ports. The API key and controller data belong on the controller host. Audio stays with the adapter.

### Linux controller and simulator together

From the configured Linux controller checkout, run

```bash
bash ~/microduck_adapter/studio.sh
```

Wait for `READY microduck`, then open [Studio](http://127.0.0.1:8765/) or [Explorer](http://127.0.0.1:8765/explorer). Drag the simulator to orbit, scroll to zoom and double-click to reset the view. Press Ctrl+C in the launcher terminal to stop the session.

## Explore the apartment

Use the same controller profile and select the scene when launching the simulator. For the Windows controller, append `companion --adapter-only` to the WSL command below.

```bash
DUCK_SIM_SCENE=apartment bash ~/microduck_adapter/studio.sh
```

The first apartment launch downloads [Pollen's original six-room layout](https://github.com/pollen-robotics/microduck_rl/blob/96a6d9b4b4947d7d96ab5957dfef2029bbb77a73/src/mjlab_microduck/robot/microduck/apartment.xml). The adapter combines its static walls, floors and furniture with the current robot model. Loose objects are omitted because the viewer receives only the duck's pose. The overhead marker shows the simulator's position. It does not measure localization accuracy. The duck can hit furniture, drift or fall near stairs. Use short walks here and the flat floor for gait tests.

Choose **Orbit** to follow the duck, **Overhead** to see the layout, **Head view** for a reconstructed first-person view or **Depth** for the simulated 8×8 time-of-flight readings in metres. The depth grid reads the body simulator directly. These views are for inspection. The duck state stream carries motion feedback.

## When the viewer moves without a run

The viewer reads MuJoCo directly. Pollen's `robotd` balances at zero commanded velocity, looks around and yawns between requests. The policy label `walk` also means standing balance. Check the velocity and active runs before interpreting it as travel.

The adapter separately subscribes to `robot.state`. A stale or disconnected stream blocks new motion requests from Studio, voice and the API before acquisition. Voice can still answer questions. The adapter reopens both sockets and waits for fresh feedback. A motion interrupted by connection loss stays bound to the old session and fails. It is never replayed. Check the current posture before repeating it, since a native expression or skill already sent to the daemon may still finish.

## Give the duck a reaction

Click **Sound off** inside the simulator to enable browser playback. Leave it off if you already hear the duck through the simulator host. Hover over an action in Studio to see its cue. Try **Curious chirp**, **Nod fast**, **Laugh** and **Cheer**, one at a time.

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

The 13 native expressions play with a synchronized beak and voice. **Devastated** leaves the duck seated. Use **Stand** before another expression or trick. If you stop a committed timeline, the run stays in `FINALIZING` with its claims held until the motion settles. Voice continues during this interval. Running is a short burst and can veer off course. Kicks and ground picks have no object detection or success sensor.

## Talk to Microduck

Once the controller reports ready, speak directly to the laptop. The viewer's **Sound** switch only affects native duck calls.

Try “I just won my first race!”, “Do a cheer” or “Show me a little hop.” Watch the behavior trace for delegated actions. The [expressive prompt set](../src/behavior_controllers/behaviors/helpers/voice/prompts/expressive) encourages a fitting reaction and reserves tricks and travel for explicit requests. The 26 available actions use the same descriptions as Studio. The model receives audio and tool results without camera or depth input.

If the duck cannot hear you, check `pactl info` on the adapter host. A default source of `auto_null.monitor` indicates a dummy device. Select a working microphone and output before launching.

## Growing the same controller across embodiments

Keep the robot, scene, sensor sources and conversational endpoint independently selectable.

| Capability | Boundary to reuse | Microduck integration still needed |
| --- | --- | --- |
| Conversation | `voice_session_live` reads ordered `audio.input` and writes `stream_audio` | The adapter supplies laptop audio. A hardware deployment can bind another provider to these interfaces. |
| Expression sounds | `duck.voice` reserves one native vocalization | Coordinate with the speech output when they share a speaker. Use one playback path and pause or lower speech during a chirp. Keep listening independent of speaker ownership. |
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

The [saved inventory](../profiles/microduck/companion.manifest.json) includes the duck's operations and state stream as well as laptop audio. Offline export opens no devices and needs no API key. The viewer URL is available only with the live adapter.

```bash
uv run --locked python scripts/render_behavior_diagram.py microduck/companion
```

Run the optional provider contract tests with both local packages installed in a temporary environment.

```bash
uv run --locked --with-editable ./behavior_adapter --with-editable "$HOME/microduck_adapter" python -m unittest discover -s tests -p test_microduck.py
```
