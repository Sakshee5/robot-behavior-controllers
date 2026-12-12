# Behavior controllers

Run behaviors against one [robot lamp service](https://github.com/Sakshee5/robot-lamp-sdk). The service owns the body, camera and audio. The controller resolves a list of behaviors under the same robot ID and manages claims, cancellation and interruptions.

## Try it in PowerShell

Keep the `robot_lamp_sdk` and `behavior_controllers` checkouts beside each other. Both use `uv`. The 3D viewer also needs Node.js. The demo uses a simulated lamp and a synthetic moving mug.

### Terminal 1 in robot_lamp_sdk

```powershell
npm.cmd --prefix sim ci --ignore-scripts
uv run --locked robot serve demo --robot lamp_noodle
```

### Terminal 2 in behavior_controllers

```powershell
uv sync --locked
uv run --locked behaviors check profiles/lamp_noodle/tracking.yaml
uv run --locked behaviors ready profiles/lamp_noodle/tracking.yaml
uv run --locked behaviors serve profiles/lamp_noodle/tracking.yaml
```

Open [Lamp studio](http://127.0.0.1:8765/). Select **Follow object** with mug as the target. Click **Acknowledge** to borrow motion for three nods. Check that follow regains motion. Click **Capture frame** to see the current synthetic marker. Click **Stop** on the follower to end that run. Ctrl+C shuts down the controller and releases the robot lock.

- `check` validates names, dependencies and SDK descriptions without opening sessions. It prints the resolved behavior catalog.
- `ready` opens required providers, waits for declared launch services to become ready and shuts them down. It issues zero on-demand commands.
- `serve` performs the same checks and then accepts local HTTP commands. A startup failure exits with an error. If a required worker fails later, the runtime becomes unready and rejects new work. Restart the profile after resolving the cause.

## Profiles and direct capabilities

The [tracking profile](profiles/lamp_noodle/tracking.yaml) lists behaviors. The parent folder supplies the robot ID. [Gestures](profiles/lamp_noodle/gestures.yaml) uses the same robot. Stop the active controller before switching profiles. The robot service can stay running.

A profile can also list a published capability directly. For example, save this list as `profiles/lamp_noodle/skills.yaml`.

```yaml
- nod
- blink
- set_light
- dance_gangnam
- acknowledge
```

`nod` and `blink` can overlap. The dance claims both motion and lighting. The composed behavior `acknowledge` runs three nods. Direct capabilities must appear in both the robot's published inventory and your behavior profile. Use the HTTP API for skills without a dashboard button.

```powershell
uv run --locked behaviors serve profiles/lamp_noodle/skills.yaml
```

From a separate terminal, call a direct capability with arguments.

```powershell
$body = '{"name":"set_light","arguments":{"brightness":0.5}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/actions/run_behavior -ContentType application/json -Body $body
```

## Physical camera and audio

In the SDK terminal, replace the demo with the bundled desk service. This opens a RealSense camera and default microphone and checks speaker settings. The body is simulated.

```powershell
uv run --locked --all-extras robot serve desk --robot lamp_noodle
```

For tracking, supply your local YOLO26n ONNX export in the controller terminal.

```powershell
uv run --locked --extra vision behaviors serve profiles/lamp_noodle/tracking.yaml --model ../../robot-lamp-noodle/assets/models/yolo26n.onnx
```

Use a custom robot profile for a webcam or a subset of resources. The SDK README includes an example. Stop the controller and robot service separately with Ctrl+C. A mismatched namespace, missing service or missing dependency fails startup.

For a second simulated instance, run `uv run --locked robot serve demo --robot lamp_pepper --port 8767` in the SDK checkout. Then run `uv run --locked behaviors serve profiles/lamp_pepper/tracking.yaml --robot-port 8767 --port 8766` in this checkout.

## API

| Request | Result |
|---|---|
| GET /api/v1/actions | Robot ID, provider manifests, resolved behavior declarations and launch order |
| GET /api/v1/state | Readiness, active runs, claims and simulated pose |
| GET /api/v1/resources | Owners per local resource |
| POST /api/v1/actions/run_behavior | Start an explicit behavior by name with optional arguments |
| GET /api/v1/runs/{run_id} | Live or retained receipt |
| POST /api/v1/actions/cancel_run | End a run by run_id |

```powershell
$body = '{"name":"follow_object","arguments":{"object":"mug"}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/actions/run_behavior -ContentType application/json -Body $body
```

Tracked requests return HTTP 200. Inspect status and terminal reason. A new target while a different follow is active returns already_running in this prototype. Stop the first run before changing targets. An eligible repeated request for the same target reuses its run ID. The last 128 terminal receipts are held in memory.

## Where to extend it

1. Read the [v1 adapter contract](docs/adapter-v1.md) and [protocols](src/behavior_controllers/runtime/provider.py). Only deployment code needs concrete SDKs.
2. Declare a [behavior](src/behavior_controllers/behaviors/schema/contract.py) with startup_dependency_checks, argument metadata, start mode and rules. Implement its handler next to its declaration. For example, see [capture](src/behavior_controllers/behaviors/capture_frame.py) and [follow](src/behavior_controllers/behaviors/follow_object.py).
3. Register it in the [catalog](src/behavior_controllers/behaviors/__init__.py) and list it in an instance's YAML. The [resolver](src/behavior_controllers/runtime/resolve.py) validates enabled dependencies and derives physical claims. A ready dependency must be a listed launch service with the expected output. A declared dependency only requires inclusion. Pass a named check evaluator to resolve for additional checks.
4. Test startup failure and cleanup as well as success. Use the HTTP API for new behaviors. The starter dashboard has controls tailored to the four examples.

This version supports explicit requests, launch workers, single-resource loans, shared reads and a same-machine hardware service. Event and schedule triggers, complex replacement policies, voice behaviors, cross-machine transports and the full offline explorer remain future work.

## Verification

```powershell
uv run --locked python -m unittest discover -s tests -v
uv run --locked --with playwright python scripts/browser_smoke.py
```

The browser smoke test needs Chrome and a running demo robot. Stop other lamp_noodle controllers first. It creates its own HTTP server on an ephemeral loopback port. The unit tests run without an external service.
