# Robot adapter v1

An adapter tells the controller which streams it can read and which operations it can start. Version 1 defines the Python methods and JSON description for that exchange. One robot service provides the body, camera and audio on the same computer. The controller still sees a Python session and operation handles. The SDKs have no dependency on this repo.

See [Python protocols](../src/behavior_controllers/runtime/provider.py), [validation and resolution](../src/behavior_controllers/runtime/resolve.py) and [compatibility tests](../tests/test_runtime.py).

## Identity and discovery

A deployment supplies one robot ID. A provider implements `describe()` without opening devices or starting operations. Example from the camera adapter:

```json
{
  "version": 1,
  "robot_id": "lamp_noodle",
  "provider": "camera",
  "resources": ["camera.rgb"],
  "streams": {
    "camera.rgb": {
      "output": "bgr8.v1",
      "claims": {"camera.rgb": "read"}
    }
  },
  "operations": {
    "capture_frame": {
      "input": "empty.v1",
      "output": "timestamped-png.v1",
      "claims": {"camera.rgb": "read"}
    }
  }
}
```

- Reject an unknown version, mismatched robot ID, duplicate provider ID, ambiguous stream or operation name, or a claim outside the provider's resource inventory. Descriptions stay stable while the profile runs.
- All names are local to a robot. A client can display `lamp_noodle/camera.rgb`. A profile chooses its robot from its parent folder. The YAML contains behavior names only.
- Resources identify contention. Stream names identify data. Operation names identify calls. Reads share across behaviors. A write excludes readers and other writers. Multiple interfaces can refer to the same resource. Merge claims for one invocation and take the stronger access. A run must acquire all its claims before starting an operation.
- Compare schema IDs exactly. Introduce a new schema ID when payload meaning, coordinates or units change. A future transport adapter must normalize timestamps and carry the same semantics. SDK callbacks never decide which behavior wins a conflict.

## Robot namespaces

The SDK's `adapter/resources.py` lists selectable resources. Each device in `adapter/profiles/lamp_noodle/laptop.yaml` declares a `resources` list. The service exposes only the named resources. For example, a RealSense entry with `resources: [camera.rgb]` starts only color capture. Omit a device to leave it closed.

Both processes take the robot ID from the parent folder and the config from the YAML filename stem. Use the same short name in both terminals, for example `lamp_noodle/laptop`. The controller sends the robot ID and config on every request. The service rejects mismatches. Discovery includes the simulator URL. The processes share the monotonic clock on one computer. This identity check does not authenticate local clients.

The controller opens a connection per required provider. All providers in a profile share one SDK `Robot`. Multiple clients may read samples. For snapshots, `session.start("capture_frame", {})` returns a handle to a PNG and its original capture timestamp. The controller checks the image age upon receipt, including encoding and transfer time. It rejects future timestamps and frames older than 200 ms. Only consumers that need raw pixels, such as the detector, read `camera.rgb` directly.

Starting new audio replaces any previous playback. Disconnecting cancels only outputs still playing from that client. The service releases finished operations and retains up to 128 uncollected final states per connection. Older uncollected handles expire. Once the client has read a final state, the handle caches it locally.

## Robot capabilities

The laptop robot profile uses `capabilities: all` to publish the native lamp catalog. Profiles can also list allowed capabilities individually. The SDK derives write claims from each capability's motion and lighting tracks. An operation with a public `parameters` schema can be listed by name in a controller profile, for example `nod` or `set_light`. A direct behavior forwards its arguments and polls the resulting handle. Composed behaviors such as `acknowledge` can invoke published operations without exposing each operation separately as a behavior.

A service connection can own multiple handles. Cancellation is scoped to one handle. Disconnecting cancels its active commands. Reading `lamp.state` does not block motion or lighting.

## Session and operation lifecycle

1. `provider.open()` is a context manager. Enter once per required provider after static validation. Return only when the device is usable, or raise an exception with the local cause and unwind partial initialization. The runtime closes sessions in reverse order after stopping workers.
2. `session.latest(stream)` returns `(observed_at, payload)`. Use monotonic seconds in the controller clock domain. Callers treat samples as read-only. Never silently replace a missing sample with an empty success. Multiple readers use the same session.
3. `session.start(name, arguments)` validates inputs and returns a handle. `handle.poll()` reports a dictionary with `status` and `result`. Status is `running`, `completed` or `cancelled`. Successful completion makes the result available. Immediate operations are complete on first poll. Report device errors by raising an exception. `cancel()` is idempotent and affects only that handle.
4. The controller arbitrates resource claims among its behaviors. A direct SDK command bypasses the controller and replaces the affected outputs, even across clients. A partially interrupted action remains running while its other outputs play, then reports `cancelled`. Background readers can call `latest` concurrently. No provider is allowed to move the body merely to validate an interface.

## Schema registry for the prototype

| Schema ID | Meaning |
|---|---|
| `empty.v1` | Empty argument object |
| `image-point.v1` | Normalized x and y from the top left, each 0 to 1, plus positive width-to-height aspect. Only advertise this operation when calibrated. The simulator uses a fixed plane in the lamp base frame. |
| `joint-targets.v1` | Joint names and target angles in degrees in a joints object, with optional duration_s |
| `greeting-target.v1` | A target object with base-frame x, y and z in metres |
| `light.v1` | At least one of brightness from 0 to 1 and color as #RRGGBB |
| `playback.v1` | SDK action name, duration_s and optional phase information. Poll for actual completion. |
| `lamp-state.v1` | Joint angles in degrees, motion, LED color and brightness, light effect, neutral flag and optional aim target |
| `bgr8.v1` | Read-only H × W × 3 uint8 NumPy image in OpenCV BGR order |
| `aligned-rgbd.v1` | `camera.rgbd` returns a BGR image and aligned H × W float32 depth in metres from one synchronized frameset |
| `xyz-metres.v1` | `camera.pointcloud` returns H × W × 3 float32 XYZ in metres in the aligned camera frame |
| `mono-f32.v1` | `audio.input` returns the latest mono float32 block. `audio.output` accepts a samples field containing a mono array in [−1, 1] and returns `empty.v1` on completion. Both descriptors include sample_rate in Hz. |
| `timestamped-png.v1` | PNG with `data_base64`, `mime_type`, source `aspect` and the camera's monotonic capture `timestamp` in seconds |

The detector's `object-tracks.v1` is a behavior output. Its immutable scene carries timestamp, image aspect and tracks with IDs, normalized boxes and last seen times. It is checked as a producer dependency. SDKs do not need to implement detection.

## Adding another provider

Implement the three protocols, declare only supported operations and expose explicit claims. Register the provider in the deployment launcher and pass it to the generic resolver. Test missing calibration, incorrect IDs, simultaneous claims, cancellation on shutdown and wrong schema IDs. The SDK can keep its native API. New behavior declarations depend only on the public provider interfaces.
