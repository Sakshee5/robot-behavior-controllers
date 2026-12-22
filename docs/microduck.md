# Microduck in Behavior Studio

The [sim profile](../profiles/microduck/sim.yaml) uses Pollen's local MuJoCo simulation and pretrained policies. It runs manual motions from Studio or the HTTP API. It needs no robot, training, webcam, microphone or API key.

## Run

Use the separate `microduck_adapter` checkout and follow its README for the one-time Linux setup. It installs the [runtime](https://github.com/pollen-robotics/microduck) and [simulation assets](https://github.com/pollen-robotics/microduck_rl) beside the adapter. The controller worktree only needs its usual locked environment. From this controller checkout, if the adapter is in your home directory, run

```bash
bash ~/microduck_adapter/studio.sh
```

Wait for `READY microduck`, then open [Studio](http://127.0.0.1:8765/) or [Explorer](http://127.0.0.1:8765/explorer). Drag the simulator to orbit, scroll to zoom and double-click to reset the view. Press Ctrl+C in the launcher terminal to stop the session.

## Try two behaviors at once

1. Start **Walk**. The default is three seconds forward. Use the options button to choose a left or right turn, or change the duration between 0.5 and 8 seconds.
2. While walking, press **Acknowledge**. The legs keep moving during the nod. **Curious**, **Excited** and **Shy** also use the head alone. **Spin** turns the legs back and forth.
3. Try **Neutral** during a walk and a head gesture. It can interrupt both and requests a centered, stationary stance. The duck's own idle gaze may resume afterward.
4. With motion free, choose **Sit** and then **Stand**. Both claim the head and legs. Let the posture settle before starting another action. A cancelled sit or rise finishes its committed transition. Walk and gestures require standing.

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
