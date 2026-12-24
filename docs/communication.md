# How the controller communicates with robots

**The controller connects to an SDK service over loopback.** Both processes use [behavior_adapter](../behavior_adapter/), a standalone Python package. The SDK process owns device drivers and any ROS or LeRobot integration. The controller needs only the shared client to communicate with it.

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
3. The [adapter client](../behavior_adapter/src/behavior_adapter/client.py) sends a request over the session's TCP connection. The [server](../behavior_adapter/src/behavior_adapter/server.py) checks the robot and profile, then dispatches the request to the [SDK adapter](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/adapter/providers/__init__.py), which calls `robot.start("nod", {})`.
4. The service replies with an operation handle and its current state. The controller polls the handle until the nod finishes, then starts the next nod. Each nod gets its own handle. The dashboard tracks the same behavior `run_id` throughout.

Here is the first `start` request for the laptop profile, formatted for readability.

```json
{
  "protocol": 1,
  "robot_id": "lamp_noodle",
  "config": "laptop",
  "action": "start",
  "name": "nod",
  "arguments": {},
  "array_keys": [],
  "buffers": []
}
```

This is a small remote procedure call (RPC) protocol. The [wire format](../behavior_adapter/src/behavior_adapter/wire.py) uses one newline-terminated JSON header followed by the raw bytes of any NumPy arrays. The `buffers` field describes each array's data type and shape. The nod request has no binary data.

Each connection owns its handles. If the client disconnects, the service cancels that client's active operations. Other clients keep their sessions.

## How camera data gets back

The shared client requests each sample. The SDK doesn't continuously push video over the socket.

1. The [detector](../src/behavior_controllers/behaviors/detect_objects/handler.py) calls `self.ctx.latest("camera.rgb")`. The adapter sends a `latest` request and reconstructs a BGR image from the binary reply.
2. The detector uses the capture timestamp to skip duplicate frames. It runs detection inside the controller process and shares object tracks with other behaviors.
3. [Object following](../src/behavior_controllers/behaviors/follow_object/handler.py) reads those tracks, selects a target and calls `look_at` with normalized image coordinates and the image aspect ratio. Only the target parameters travel back to the lamp.

Raw frames and audio use binary buffers. [Capture frame](../src/behavior_controllers/behaviors/capture_frame/handler.py) takes a different path because it needs a portable snapshot. It starts `capture_frame` and receives a timestamped, base64-encoded PNG in JSON.

## Voice sessions and permissions

