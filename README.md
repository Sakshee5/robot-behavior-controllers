# Behavior controllers

Run `uv run noodle` in [robot_lamp_sdk](https://github.com/Sakshee5/robot-lamp-sdk) for the 3D lamp, live webcam preview and interactive Python prompt. The controller is optional.

See [How the controller communicates with robots](docs/communication.md) for the path from Python to the lamp, how ROS 2 or Zenoh adapters could fit, and what changes as you add robots.

See [the behavior contract and lifecycle](docs/behavior-contract.md) for the run state diagram, outcomes, resource ownership and recovery. [Adding a new behavior](docs/adding-a-behavior.md) covers writing handlers, composing children, triggering runs and extending the schema.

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
| POST /api/v1/actions/cancel_run | Request cancellation of a root by run_id |
| POST /api/v1/actions/schedule_behavior | Schedule one or more starts using delay_s and optional interval_s |
| GET /api/v1/schedules | List active timers and their last run IDs |
| POST /api/v1/actions/cancel_schedule | Stop future starts by schedule_id |

```powershell
$body = '{"name":"follow_object","arguments":{"object":"bottle"}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/actions/run_behavior -ContentType application/json -Body $body
```

Tracked requests return HTTP 200. Inspect status and terminal reason. A new target while a different follow is active returns already_running in this prototype. Stop the first run before changing targets. An eligible repeated request for the same target reuses its run ID. The last 128 terminal receipts are held in memory.

## Where to extend it

- [Add a behavior](docs/adding-a-behavior.md) or enable an existing SDK operation by name.
- [Register an adapter](docs/adapter-v1.md#registering-an-adapter) that implements the [provider protocols](src/behavior_controllers/adapters/protocols.py).
- [Read the contract](docs/behavior-contract.md) before changing arbitration or execution. Successful cancellation returns `CANCELLED`. A run in `FINALIZING` can still own resources. The optional `dance_from_neutral` example demonstrates setup and restoration without changing the seven default behaviors.

## Verification

```powershell
uv run --inexact python -m unittest discover -s tests -v
uv run --inexact --with playwright python scripts/browser_smoke.py
```

The deployment tests run without the lamp SDK. Install the lamp adapter as above to include the runtime integration tests and run the browser test. The browser test uses installed Chrome, temporary loopback servers and mock devices. Stop any other lamp_noodle controller first. Neither suite needs physical hardware.
