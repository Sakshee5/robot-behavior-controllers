# Noodle behavior routes

The [laptop deployment](../profiles/lamp_noodle/laptop.yaml) now includes 25 behaviors. Add `--enable voice` to include the 26th. See the [launch instructions](../README.md#automatic-behaviors-and-voice). This guide records how the original Noodle behaviors map to the controller's [run contract](behavior-contract.md).

## What starts what

```mermaid
flowchart LR
    camera[camera.rgb] --> objects[detect_objects]
    objects -->|live tracks| follow[follow_object]
    camera --> face[detect_face]
    face -->|latest sample| locate[locate_face]
    face -->|latest sample| greet
    face -->|face_alert starts| greet[greet_person]
    face -->|same alert reaches| voice[Active voice_session]
    mic[audio.input] --> voice
    voice -->|completed tool call| controller[Controller admission]
    controller -->|independent root| dance[Dance]
    controller -->|receipt and outcome| voice
    follow -.->|lends motion| dance
    voice -.->|lends speaker| dance
    scheduler -->|idle_motion_due| idle[Idle movement]
```

| Behavior family | Implementation |
|---|---|
| Gestures and poses | `nod`, `curious`, `excited`, `shy`, `spin`, `stand` and `droop` each declare their own behavior and use the [shared playback helpers](../src/behavior_controllers/behaviors/playback.py). `neutral` can also run as a dance setup child. |
| Parameterized playbacks | `move_joints`, `aim_light_at` and `set_light` use the adapter's published parameter schemas. Aiming takes normalized image coordinates and aspect. |
| Repeated playbacks | `acknowledge` runs three nods. `blink` and `pulse` accept 1–1,000 cycles and default to three. Both support timers. |
| Dance | `dance_gangnam`, `dance_stayin_alive` and `dance_uptown_funk` check neutral before starting the SDK soundtrack and choreography. |
| Perception | `capture_frame` returns a PNG. `detect_objects` produces tracks for `follow_object`. The original `detect_person` is now `detect_face`. Its live scene supports `locate_face` and `greet_person`. |
| Autonomy | `scheduler` waits without holding motion, then requests `idle_motion` through an event. |
| Conversation | `voice_session` launches once when enabled. It handles audio, face notifications and directed requests while running or suspended. |

The dashboard already provides a camera view. There are no separate preview, recording, text-to-speech or object lookup behaviors. Follow keeps the controller's single visible target rule. Stop an existing follow before switching targets.

## One face encounter, two independent reactions

[Face detection](../src/behavior_controllers/behaviors/detect_face/model.py) samples at about 5 Hz. A frontal face for 0.5 s produces one alert. A profile view can keep the encounter active. Three seconds of observed absence rearm it. A gap over one second breaks the dwell and absence timers. Duplicate frames do nothing.

- `locate_face` needs exactly one frontal target in the latest 350 ms. It returns normalized x, y and aspect.
- `greet_person` checks for one target within one second before acquiring resources and again before moving. The SDK projects that point into the lamp base frame. The greeting turns, blinks and returns to neutral.
- A face alert reaches the current conversation even if the greeting cannot run. Voice drops alerts older than two seconds and reports speaker availability. When the speaker is lent, the microphone and tool processing remain active.

## Which work may take over

| Incoming request | Existing owner | Effect |
|---|---|---|
| Direct or user-requested gesture or greeting | Follow | Borrow motion if every other required output is available. |
| Automatic greeting or volunteered gesture | Follow | Leave tracking alone. The new run reports `resource_busy`. |
| Requested dance | Voice and follow | Borrow the speaker and motion together. A lost target can end follow during the dance. Only surviving lenders resume. |
| Greeting | Idle movement | Cancel idle, wait for release, then greet. A missing face fails before the interruption. |
| Direct pose or aim | Follow, dance or gesture | Cancel the conflicting owner and wait for release. |
| Set light | Blink or pulse | End the light effect. |

The original `runtime/behaviors/catalog.py` stored borrow and replacement permissions on each behavior. This controller declares each direction once in YAML. A loan temporarily transfers shared writes. An interruption ends the conflicting root. Studio and Explorer show the derived relationships. Matching a follow reuses the existing run. There is no automatic transfer between consecutive songs. Finish or stop the current dance before switching.

The idle rule watches motion ownership. After 60 uninterrupted free seconds it emits one event for a 5–10 second movement. After an idle movement the next delay is 30–60 seconds. A generation check rejects stale events even if a brief intervening action has already finished. [HTTP timers](adding-a-behavior.md#schedule-via-http) remain available separately.

## Voice session boundaries

[Voice tools](../src/behavior_controllers/behaviors/voice_session/tools.py) buffer calls until a successful delegation completes. Failed, partial and duplicate calls do not actuate the lamp. The tool definitions come from the intersection of the voice allowlist and enabled explicit behaviors. Only the controller thread admits requests. The model's `user_requested` flag distinguishes requested actions from volunteered ones and defaults to false. It is intent metadata, not authentication.

A [request ticket](../src/behavior_controllers/runtime/requests.py) retains its receipt through history eviction. The run is independent and identifies its source and call ID. Making tools composition children would reserve every possible output for the entire conversation. Voice may stop only an active follow it started in this conversation. Reuse grants no cancellation rights over another caller's follow.

The [live worker](../src/behavior_controllers/behaviors/voice_session/live.py) preserves the original repository's WebSocket protocol and model choices. It sends continuous PCM after the handshake. Audio is resampled between the advertised device rates and 24 kHz PCM16. Lending cancels speech and discards buffered output. Returning the speaker starts fresh playback. The conversation may reconnect twice after startup. As with all required launch services, an unrecoverable failure faults the controller.

The behavior schema no longer includes an informational version. Adapter versions, schema IDs and the controller catalog ID still apply. The lifecycle phases are unchanged.

See [integration tests](../tests/test_noodle.py) for the encounter, idle, delegation and loan cases.
