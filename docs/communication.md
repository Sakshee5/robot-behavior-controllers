# How the controller communicates with robots

**The controller calls a Python interface. Each adapter chooses how to reach its robot.** The lamp adapter uses a local TCP connection. An adapter for a ROS 2 or Zenoh robot can use that robot's existing communication methods directly. It doesn't need to translate messages into the lamp's TCP format.

## Two ways to control the lamp

```text
Interactive mode                       Coordinated mode
uv run noodle                          Dashboard or HTTP client
                                                |
                                                | HTTP + JSON on 127.0.0.1:8765
                                                v
                                       behaviors serve (controller process)
                                         behavior -> runtime -> adapter client
                                                |
                                                | TCP on 127.0.0.1:8764
                                                | JSON + optional binary data
                                                v
Python prompt                          robot serve (SDK process)
  robot.execute("nod")                   adapter server -> RobotAdapter
         |                                      |
         | Python call                          | Python call
         v                                      v
  Robot.start("nod", {})                 Robot.start("nod", {})
         |                                      |
         v                                      v
  Simulated lamp                         Simulated lamp
```

In interactive mode, the [Python prompt](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/sim/console.py) holds a live [Robot](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/src/robot.py) object. Calling `robot.execute("nod")` starts the gesture in the same process and returns a start receipt. Use `handle = robot.start("nod")` when you want to call `handle.poll()` or `handle.cancel()` later.