The [laptop profile](behavior-studio.md#automatic-behaviors-and-voice) starts one [voice session](../src/behavior_controllers/behaviors/voice_session_live/handler.py). The controller requires `OPENAI_API_KEY` when the session starts. Its [WebSocket worker](../src/behavior_controllers/behaviors/voice_session_live/live.py) sends continuous microphone audio to OpenAI after the handshake. The [audio bridge](../src/behavior_controllers/behaviors/helpers/voice/audio.py) converts between the adapter's device rates and 24 kHz, 16-bit PCM. The session also sends reminder messages, tool definitions, action results including voice search matches, face encounter notices and the label and run ID of an automatic book follow. Camera frames stay local.

Live and Realtime each declare their own behavior in `behavior.py` using the shared [`voice_service()` factory](../src/behavior_controllers/behaviors/helpers/voice/service_factory.py). Each `handler.py` extends the [`VoiceSession` base class](../src/behavior_controllers/behaviors/helpers/voice/base_session.py), which manages microphone input, speaker loans and reconnections.

The standard install includes the WebSocket client. Both services require an ordered microphone stream and access to the selected models. Sleep closes the connection and waking starts a new conversation. You can also [run without voice](getting-started.md#run-without-voice).

### Choose a voice service

All shipped profiles with voice use `voice_session_live`.

To use [Realtime](../src/behavior_controllers/behaviors/voice_session_realtime/realtime.py), replace `voice_session_live` with `voice_session_realtime` in the controller YAML under `behaviors`, `settings`, each delegation `source` and each loan `lender`. Leave the targets, borrowers and adapter configuration unchanged. Restart the controller. Enable only one voice service because both need the speaker.

Realtime defaults to `gpt-realtime`. To select a compatible model, set `settings.voice_session_realtime.model`. The controller requests a reply after the server commits speech, returns tool results to the conversation and discards queued speech on interruption. A reconnect starts a fresh conversation.

### Voice prompt catalog

Set `prompt_set` to the name of a folder in the [shared prompt catalog](../src/behavior_controllers/behaviors/helpers/voice/prompts). Any robot can use any set. For example, an arm can use the same style as Microduck while keeping its own identity and actions.

```yaml
settings:
  voice_session_live:
    identity: Atlas, a desktop robot arm
    prompt_set: expressive
```

All shipped robots use [expressive](../src/behavior_controllers/behaviors/helpers/voice/prompts/expressive), the default for both Live and Realtime.

To add a style, copy the `expressive` folder to a new name such as `calm-guide`. Edit both plain Markdown files, select `prompt_set: calm-guide` in the active voice service's settings and restart the controller. A missing folder or missing file fails profile resolution.

| File | What to write | Live | Realtime |
| --- | --- | --- | --- |
| `interaction.md` | Personality, purpose, tone and conversational pacing | Conversation model | Combined instructions |
| `delegation.md` | When to act, when to stay still and how to choose among suitable actions | Planner | Combined instructions |

Keep the robot's name and physical description in `identity`. The profile's `delegations` determine which actions are available. Each behavior supplies its own description and argument schema to the model that calls tools.

The [session templates](../src/behavior_controllers/behaviors/helpers/voice/session_templates) supply the rules for calling tools, handling notices and reporting results. Live gives the conversation model the available action names and sends tool schemas to a separate planner. Realtime uses one model and wraps the action arguments in a `behavior` object. These rules apply to every style.

### How decisions reach the controller

```mermaid
flowchart LR
  Sensor[Detector event] -->|direct| Request[Behavior request]
  Sensor -->|gated| Brain[Autonomy]
  Drives[Drives and idle timer] --> Brain
  Brain -->|background| Request
  Studio -->|explicit| Request
  Voice -->|explicit| Request
  Scheduler -->|automatic| Request
  Scheduler -->|due message| Voice
  Request --> Runtime[Lifecycle and resource rules]
  Runtime --> Run[Behavior and children]
  Run -->|activity facts| Brain
  Run -->|optional context| Voice
```

Profiles can use each service independently. `reactions` selects a route for a detector event. A `direct` rule triggers the target with the event payload. An `autonomy` rule delivers the event to the brain, which can request an eligible delegated action with default arguments. Existing event subscriptions stay direct. Avoid registering the same reaction twice.

Use the behavior description to say when to choose an action and what its result establishes. Use `Communication(activity_notice=..., speech="optional")` to tell a connected voice session what a confirmed start means. Speech defaults to `silent`. A background action without a notice uses its description. Activity facts carry no tool arguments and grant no permission to invoke the behavior. A proposed choice can still fail before starting.

The scheduler can run finite actions listed in the profile. The following example applies to a profile with `scheduler` and `walk` enabled. Companion leaves scheduling off by default.

```yaml
delegations:
  - source: scheduler
    targets: [walk]
settings:
  scheduler:
    routines:
      - behavior: walk
        arguments: {direction: forward, duration_s: 3}
        schedule: {type: daily, time: "09:00"}
```

Daily schedules use local time. A one-time delay (`once` with `after_s`) or interval (`interval` with `every_s`) starts at profile launch. Missed movements during sleep are skipped. A conflict can reject a due action. Routines use profile permissions and stay separate from persisted reminder messages.

### How a spoken request reaches the lamp

1. Each controller profile lists the commands for the selected voice service under `delegations`. The resolver validates these targets and generates the tool schema from their descriptions, arguments and allowed triggers.
2. [Live](../src/behavior_controllers/behaviors/voice_session_live/tools.py) waits for a completed delegation. [Realtime](../src/behavior_controllers/behaviors/voice_session_realtime/tools.py) accepts completed function calls from a successful response. Both use the [same controller code](../src/behavior_controllers/behaviors/helpers/voice/behavior_execution.py) to ignore duplicate call IDs, validate arguments and request actions.
3. The controller thread evaluates each request under the [profile's resource rules](lifecycle.md#which-behavior-gets-control). Voice requests on behalf of the user have the same privileges as Studio. Automatic calls take precedence over background work. Interrupting other owners requires an automatic rule. A delegated receipt records `origin`, `authority`, `source_run_id` and `call_id`.
4. The controller starts the action as an independent root or reuses an eligible run. An independent action reserves only its own resources for its own lifetime. Its [request ticket](../src/behavior_controllers/runtime/requests.py) retains the receipt even after the controller evicts it from recent history. The receipt for a new run records the source run ID and tool call ID.

**Sequencing actions.** Set `wait_for_completion: true` on `run_behavior` when the next step needs the result. For example, wait for a trip to succeed before saving the current location. Otherwise the tool returns once the action starts. Use `get_run` to check progress. The planner chooses the sequence.

**Stopping tasks.** `list_active_runs` includes suspended roots. Use `cancel_run` with the selected run ID or an exact delegated behavior name that identifies one active root. If no single task matches the name, inspect the active runs before choosing an ID. Voice can stop independent runs, including tasks started by Studio, an event or a previous conversation. Launch services and child runs stay outside these tools. Voice sees status only for tasks outside its delegation list.

**Finding a song.** Voice uses the [same music actions as Studio](api.md#music-requests). For a named selection it waits for `search_music` to finish and passes the search run ID and selected item ID to `play_music`. Personal collections can play directly. Use `control_music` for changes to the current session and `cancel_run` to stop playback.

**During a dance or music playback.** Lending the speaker cancels current speech and discards buffered output. On Noodle a requested dance can borrow the speaker from music. Music resumes first, then returns the speaker to voice when it ends. TurtleBot trips leave the speaker with its current owner, so music can mute a spoken reply after arrival. Searching for a song leaves the speaker with voice. Microphone input, tool processing and [face notifications](lifecycle.md#when-the-lamp-sees-a-face) continue. When the speaker returns, speech starts fresh.

**After a disconnect.** Once the controller is ready, voice can attempt to reconnect twice. An unrecoverable launch service failure [faults the controller](behavior-contract.md#failure-and-health). The [integration tests](../tests/test_noodle.py) cover tool requests, cancellation rights and speaker loans.

## What stays the same across SDKs

The [deployment builder](../src/behavior_controllers/deployment.py) calls `behavior_adapter.connect(robot_id, port, config=profile_name)`. The client checks the protocol version, robot ID and configuration before opening a session for each required provider. The [provider interfaces](../behavior_adapter/src/behavior_adapter/protocols.py) cover one or more providers, including SO-101's separate arm and laptop.

| Controller call | What the adapter provides |
| --- | --- |
| `provider.describe()` | A manifest listing streams, operations, schemas and resource claims. The shared client fetches it with `describe` during discovery and caches it. |
| `provider.open()` | A context manager that opens a session and cleans up on exit. The client rechecks the manifest on its working connection. |
| `session.latest(stream)` | A timestamp and the latest sample. A subscriber can return a cached sample. |
| `session.start(name, arguments)` | A handle for one operation, including operations that finish immediately. |
| `handle.poll()` | The operation's status and result. The shared client only sends `poll` while the operation is running. |
| `handle.cancel()` | An idempotent request to stop that operation. |

### How another adapter could work

Both robots implement the shared service. ROS 2 and Zenoh are examples of how other SDKs could source data behind that same interface.

| Adapter | Reading `camera.rgb` | Starting and tracking motion |
| --- | --- | --- |
| Lamp and SO-101 | Read the webcam in the SDK. | Translate shared operation names to native motion handles. |
| [ROS 2](https://design.ros2.org/articles/actions.html) | Subscribe to an image topic, convert the image to BGR and cache the latest sample. | Send an action goal. Map its result and cancellation to the operation handle. |
| [Zenoh](https://zenoh.io/docs/getting-started/first-app/) | Subscribe to a camera key and cache the decoded sample. | Publish a command with an ID. Use the robot's agreed status and cancellation messages for that ID. |

For a subscription, a background callback can update a thread-safe cache while `latest()` reads it. Preserve the observation time in the controller's monotonic clock domain. Stamping an old frame when the controller reads it would make stale data look fresh.

For commands, publishing a message alone doesn't establish that motion finished. The adapter needs a way to determine the outcome and cancel the right operation. If the robot lacks that capability, leave the operation out of its manifest.

## What scales today and where the limits are

| Goal | What to do |
| --- | --- |
| Reuse a behavior on a new robot | [Serve an adapter](adapter-v1.md#serving-an-adapter) and enable compatible behaviors in the robot's profile. The [resolver](../src/behavior_controllers/runtime/dependency_resolver.py) checks names, schema IDs and access before opening sessions. The adapter must also preserve units and meaning. |
| Add sensors or separate SDKs to one robot | One service can expose several providers. Give each a unique provider ID and keep stream and operation names unambiguous. Use the same resource name when two operations contend for the same hardware. |
| Run more behaviors together | Share read access and reuse producer outputs such as object tracks. The [resource manager](../src/behavior_controllers/runtime/resource_manager.py) coordinates writes within one runtime. For example, `acknowledge` can borrow motion while detection continues. |
| Run multiple independent robots | Use a separate controller runtime and robot ID per robot. For local lamp deployments, assign distinct service and dashboard ports and separate devices. Fleet-wide scheduling and shared resource ownership would need another coordination layer. |
| Increase sensor throughput | The shared client serializes requests on each provider connection. A large frame can delay a motion command. Measure frame age and command latency before splitting data and control traffic or moving detection closer to the camera. |
| Connect across machines | The shared server binds to loopback and assumes a shared monotonic clock. Robot and profile checks provide no authentication. A distributed adapter needs a plan for access control, clock conversion, timeouts and commands left running after a disconnect. |

For a concrete portability check, a robot that exposes `camera.rgb` as `bgr8.v1` can supply images to the existing detector with its model installed. Running `follow_object` also requires `look_at` with `image-point.v1` input and `playback.v1` output. A camera alone can't provide steering. See the [adapter contract](adapter-v1.md) for the exact schemas and lifecycle rules.
