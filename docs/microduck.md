# Microduck in Behavior Studio

The [sim profile](../profiles/microduck/sim.yaml) uses Pollen's local MuJoCo simulation, its pretrained policies and six community policies. It runs manual motions from Studio or the HTTP API. It needs no robot, training, webcam, microphone or API key.

## Run

Use the separate [Microduck adapter](https://github.com/Sakshee5/microduck-adapter) checkout and follow its README for the one-time Linux setup. It installs the [runtime](https://github.com/pollen-robotics/microduck) and [simulation assets](https://github.com/pollen-robotics/microduck_rl) beside the adapter. The controller worktree only needs its usual locked environment. From this controller checkout, if the adapter is in your home directory, run

```bash
bash ~/microduck_adapter/studio.sh
```

Wait for `READY microduck`, then open [Studio](http://127.0.0.1:8765/) or [Explorer](http://127.0.0.1:8765/explorer). Drag the simulator to orbit, scroll to zoom and double-click to reset the view. Press Ctrl+C in the launcher terminal to stop the session.

## Explore the apartment

Use the same controller profile and select the scene when launching the simulator.

```bash
DUCK_SIM_SCENE=apartment bash ~/microduck_adapter/studio.sh
```

The first apartment launch downloads [Pollen's original six-room layout](https://github.com/pollen-robotics/microduck_rl/blob/96a6d9b4b4947d7d96ab5957dfef2029bbb77a73/src/mjlab_microduck/robot/microduck/apartment.xml). The adapter combines its static walls, floors and furniture with the current robot model. Loose objects are omitted because the viewer receives only the duck's pose. The overhead marker shows the simulator's position. It does not measure localization accuracy. The duck can hit furniture, drift or fall near stairs. Use short walks here and the flat floor for gait tests.

Choose **Orbit** to follow the duck, **Overhead** to see the layout, **Head view** for a reconstructed first-person view or **Depth** for the simulated 8×8 time-of-flight readings in metres. The depth grid reads the body simulator directly. These views are for inspection. The duck state stream carries motion feedback.

## When the viewer moves without a run

The viewer reads MuJoCo directly. Pollen's `robotd` balances at zero commanded velocity, looks around and yawns between requests. The policy label `walk` also means standing balance. Check the velocity and active runs before interpreting it as travel.

The adapter separately subscribes to `robot.state`. A stale or disconnected stream makes Studio unavailable for new actions. The adapter reopens both sockets and waits for fresh feedback. A motion interrupted by connection loss stays bound to the old session and fails. It is never replayed. Check the current posture before repeating it, since a native expression or skill already sent to the daemon may still finish.

## Give the duck a reaction

Click **Sound off** inside the simulator to enable browser playback. Leave it off if you already hear the duck through the simulator host. Hover over an action in Studio to see its cue. Try **Curious**, **Yes fast**, **Laugh** and **Cheer**, one at a time.

| Situation | Behaviors |
| --- | --- |
| Explore a surprising idea or think it over | Curious, Mmh |
| Agree, eagerly accept or decline | Yes, Yes fast, No |
| Share a joke or celebrate | Laugh, Cheer for a happy call, Excited for hops |
| Act out a character during a game | Angry, Defiant, Impatient, Mock |
| React to a small loss or stage a dramatic defeat | Sad, Devastated |
| Perform a trick | Flamingo, Polite bow, Moonwalk, Mad spin, Running |
| Play with a prop | Kick left, Kick right, Ground pick |
| Move or change posture | Walk, Sit, Stand, Neutral |

The 13 native expressions play with a synchronized beak and voice. **Devastated** leaves the duck seated. Use **Stand** before another expression or trick. A committed timeline keeps playing even if you cancel the controller run, so wait for it to finish. Running is a short burst and can veer off course. Kicks and ground picks have no object detection or success sensor.

## Talk to Microduck

The [companion profile](../profiles/microduck/companion.yaml) adds the shared `voice_session` service. Set `OPENAI_API_KEY` in the controller environment or its local `.env` file. Launch from this checkout with

```bash
DUCK_SIM_SCENE=apartment bash ~/microduck_adapter/studio.sh companion
```

Open [Studio](http://127.0.0.1:8765/) in a browser on the laptop with the mic and speakers. If the simulator runs on another computer, forward all three loopback ports from the laptop first. Replace `sim-host` with the SSH destination.

```bash
ssh -N -L 8765:127.0.0.1:8765 -L 8766:127.0.0.1:8766 -L 8767:127.0.0.1:8767 sim-host
```

Choose **Start talking**, grant microphone access and wait for **Listening**. The browser uses the laptop's selected input and default output. Audio goes to OpenAI through the controller during the session and API charges can apply. The key stays on the controller. The viewer's **Sound** switch independently enables native duck calls. Headphones help when using both.

Try “I just won my first race!”, “Do a cheer” or “Show me a little hop.” Watch the behavior trace for delegated actions. The [expressive personality](../src/behavior_controllers/behaviors/voice_session/prompts/personalities/expressive/interaction.md) encourages a fitting reaction and reserves tricks and travel for explicit requests. The 26 available actions use the same descriptions as Studio. The model receives audio and tool results without camera or depth input.

**Stop talking** or close the tab to release the mic, discard queued speech and end the conversation. Closing voice does not cancel a motion already accepted by the controller. Use the trace to stop a run. Only one tab can talk at a time. If the mic level stays flat, check the browser's input selection. A silent host audio device cannot capture speech.

## Growing the same controller across embodiments

Keep the robot, scene, sensor sources and conversational endpoint independently selectable. The companion profile adds voice separately so the manual simulator stays usable without audio devices, credentials or a model connection.

| Capability | Boundary to reuse | Microduck integration still needed |
| --- | --- | --- |
| Conversation | `voice_session` reads ordered `audio.input` and writes `stream_audio` | Studio supplies laptop audio. A hardware deployment can bind another provider to these interfaces. |
| Expression sounds | `duck.voice` reserves one native vocalization | Coordinate with the speech output when they share a speaker. Use one playback path and pause or lower speech during a chirp. Keep listening independent of speaker ownership. |
| Vision and range | Shared `camera.rgb` frames and a separate timestamped range stream | Publish the rendered or physical camera through the same image contract. Preserve zone validity, units, capture times and sensor pose on depth frames. Keep overhead simulator coordinates outside the planner. |
| Named destinations | `base.pose` with `localized-pose2d.v1` and `navigate_to` with `map-pose2d.v1` | Supply localization, map identity, path following, obstacle checks, loss handling and cancellation. Claim the same legs as walking and tricks. |
| Decisions | [Voice delegations and named places](turtlebot3.md) | Enable only behaviors whose dependencies the current profile satisfies. The planner requests a destination or reaction. The adapter owns continuous motion and stopping. |

For “go to the kitchen and cheer”, use the named-place behavior with a confirmed map pose. Wait for successful arrival and a stable stance before Cheer. On a blocked goal or lost localization, stop and report the failure. A timed Walk cannot certify arrival.

## Try the motions

1. Choose **Stand** if seated. **Sit** lowers the duck back down. Let each transition finish.
2. Choose **Excited**. The duck centers for a second, then does a short burst of two-foot hops using [Happy Hop](https://huggingface.co/joanfox/microduck-happy-hop). The adapter downloads and verifies the model on first launch. This simulation produces smaller, repeated hops because the runtime lacks the model's one-step action delay.
3. Start **Walk**. The default is three seconds forward. Use the options button to choose a left or right turn, or change the duration between 0.5 and 8 seconds.
4. Use **Neutral** to stop walking and center the duck. It can cancel Excited during preparation. Once hopping starts, it waits for the landing. Sit and Stand also finish their transitions when cancelled.

To test a turn using the [HTTP API](api.md):

```bash
curl -sS http://127.0.0.1:8765/api/v1/actions/run_behavior \
  -H 'Content-Type: application/json' \
  -d '{"name":"walk","arguments":{"direction":"turn_left","duration_s":2}}'
```

Inspect `GET /api/v1/state` for the current policy, velocity request, applied velocity, head pose, safety flags, odometry and loop rate. The `walk` policy also balances the stationary duck. Walking is time-based and travel varies with the simulated gait. A completed walk means the command interval ended and the adapter requested a stop. It does not certify a distance traveled.

## Offline Explorer

The [saved inventory](../profiles/microduck/sim.manifest.json) contains the operations and state stream. The viewer URL is available only with the live adapter.

```bash
uv run --locked python scripts/render_behavior_diagram.py microduck/sim
```

Run the optional provider contract tests with both local packages installed in a temporary environment.

```bash
uv run --locked --with-editable ./behavior_adapter --with-editable "$HOME/microduck_adapter" python -m unittest discover -s tests -p test_microduck.py
```