In coordinated mode, the SDK process owns the devices. The controller process decides which behaviors may use them. The dashboard talks to the [controller's HTTP API](api.md). The adapter client talks to the SDK service on a separate port. Both ports above are defaults. See the [two-terminal setup](getting-started.md#start-noodle-and-the-controller).

A Python program can also [connect to the running lamp service](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/adapter/ADAPTER.md#connect-a-python-client) without the controller. That path uses the same TCP client. Direct commands bypass the controller's resource checks and can interrupt its outputs.

## Trace one command from the dashboard to the SDK

Clicking **Acknowledge** starts one behavior run that performs three nods by default. Set `cycles` to change the number of nods in that run.

1. The dashboard sends `POST /api/v1/actions/run_behavior` with `{"name":"acknowledge","arguments":{}}`. The [controller](../src/behavior_controllers/runtime/controller.py) checks access to `lamp.motion` and tracks the behavior by `run_id`.
2. [Acknowledge](../src/behavior_controllers/behaviors/acknowledge/behavior.py) calls `self.ctx.start("nod", {})`. The runtime routes the call to the session that provides `nod`.
3. The [adapter client](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/adapter/transport/client.py) sends a request over the session's TCP connection. The [server](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/adapter/transport/server.py) checks the robot and profile, then dispatches the request to the [SDK adapter](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/adapter/providers/__init__.py), which calls `robot.start("nod", {})`.
4. The service replies with an operation handle and its current state. The controller polls the handle until the nod finishes, then starts the next nod. Each nod gets its own handle. The dashboard tracks the same behavior `run_id` throughout.

Here is the first `start` request for the laptop profile, formatted for readability.

```json
{
  "robot_id": "lamp_noodle",
  "config": "laptop",
  "action": "start",
  "name": "nod",
  "arguments": {},
  "array_keys": [],
  "buffers": []
}
```

This is a small remote procedure call (RPC) protocol. The [wire format](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/adapter/transport/wire.py) uses one newline-terminated JSON header followed by the raw bytes of any NumPy arrays. The `buffers` field describes each array's data type and shape. The nod request has no binary data.

Each connection owns its handles. If the client disconnects, the lamp server cancels that client's active operations. Other clients keep their sessions.

## How camera data gets back

The lamp client requests each sample. The SDK doesn't continuously push video over the socket.

1. The [detector](../src/behavior_controllers/behaviors/detect_objects/handler.py) calls `self.ctx.latest("camera.rgb")`. The adapter sends a `latest` request and reconstructs a BGR image from the binary reply.
2. The detector uses the capture timestamp to skip duplicate frames. It runs detection inside the controller process and shares object tracks with other behaviors.
3. [Object following](../src/behavior_controllers/behaviors/follow_object/handler.py) reads those tracks, selects a target and calls `look_at` with normalized image coordinates and the image aspect ratio. Only the target parameters travel back to the lamp.

Raw frames and audio use binary buffers. [Capture frame](../src/behavior_controllers/behaviors/capture_frame/handler.py) takes a different path because it needs a portable snapshot. It starts `capture_frame` and receives a timestamped, base64-encoded PNG in JSON.

## Voice sessions and permissions

The [laptop profile](behavior-studio.md#automatic-behaviors-and-voice) starts one [voice session](../src/behavior_controllers/behaviors/voice_session/handler.py). The controller requires `OPENAI_API_KEY` when the session starts. Its [WebSocket worker](../src/behavior_controllers/behaviors/voice_session/live.py) sends continuous microphone audio to OpenAI after the handshake. The [audio bridge](../src/behavior_controllers/behaviors/voice_session/audio.py) converts between the adapter's device rates and 24 kHz, 16-bit PCM. The session also sends reminder messages, tool definitions, action results including voice search matches, face encounter notices and the label and run ID of an automatic book follow. Camera frames stay local.

The standard install includes the WebSocket client. `voice_session` needs access to its configured models and an ordered microphone stream. Sleep closes the connection and waking starts a new conversation. You can also [run without voice](getting-started.md#run-without-voice).

### Voice personality

Choose a voice style independently of the robot's identity in the controller profile. This is an example for a deployment that enables `voice_session`.

```yaml
settings:
  voice_session:
    identity: Atlas, a desktop robot arm
    personality: playful
```

Both laptop profiles use `playful`, the only bundled personality and the default. To add another style, create a folder under [personalities](../src/behavior_controllers/behaviors/voice_session/prompts/personalities) with an `interaction.md` for conversational style and an optional `delegation.md` for gesture preferences. The folder name becomes a supported setting. Unknown styles fail profile resolution. Both prompts keep the shared instructions, and the resolved plan controls which tools and actions are available.

### How a spoken request reaches the lamp

1. The controller offers only behaviors that appear in the voice allowlist, are enabled in the profile and accept explicit starts.
2. [Voice tools](../src/behavior_controllers/behaviors/voice_session/tools.py) buffer calls until the delegation completes successfully. Failed, incomplete and cancelled delegations are discarded. Duplicate call IDs are ignored.
3. The controller thread evaluates each request under the [profile's resource rules](lifecycle.md#which-behavior-gets-control). The model sets `user_requested` to indicate a direct request. It defaults to `false`, so a volunteered gesture cannot borrow motion from Follow. This flag describes intent and provides no authentication.
4. The controller starts the action as an independent root or reuses an eligible run. An independent action reserves only its own resources for its own lifetime. Its [request ticket](../src/behavior_controllers/runtime/requests.py) retains the receipt even after the controller evicts it from recent history. The receipt for a new run records the source run ID and tool call ID.

**Stopping a follow.** Voice can stop an active follow it started in the current conversation. On a direct request it can also stop an automatic book follow by passing the alert's run ID and `user_requested: true` to `cancel_run`. If Studio started tracking a bottle and voice reuses that run, Studio retains control. Reuse gives voice no cancellation rights.

**Finding a song.** The delegation model sees the [same music behaviors and arguments](api.md#music-requests) as the dashboard. It calls `search_music` through `run_behavior`. The tool returns the track list when the search finishes, so the model can clarify an ambiguous match or call `play_music` with the search run ID and selected track ID. Music calls require `user_requested: true`. Voice can use `cancel_run` with the run ID to stop a search or song it started in this conversation.

**During a dance or music playback.** Lending the speaker cancels current speech and discards buffered output. The `play_music` loan is separate from the dance loans. Searching for a song leaves the speaker with voice. Microphone input, tool processing and [face notifications](lifecycle.md#when-the-lamp-sees-a-face) continue. When the speaker returns, speech starts fresh.

**After a disconnect.** Once the controller is ready, voice can attempt to reconnect twice. An unrecoverable launch service failure [faults the controller](behavior-contract.md#failure-and-health). The [integration tests](../tests/test_noodle.py) cover tool requests, cancellation rights and speaker loans.

## What stays the same across SDKs

The [deployment builder](../src/behavior_controllers/deployment.py) loads one installed Python plugin from the `behavior_controllers.adapters` entry point group. The lamp registers `lamp = "robot_lamp_sdk.adapter:connect"`. Loading a plugin selects Python code. That code decides whether to open a socket, subscribe to messages or call an SDK in memory.

The launcher calls `connect(robot_id, port, config=profile_name)` and receives a list of providers. An adapter that has no use for the port can ignore it. The [Python protocols](../src/behavior_controllers/adapters/protocols.py) define what each provider must offer.

| Controller call | What the adapter provides |
| --- | --- |
| `provider.describe()` | A manifest listing streams, operations, schemas and resource claims. The lamp client fetches it with `describe` during discovery and caches it. |
| `provider.open()` | A context manager that opens a session and cleans up on exit. The lamp rechecks the manifest on its working connection. |
| `session.latest(stream)` | A timestamp and the latest sample. A subscriber can return a cached sample. |
| `session.start(name, arguments)` | A handle for one operation, including operations that finish immediately. |
| `handle.poll()` | The operation's status and result. The lamp client only sends `poll` while the operation is running. |
| `handle.cancel()` | An idempotent request to stop that operation. |

### How another adapter could work

The lamp implementation exists today. The other rows are proposed designs for robots that offer the corresponding capabilities.

| Adapter | Reading `camera.rgb` | Starting and tracking motion |
| --- | --- | --- |
| Lamp | Request the latest frame over loopback TCP. | Send `start`, then use the returned handle for `poll` and `cancel`. |
| [ROS 2](https://design.ros2.org/articles/actions.html) | Subscribe to an image topic, convert the image to BGR and cache the latest sample. | Send an action goal. Map its result and cancellation to the operation handle. |
| [Zenoh](https://zenoh.io/docs/getting-started/first-app/) | Subscribe to a camera key and cache the decoded sample. | Publish a command with an ID. Use the robot's agreed status and cancellation messages for that ID. |
| In-process SDK | Read from a Python camera object. | Wrap the SDK's native command handle. |

For a subscription, a background callback can update a thread-safe cache while `latest()` reads it. Preserve the observation time in the controller's monotonic clock domain. Stamping an old frame when the controller reads it would make stale data look fresh.

For commands, publishing a message alone doesn't establish that motion finished. The adapter needs a way to determine the outcome and cancel the right operation. If the robot lacks that capability, leave the operation out of its manifest. A separate gateway can be useful when the SDK needs its own process or language runtime. That gateway is a deployment choice.

## What scales today and where the limits are

| Goal | What to do |
| --- | --- |
| Reuse a behavior on a new robot | [Register an adapter](adapter-v1.md#registering-an-adapter) and enable compatible behaviors in the robot's profile. The [resolver](../src/behavior_controllers/runtime/dependency_resolver.py) checks names, schema IDs and access before opening sessions. The adapter must also preserve units and meaning. |
| Add sensors or separate SDKs to one robot | One connector can return several providers. Give each a unique provider ID and keep stream and operation names unambiguous. Use the same resource name when two operations contend for the same hardware. |
| Run more behaviors together | Share read access and reuse producer outputs such as object tracks. The [resource manager](../src/behavior_controllers/runtime/resource_manager.py) coordinates writes within one runtime. For example, `acknowledge` can borrow motion while detection continues. |
| Run multiple independent robots | Use a separate controller runtime and robot ID per robot. For local lamp deployments, assign distinct service and dashboard ports and separate devices. Fleet-wide scheduling and shared resource ownership would need another coordination layer. |
| Increase sensor throughput | The lamp client serializes requests on one connection. A large frame can delay a motion command. Measure frame age and command latency before splitting data and control traffic or moving detection closer to the camera. |
| Connect across machines | The lamp service binds to loopback and assumes a shared monotonic clock. Robot and profile checks provide no authentication. A distributed adapter needs a plan for access control, clock conversion, timeouts and commands left running after a disconnect. |

For a concrete portability check, a robot that exposes `camera.rgb` as `bgr8.v1` can supply images to the existing detector with its model installed. Running `follow_object` also requires `look_at` with `image-point.v1` input and `playback.v1` output. A camera alone can't provide steering. See the [adapter contract](adapter-v1.md) for the exact schemas and lifecycle rules.
