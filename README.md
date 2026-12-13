# Behavior controllers

Run `uv run noodle` in [robot_lamp_sdk](https://github.com/Sakshee5/robot-lamp-sdk) for the 3D lamp, live webcam preview and interactive Python prompt. The controller is optional.

See [How the controller communicates with robots](docs/communication.md) for the path from Python to the lamp, how ROS 2 or Zenoh adapters could fit, and what changes as you add robots.

## Run coordinated behaviors

The controller installs independently of any robot SDK. For the lamp deployment, keep the two checkouts beside each other. Install the viewer once with `npm.cmd --prefix sim ci --ignore-scripts` in the SDK. In the controller checkout, install the lamp adapter into the project environment.

```powershell
uv sync --inexact
uv pip install -e ../robot_lamp_sdk
```

The launcher automatically loads the sole installed adapter. If several are installed, add `--adapter lamp` to the controller command. After an exact `uv sync`, reinstall the adapter or use `uv run --with-editable ../robot_lamp_sdk behaviors serve lamp_noodle/laptop` for a single run. Exit any interactive Noodle prompt before serving the same devices.

| Terminal | Command |
|---|---|
| robot_lamp_sdk | `uv run robot serve lamp_noodle/laptop` |
| behavior_controllers | `uv run behaviors serve lamp_noodle/laptop` |

The SDK owns the devices and serves the read-only simulator without opening a browser. The controller dashboard embeds the simulator alongside the controls. The [laptop controller](profiles/lamp_noodle/laptop.yaml) enables all four built-in behaviors and the three dances. Its detector uses the YOLO26n ONNX export at `assets/models/yolo26n.onnx` or the path supplied with `--model PATH`. The model is local and ignored by Git. Only the controller needs this file.

Open [Behavior controls](http://127.0.0.1:8765/) to follow a visible object, capture a frame or run **Acknowledge**. The dance buttons play the bundled recordings through the robot speaker. Stop a dance from its active run to cancel motion, lighting and music together. Stop each process with Ctrl+C in its own terminal.

## Profiles

Use the same `<robot>/<config>` in both commands. The lamp adapter reads `adapter/profiles/<robot>/<config>.yaml` for devices, resources and allowed capabilities. The controller reads `profiles/<robot>/<config>.yaml` for the list of behaviors. A different robot or filename fails discovery. Explicit YAML paths work too.

- `uv run behaviors check lamp_noodle/laptop` validates the profile against the running service without opening sessions.
- `uv run behaviors ready lamp_noodle/laptop` opens required providers, waits for workers and shuts down.
- `uv run behaviors serve lamp_noodle/laptop` also accepts HTTP commands. If a required worker fails, the runtime rejects new work until restarted.

To call a published capability through the controller, add its name to the matching behavior list and restart the controller. For example, after adding `- set_light` to the laptop profile, use PowerShell.

```powershell
$body = '{"name":"set_light","arguments":{"brightness":0.5}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/actions/run_behavior -ContentType application/json -Body $body
```

## API

| Request | Result |
|---|---|
| GET /api/v1/actions | Robot ID, provider manifests, resolved behavior declarations and launch order |
| GET /api/v1/state | Readiness, active runs, claims and simulated pose. Add `?pose=0` to skip reading the pose. |
| GET /api/v1/resources | Owners per local resource |
| POST /api/v1/actions/run_behavior | Start an explicit behavior by name with optional arguments |
| GET /api/v1/runs/{run_id} | Live or retained receipt |
| POST /api/v1/actions/cancel_run | End a run by run_id |

```powershell
$body = '{"name":"follow_object","arguments":{"object":"bottle"}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/actions/run_behavior -ContentType application/json -Body $body
```

Tracked requests return HTTP 200. Inspect status and terminal reason. A new target while a different follow is active returns already_running in this prototype. Stop the first run before changing targets. An eligible repeated request for the same target reuses its run ID. The last 128 terminal receipts are held in memory.

## Where to extend it

1. To connect a new robot, [register an adapter](docs/adapter-v1.md#registering-an-adapter) that implements the [provider protocols](src/behavior_controllers/runtime/provider.py). The adapter can wrap an unchanged third-party SDK.
2. Declare a [behavior](src/behavior_controllers/behaviors/schema/contract.py) with startup_dependency_checks, argument metadata, start mode and rules. Implement its handler next to its declaration. For example, see [capture](src/behavior_controllers/behaviors/capture_frame.py) and [follow](src/behavior_controllers/behaviors/follow_object.py).
3. Register it in the [catalog](src/behavior_controllers/behaviors/__init__.py) and list it in an instance's YAML. The [resolver](src/behavior_controllers/runtime/resolve.py) validates enabled dependencies and derives physical claims. A ready dependency must be a listed launch service with the expected output. A declared dependency only requires inclusion. Pass a named check evaluator to resolve for additional checks.
4. Test startup failure and cleanup as well as success. Use the HTTP API for new behaviors. The starter dashboard has a target field for object following and buttons for explicit behaviors.

This version supports explicit requests, launch workers, single-resource loans, shared reads and a same-machine hardware service. Event and schedule triggers, complex replacement policies, voice behaviors, cross-machine transports and the full offline explorer remain future work.

## Verification

```powershell
uv run python -m unittest discover -s tests -v
uv run --with playwright python scripts/browser_smoke.py
```

The deployment tests run without the lamp SDK. Install the lamp adapter as above to include the runtime integration tests and run the browser test. The browser test uses installed Chrome, temporary loopback servers and mock devices. Stop any other lamp_noodle controller first. Neither suite needs physical hardware.
