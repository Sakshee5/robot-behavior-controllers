# Behavior controllers

Start with a synthetic moving mug and a simulated lamp. The demo uses no camera, microphone, external service or API key. Both the dashboard and the optional hardware service bind to the local computer. Keep the hardware_sdk and robot_lamp_sdk checkouts beside this repo. uv installs both as editable local dependencies.

## Try it in PowerShell

Run these commands from this directory. The first two set up a fresh checkout. The viewer dependencies are only needed for the 3D view.

```powershell
uv sync --locked
npm.cmd --prefix ../robot_lamp_sdk/sim ci --ignore-scripts
uv run behaviors check profiles/lamp_noodle/tracking.yaml
uv run behaviors ready profiles/lamp_noodle/tracking.yaml
uv run behaviors serve profiles/lamp_noodle/tracking.yaml
```

Open [Lamp studio](http://127.0.0.1:8765/). Select **Follow object** with mug as the target. Click **Acknowledge** to borrow motion for three nods. Check that follow regains motion. Click **Capture frame** to see the current synthetic marker. Click **Stop** on the follower to end that run. Ctrl+C shuts down the controller and releases the robot lock.

- `check` validates names, dependencies and SDK descriptions without opening sessions. It prints the resolved behavior catalog.
- `ready` opens required providers, waits for declared launch services to become ready and shuts them down. It issues zero on-demand commands.
- `serve` performs the same checks and then accepts local HTTP commands. A startup failure exits with an error. If a required worker fails later, the runtime becomes unready and rejects new work. Restart the profile after resolving the cause.

## Profiles

The [tracking profile](profiles/lamp_noodle/tracking.yaml) is a YAML list. Order is irrelevant. The folder chooses the robot ID. The [gestures profile](profiles/lamp_noodle/gestures.yaml) runs on the same robot without opening a camera. Stop tracking's **profile** before switching. A [second simulated lamp](profiles/lamp_pepper/tracking.yaml) may run concurrently on another port.

```powershell
uv run behaviors serve profiles/lamp_pepper/tracking.yaml --port 8766
```

These are two simulated deployments. The launcher accepts explicit physical camera selection. Assign different devices to physical instances. Robot IDs isolate the controllers, but cannot partition a single USB camera.

## Connect to a separate hardware service

The hardware adapter selects devices and resources. Behavior profiles select behaviors. Match the adapter's `--robot` argument to the behavior profile's parent folder. From the sibling hardware_sdk checkout, inspect the bundled desk profile and then start the RealSense camera, microphone and speaker.

```powershell
uv run --locked hardware check desk --robot lamp_noodle
uv run --locked --all-extras hardware serve desk --robot lamp_noodle
```

From this directory in another terminal, start the controller with the path to your local detector model.

```powershell
uv run --locked --extra vision behaviors serve profiles/lamp_noodle/tracking.yaml --hardware-port 8764 --model ../../robot-lamp-noodle/assets/models/yolo26n.onnx
```

The controller requests resources under `lamp_noodle`. A missing service, a different namespace or a missing required stream fails startup. The service keeps its devices open when the controller stops. Stop the hardware process separately with Ctrl+C. Use a different port for each service on this machine.

The SDK's `adapter/profiles/desk.yaml` exposes all five resources. To serve a different robot, reuse the desk profile with its robot ID. Audio, depth and point cloud interfaces appear in the inventory when configured. The sample behaviors consume color images only.

## Optional local webcam

The optional vision extra loads the same YOLO26n ONNX export as the original Noodle project. The weights stay outside Git. Replace the path below with the model file on this machine. On Windows the D435 RGB selector is `--camera realsense-d435` with ffmpeg installed. The example below uses camera 0. Only use this when you intend to open that camera.

```powershell
uv run --extra vision behaviors serve profiles/lamp_noodle/tracking.yaml --camera 0 --model ../../robot-lamp-noodle/assets/models/yolo26n.onnx
```

The lamp body remains simulated. Its fixed projection is an approximation for a desktop camera. The detector must successfully process a fresh frame before the profile becomes ready. Zero detections are a valid result.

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

The optional browser smoke test uses an installed Chrome and an ephemeral loopback port. Stop other lamp_noodle controllers first.
