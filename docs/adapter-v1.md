# Robot adapter v1

For a walkthrough of a command, a camera read and alternative transports, see [How the controller communicates with robots](communication.md).

## Who owns what

| Layer | Responsibility | Example |
| --- | --- | --- |
| Behavior controller | Choose when behaviors run, resolve requirements against the profile and enforce resource rules. Studio displays the streams and views the adapter advertises. | A fresh face can trigger `greet_person` when motion is available. |
| Adapter inside each robot SDK | Describe available streams, operations, schemas and claims. Translate calls and handle lifetimes between the controller and that SDK. | Map `greet_image` to a native gesture and declare the outputs it needs. |
| Robot SDK | Implement native capabilities, simulation, device selection, drivers and device lifetimes. Each SDK owns its laptop peripherals too. | Read the webcam once for all consumers and execute the robot's own greeting motion. |

For a new robot with matching capabilities, ship the adapter in its SDK and add a [controller profile](behavior-contract.md#profiles) with the behaviors and coordination rules it needs. The controller generates the resolved rules from that profile and the adapter description. Neither SDK needs another robot's package. Each SDK service runs in its own environment. The controller discovers providers over loopback.

See [Python protocols](../behavior_adapter/src/behavior_adapter/protocols.py), [manifest validation](../behavior_adapter/src/behavior_adapter/manifest.py), [behavior resolution](../src/behavior_controllers/runtime/dependency_resolver.py) and [compatibility tests](../tests/test_runtime.py).

## Serving an adapter

Install the [behavior_adapter package](../behavior_adapter/) alongside your SDK in its own environment. The controller installs the same transport package through its lockfile. It imports no SDK.

```python
from behavior_adapter import RobotServer, write_manifest

# providers belong to the SDK and implement describe() and open().
write_manifest("office.manifest.json", "cart", "office", providers)
with RobotServer("cart", providers, port=8764, config="office") as service:
    service.serve_forever()
```

Name the controller profile `profiles/cart/office.yaml`. Put the exported manifest next to it for offline Explorer. Live commands query the service and validate the actual inventory. Choose another service port with `--robot-port`. For discovery without a service, use `behaviors check cart/office --manifest profiles/cart/office.manifest.json`.

For example, suppose a cart can nod with its mast and return to neutral. Publish `nod` and `neutral` with `empty.v1` input, `playback.v1` output and a write claim on `mast.pan`. The controller can reuse two existing behaviors with this profile.

```yaml
behaviors: [acknowledge, neutral]
settings:
  acknowledge: {cycles: 1}
interrupts:
  - requester: neutral
    owner: acknowledge
```

Run `uv run behaviors check cart/office`, then `uv run behaviors export cart/office`. The resolver derives the interruption on `mast.pan` from the two claims. Edit the profile or adapter to change the rules and regenerate the files under `build/resolved/cart/office/`.

Applications that already have providers can use [`plan_from_profile`](../src/behavior_controllers/deployment.py) with a loaded profile or `plan_for` with a list of behavior names.

## Identity and discovery

A deployment supplies one robot ID. A provider implements `describe()` without opening devices or starting operations. Both SDKs use `robot check <robot>/<config>` to print a portable inventory. Add `--output PATH` to save the same JSON. It includes `protocol`, `robot_id`, `config` and a `providers` list. Live discovery can also include viewer URLs that only apply to a running service.

Here is one entry in `providers` for a camera-only deployment.

```json
{
  "version": 1,
  "robot_id": "lamp_noodle",
  "provider": "robot",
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
- All names are local to a robot. A client can display `lamp_noodle/camera.rgb`. A profile chooses its robot from its parent folder. The controller YAML selects behaviors and can set [loan permissions](behavior-contract.md#resource-ownership-and-concurrency).
- Resources identify contention. Stream names identify data. Operation names identify calls. Reads share across behaviors. A write excludes readers and other writers. Multiple interfaces can refer to the same resource. Merge claims for one invocation and take the stronger access. A run must acquire all its claims before starting an operation.
- Compare schema IDs exactly. Introduce a new schema ID when payload meaning, coordinates or units change. A future transport adapter must normalize timestamps and carry the same semantics. SDK callbacks never decide which behavior wins a conflict.
- Optionally mark one shared read stream per robot with `"role": "state"`. Its payload must be JSON serializable. The state API reads it only from an open provider and returns `null` when pose data is omitted. Set `"required_for_actions": true` when this provider's required writes depend on live telemetry. Resolution marks those behaviors and their compositions with `requires_state`. The runtime checks freshness before admission and again while waiting. Studio receives the same restriction through `blocked_actions`, even with `pose=0`. A transient outage leaves independent providers such as laptop audio running. The adapter must still check freshness before sending a command.

## Requirements checked before opening a session

`behaviors check` resolves enabled behaviors and their children against the published descriptions. It can check metadata without exercising hardware. Sessions and handles must still implement the advertised methods when opened or used.

- **Argument forwarding.** For `Interface(arguments=None)`, the controller uses `schemas.parameters(operation)` to build the form and validate calls to the same-named operation. Shared inputs such as `image-point.v1` already define the fields. Omit `parameters` for these inputs. For SDK-defined inputs, publish the operation's argument schema under `parameters` (JSON Schema Draft 2020-12, type `object`). For example, the lamp supplies its brightness and color controls for `set_light`.
- **Music.** [Playback](#music-playback) requires `stream_audio` with `drainable: true`. The adapter may omit `sway`. When advertised, its schema and access must match even if a request disables motion. The stream must advertise an integer `sample_rate` from 1 to 192000 Hz.
- **Voice.** `voice_session` requires `"ordered": true` on the `audio.input` stream and a positive integer `sample_rate` in Hz on both `audio.input` and the `stream_audio` operation. The rates may differ. Implement `read_since` on the microphone session and `append` and `flush` on the speaker handle.
- **Rest.** With `rest` enabled, every provider used by the plan must advertise `"rest_control": true`. Unused providers do not count. Each provider owns the sleep state of its devices.

The controller calls `session.adopt_rest() -> bool` on every active provider before reading streams. If any provider was asleep, the whole deployment enters rest. After pausing workers, the controller calls `session.set_rest(True)` on each provider, even if another fails. Keep posture reads and the sleep and wake poses available. Implement repeated calls safely. All sessions must complete `set_rest(False)` before workers restart. If a wake fails, the controller attempts to suspend all sessions again and reports a fault. If the lamp service stays asleep across a disconnect, the next session can adopt that state. A provider that cannot coordinate these transitions should omit `rest_control`.

## Dashboard discovery

Studio automatically shows a camera panel when an open provider publishes a shared-read `camera.rgb` stream with `bgr8.v1` output. A resource name alone only describes contention. The stream supplies the frames. No detector or extra viewer is required. To render custom overlays, publish a visualization with ID `camera`. Studio uses that view in place of the default feed.

Each provider can include a top-level `visualizations` list in its `describe()` result. An SDK can serve an interactive CAD model, simulator, camera page or map as HTML. For a static diagram, use an image. For example, a provider could include these fields alongside its resources, streams and operations.

```json
{
  "visualizations": [
    {
      "id": "model", "type": "embed", "title": "3D model",
      "placement": "primary", "url": "http://127.0.0.1:9001/"
    },
    {
      "id": "diagram", "type": "image", "title": "Reference",
      "placement": "secondary", "url": "http://127.0.0.1:9001/reference.png"
    }
  ]
}
```

- Give each view a unique ID across providers using letters, digits, dots, hyphens or underscores. All five fields shown above are required. Optional `icon` and `hint` strings customize the panel header.
- The browser loads each URL directly. Serve it over HTTP or HTTPS on `127.0.0.1`, `localhost` or `[::1]` without embedded credentials. Ensure the page or image permits embedding from the dashboard origin. Ordinary pages and images need no integration code.
- The first primary view gets the large panel. The first secondary view appears above the trace, or takes the large panel if there is no primary. Additional views in the same position appear in a selector.
- The controller combines each provider's `visualizations` list in discovery order. Omitting the list has the same effect as publishing `[]`. With no views or RGB stream, Studio shows controls, resources and traces.

### Optional messages for HTML viewers

To keep two views synchronized in one iframe, use the same URL with distinct `viewport` names. The dashboard sends `{type: "viewer-layout", viewports: {stage: {left, top, width, height}}}` on load and resize. Each key is a declared viewport name. Coordinates are CSS pixels relative to the iframe. Handle missing and zero-sized rectangles when a view is hidden or expanded.

Add `"controls": ["reset_view"]` to an embed to show a reset button. The viewer receives `{type: "reset-view", viewport}`. Check the message source and parent origin before handling messages. These messages control the display only. Behavior commands go through the controller API.

### Behavior labels

A controller behavior may declare `presentation`, for example `Presentation(title="Acknowledge", group="Motion", icon="activity")`. Each key is optional and takes a nonempty string. By default the dashboard formats the behavior name, groups it under **Actions** and uses a generic icon. The behavior's argument schema determines whether a click starts the action or opens a form.

## Lamp deployment

The lamp adapter's `adapter/resources.py` lists selectable resources. Each device in `adapter/profiles/lamp_noodle/laptop.yaml` declares a `resources` list. The service exposes only the named resources. For example, a RealSense entry with `resources: [camera.rgb]` starts only color capture. Omit a device to leave it closed.

Both processes take the robot ID from the parent folder and the config from the YAML filename stem. Use the same short name in both terminals, for example `lamp_noodle/laptop`. The controller sends the robot ID and config on every request. The service rejects mismatches. Discovery publishes the simulator and camera views available for the selected streams. The processes share the monotonic clock on one computer. This identity check does not authenticate local clients.

The lamp deployment exposes one `robot` provider with a single inventory for the entire SDK `Robot`. The controller uses one connection for all its streams and operations. Multiple clients may read samples. For snapshots, `session.start("capture_frame", {})` returns a handle to a PNG and its original capture timestamp. The controller accepts a completed capture immediately or polls a pending handle for up to five seconds from run creation. It checks image age upon receipt, including encoding and transfer time. It rejects future timestamps and frames older than 200 ms. Only consumers that need raw pixels, such as the detector, read `camera.rgb` directly.

Starting new audio replaces any previous playback. Disconnecting cancels only outputs still playing from that client. The service releases finished operations and retains up to 128 uncollected final states per connection. Older uncollected handles expire. Once the client has read a final state, the handle caches it locally.

## Robot capabilities

The laptop profile uses top-level `capabilities: all` to publish commands mapped in the lamp adapter's `ROBOT_OPERATIONS` when their resources are available. An explicit list can mix camera, speaker and body commands. The adapter rejects an explicit operation with missing prerequisites. Streams such as `audio.input` and `camera.rgb` share the same manifest.

| Operation | Reads | Writes |
|---|---|---|
| `look_at` | `camera.rgb` | `lamp.motion` |
| `capture_frame` | `camera.rgb` | None |
| `play_audio`, `stream_audio` | None | `audio.output` |
| `greet_image` | `camera.rgb` | `lamp.motion`, `lamp.led` |
| `idle_shift`, `sway` | None | `lamp.motion` |
| All three dances | None | `lamp.motion`, `lamp.led`, `audio.output` |
| `stop` | None | Motion, LEDs and the configured speaker |

Image aiming checks the active frame dimensions and uses stored calibration. Each dance plays the SDK's bundled WAV and the matching body score. Its handle tracks completion and cancellation across all three outputs.

Controller profiles select [registered behaviors](../src/behavior_controllers/behaviors/__init__.py). To expose one operation as a behavior, follow the [neutral declaration](../src/behavior_controllers/behaviors/neutral/behavior.py). The controller checks its dependency against the manifest and acquires the operation's resource claims. The shared handler forwards the behavior's validated arguments and polls the resulting handle.

The laptop profile exposes `neutral` as a standalone behavior. The [dance setup](adding-a-behavior.md#set-up-a-dance-before-playback) calls the same behavior as a child when needed. A precondition checks `body.posture` before playback. Pointing also requires this `posture.v1` stream to verify `is_neutral` after successful cleanup. Behaviors such as `acknowledge` can also invoke operations directly through their handlers.

A service connection can own multiple handles. Cancellation is scoped to one handle. Disconnecting cancels its active commands. Reading `lamp.state` does not block motion or lighting.

### Music playback

The [music handler](../src/behavior_controllers/behaviors/play_music/handler.py) uses `stream_audio` for the selected recording. The controller runs Audius requests and decoding in a [worker process](../src/behavior_controllers/behaviors/play_music/worker.py) so Stop can interrupt a blocked read. The SDK receives mono float32 samples at the advertised rate. The controller keeps credentials and signed URLs out of receipts and strips the API key on redirects.

The [stream player](../src/behavior_controllers/behaviors/play_music/player.py) uses `available_frames` and `queued_frames` to buffer up to half a second of audio. Count only actual samples in `rendered_frames`, excluding silence inserted when the buffer runs dry. For streamed tracks, sway starts after the first samples render and pauses during rebuffering. After 15 seconds without progress, playback fails with `music_stalled`.

At the end of input the controller calls `finish()` and holds the speaker until the device reports `completed`. Keep an unsealed stream open through temporary gaps. Use `flush()` to discard queued samples and `cancel()` to stop immediately. A drainable stream must report all three frame counters after cancellation. The final `rendered_frames` count excludes discarded samples. Music retains unrendered samples and opens a fresh handle with counters starting at zero when the speaker returns.

Each `sway` cycle takes empty arguments and returns a `playback.v1` handle. It starts from the current pose and settles back there within joint and speed limits. On cancellation, stop at the current pose so the next motion owner can take over immediately. The cycle runs independently of the beat.

## Session and operation lifecycle

1. `provider.open()` is a context manager. Enter once per required provider after static validation. The lamp service opens selected devices at startup. SO-101 opens its laptop devices on first use. Its arm session starts the simulation viewer or connects to the configured hardware. Report failures with the local cause and unwind partial initialization. The runtime closes sessions in reverse order after stopping workers.
2. `session.latest(stream)` returns `(observed_at, payload)`. Use monotonic seconds in the controller clock domain. Callers treat samples as read-only. Never silently replace a missing sample with an empty success. Multiple readers use the same session.
3. `session.start(name, arguments)` validates inputs and returns a handle. `handle.poll()` reports a dictionary with `status` and `result`. Status is `running`, `completed` or `cancelled`. Return the result with the first `completed` response. Immediate operations are complete on first poll. Report device errors by raising an exception.
4. The controller arbitrates resource claims among its behaviors. A direct SDK command bypasses the controller and replaces the affected outputs, even across clients. A partially interrupted action remains running while its other outputs play, then reports `cancelled`. Background readers can call `latest` concurrently. No provider is allowed to move the body merely to validate an interface.

### Cancellation

Some finite operations reach a point where stopping immediately is impossible. For a same-name SDK playback, return `"committed": true` in each running poll from that point until release is possible. The controller will keep polling in `FINALIZING` after a stop request, with claims held and other services still ticking. Report completion only once the device has settled. Reserve enough `cleanup_s` in the behavior for the longest committed interval.

Leave the flag off during interruptible preparation. A cancellation here must prevent dispatch. Calling `cancel()` directly during commitment must raise if release cannot be confirmed immediately. Optional effects and loans require synchronous release.

The controller can release claims as soon as cleanup returns, or during a run when it stops an [optional operation](behavior-contract.md#optional-operations). A successful `handle.cancel() -> None` therefore means this operation has relinquished its outputs. Calling it again must be harmless, even after a replacement starts. A subsequent poll reports `cancelled` if cancellation stopped the operation, or `completed` if it already finished.

If `session.start()` raises before returning a handle, the adapter must unwind any partial start. The controller has no handle to cancel. Once a handle exists, an optional poll error triggers a synchronous cancellation attempt before the controller releases ownership.

The adapter can use a synchronous SDK stop or wait briefly for an explicit acknowledgement. If it cannot confirm release within a bounded time, raise an exception so the controller can report a cleanup failure. An SDK that only queues a stop and offers no way to confirm it needs additional support before the adapter can offer that cancellable operation.

## Payload schemas

The [shared package](../behavior_adapter/README.md#shared-payload-schemas) defines the common IDs, JSON schemas and NumPy checks. Use these definitions in both adapter and behavior code. SDKs own hardware-specific extensions such as lamp joint limits and native diagnostic state. Controller-only outputs such as object tracks stay with their producing behaviors.

The protocol version describes the wire format. Each provider's `version` describes the manifest format. A payload suffix such as `.v1` identifies its data contract. The resolver compares payload IDs exactly.

| Schema ID | Meaning |
|---|---|
| `empty.v1` | Empty argument object |
| `image-point.v1` | Normalized x and y from the top left, each 0 to 1, plus positive width-to-height aspect. The adapter maps this target to native motion. The lamp uses its camera calibration and the arm uses its own motion model. |
| `joint-targets.v1` | Joint names and target angles in degrees in a joints object, with optional duration_s |
| `light.v1` | At least one of brightness from 0 to 1 and color as #RRGGBB |
| `playback.v1` | SDK action name, duration_s and optional phase information. Poll for actual completion. |
| `posture.v1` | Object with boolean `is_neutral` indicating the robot's neutral posture. Publish as `body.posture` alongside the detailed state stream. |
| `lamp-state.v1` | Joint angles in degrees, motion, LED color and brightness, light effect, neutral flag and optional aim target |
| `bgr8.v1` | Read-only H × W × 3 uint8 NumPy image in OpenCV BGR order |
| `aligned-rgbd.v1` | `camera.rgbd` returns a BGR image and aligned H × W float32 depth in metres from one synchronized frameset |
| `xyz-metres.v1` | `camera.pointcloud` returns H × W × 3 float32 XYZ in metres in the aligned camera frame |
| `idle-shift.v1` | Optional `duration_s` from 1 to 30 seconds. Omit it for one pattern. |
| `audio-stream.v1` | Appendable speaker handle. `append(samples)` enqueues mono float32 audio at the manifest rate, `flush()` discards pending output and `cancel()` stops the stream. |
| `audio-stream.v1` with `drainable: true` | The handle supports `finish()`. Its `poll()` result includes the [frame counts used for music playback](#music-playback). |
| `mono-f32.v1` | `audio.input` returns the latest mono float32 block. `play_audio` accepts a samples field containing a mono array in [−1, 1] and returns `empty.v1` on completion. Both descriptors include sample_rate in Hz. |
| `timestamped-png.v1` | PNG with `data_base64`, `mime_type`, source `aspect` and the camera's monotonic capture `timestamp` in seconds |

When `audio.input` advertises `ordered: true`, call `session.read_since("audio.input", None)` to establish a cursor. Subsequent calls return the next cursor and blocks in order. The lamp retains 25 blocks and reports a buffer overrun for an expired cursor. Ordinary `latest()` readers remain independent.

The detector's `object-tracks.v1` is a behavior output. Its immutable scene carries timestamp, image aspect and tracks with IDs, normalized boxes and last seen times. It is checked as a producer dependency. SDKs do not need to implement detection.

## Adding another provider

Implement the three protocols, declare only supported operations and expose explicit claims. Pass the provider to `RobotServer` alongside any other providers in the SDK service. Give each provider a unique name. Each stream and operation name must also be unique across the deployment. Test missing calibration, incorrect IDs, simultaneous claims, cancellation on shutdown and wrong schema IDs. See the [deployment tests](../tests/test_deployment.py) for an example that uses no lamp SDK.

Run the [adapter conformance tests](../tests/test_adapter_contract.py) from the controller repository with `uv run --locked python -m unittest discover -s tests -p test_adapter_contract.py -v`. The cart fixture runs independently. The lamp fixture runs when the SDK is installed.

For an adapter with a readable stream and a cancellable operation, subclass `ProviderContract` and `unittest.TestCase` as in `CartContractTests`. Supply `robot_id`, a `make_provider()` factory, the expected `sensor` and `command` dependencies and valid `arguments`. Use a simulator with a command that stays running until stopped. The tests check stable discovery, claims, stream reads, cancellation scope and session reopening. Add device-specific tests for actual output release and any optional features you advertise.
