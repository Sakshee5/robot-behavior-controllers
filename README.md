# Behavior controllers

Run `uv run noodle` in [robot_lamp_sdk](https://github.com/Sakshee5/robot-lamp-sdk) for the 3D lamp, live webcam preview and interactive Python prompt. The controller is optional.

See [How the controller communicates with robots](docs/communication.md) for the path from Python to the lamp, how ROS 2 or Zenoh adapters could fit, and what changes as you add robots.

Start with [The lifecycle of a behavior](docs/lifecycle.md) to follow a lamp dance from pressing Play to pressing Stop. It explains start permissions, execution types and the counts in Explorer.

See [the behavior contract](docs/behavior-contract.md) for the run state diagram, outcomes, resource ownership and recovery. [Adding a new behavior](docs/adding-a-behavior.md) covers writing handlers, composing children, triggering runs and extending the schema.

## Run coordinated behaviors

The controller installs independently of any robot SDK. For the lamp deployment, keep the two checkouts beside each other. Install the viewer once with `npm.cmd --prefix sim ci --ignore-scripts` in the SDK. In the controller checkout, install the lamp adapter into the project environment.

```powershell
uv sync --inexact
uv pip install -e ../robot_lamp_sdk
```

The laptop controller defaults to [YOLO26s from ONNX Community](https://huggingface.co/onnx-community/yolo26s-ONNX/blob/main/onnx/model.onnx). On a fresh checkout, download the weights once in the controller directory. Git ignores local model files.

```powershell
New-Item -ItemType Directory -Force assets/models | Out-Null
$model = "assets/models/yolo26s.onnx"
Invoke-WebRequest "https://huggingface.co/onnx-community/yolo26s-ONNX/resolve/main/onnx/model.onnx" -OutFile $model
if ((Get-FileHash $model).Hash -ne "c72bc5ad4e7f7c87666a051d0f01fc02d084688c1ca78e825031827a0590efb1") {
    throw "Unexpected YOLO26s checksum. Verify the download before starting the controller."
}
```

The launcher automatically loads the sole installed adapter. If several are installed, add `--adapter lamp` to the controller command. After an exact `uv sync`, reinstall the adapter or use `uv run --with-editable ../robot_lamp_sdk behaviors serve lamp_noodle/laptop` for a single run. Exit any interactive Noodle prompt before serving the same devices.

**Before running the laptop controller**, create `.env` in the controller checkout and replace the placeholder with your key.

```dotenv
OPENAI_API_KEY=your_openai_api_key
```

The `behaviors` command automatically reads `.env` from the directory where you run it. Existing shell variables take precedence. The file is gitignored and you can omit it if you already set the keys in your shell. Restart the controller after editing it.

Both `ready` and `serve` start a live voice session when the lamp is awake. This sends continuous microphone audio to OpenAI, including during music and dances. Use `check` to validate the profile without starting a conversation.

| Terminal | Command |
|---|---|
| robot_lamp_sdk | `uv run robot serve lamp_noodle/laptop` |
| behavior_controllers | `uv run behaviors serve lamp_noodle/laptop` |

The SDK owns the devices and serves the read-only simulator without opening a browser. The controller dashboard embeds the simulator alongside the controls. The [laptop controller](profiles/lamp_noodle/laptop.yaml) declares 29 [behaviors](src/behavior_controllers/behaviors/__init__.py). **Neutral** can interrupt a gesture, dance or follow to return to rest. Only the controller needs the model file. To use the faster nano model, append `--model assets/models/yolo26n.onnx` to the controller command if you have those weights.

Open [Behavior studio](http://127.0.0.1:8765/). Use the sidebar button to show or hide behaviors. Press **/** to search. Actions with a play icon run immediately. A name ending in **…** opens a form with suggested arguments. A separate **…** button changes optional arguments for a single run.

**Acknowledge** nods three times by default. Open **…** to change **Cycles**. Use one or two nods for a subtle response or four or five for emphasis. API clients can request a single nod with `{"name":"acknowledge","arguments":{"cycles":1}}`. Direct joint movement remains available through the SDK for development.

Drag the simulator to orbit, scroll to zoom and double-click to reset the view. Expand the simulator or camera for a closer look. Open a **Behavior trace** entry to inspect its trigger, resource claims and elapsed time at each event. Captured frames can be reopened from recent runs. Each dance moves the lamp to neutral if needed, then starts the choreography, lights and music together. Use **Stop** on the active run to cancel all three. Stop each process with Ctrl+C in its own terminal.

## Music

You can ask Noodle to play a song or use **Play music** in the [local web dashboard](http://127.0.0.1:8765/). Both use the same [search and playback behaviors](#music-requests).

- **Play offline demo** generates a 16-second tune locally. Try **Acknowledge** during playback. The lamp nods, then resumes swaying while the tune continues. Uncheck **Sway when free** before starting for audio alone.
- **Search Audius** sends the song title and optional artist to [Audius](https://docs.audius.co/api/). Choose a recording by title and artist to start playback. Search leaves the speaker free, even if there is only one match. **Stop search** or closing the dialog cancels a pending search.

### Music by voice

Try “Play Jenny by Steve Aoki and 3LAU” or “Play the offline demo without swaying.” For a song request, Noodle searches Audius, plays a clear match and asks which recording you mean if several fit. “Search for Jenny” asks for results only. You can then choose a track in conversation.

For music you requested in this conversation, say “Stop the music” to end playback or “Cancel the search” while waiting. You can always use **Stop** on the active run in Studio. The laptop microphone keeps sending audio to OpenAI and may pick up the song. Noodle can hear requests while playing, but its spoken replies are muted until playback ends.

The standard install includes PyAV. Use a lamp SDK that supports [streaming and sway](docs/adapter-v1.md#music-playback). Public tracks need no Audius key. You can add `AUDIUS_API_KEY` to `.env` for higher rate limits. Only searches and track selections contact Audius. Playback uses the lamp speaker and supports one track at a time. Spotify libraries, playlists and queues are unsupported.

## Automatic behaviors and voice

The laptop profile starts four services when awake. They handle object detection, face detection, scheduling and voice. A sustained frontal face can trigger one greeting. A single book in view for 0.75 seconds can start automatic following with the current brightness. To trigger it again, remove all books for at least three seconds and bring one back. After a minute of free motion, the lamp can move briefly on its own. See [automatic behaviors](docs/lifecycle.md#automatic-behaviors-in-the-laptop-profile) for timing and [resource conflicts](docs/lifecycle.md#which-behavior-gets-control) for what happens when the lamp is already busy.

The standard install includes the WebSocket client. `voice_session` needs access to its configured models and an ordered microphone stream. It lends the speaker to dances and `play_music` while keeping the microphone. OpenAI also receives encounter notices, reminder text, tool definitions and action results. Camera frames stay local. Sleep closes the connection and waking starts a new conversation. See [voice sessions and permissions](docs/communication.md#voice-sessions-and-permissions) for which actions voice can start or stop.

To run without voice, create a separate profile with matching names in the SDK and controller. Omit `voice_session` and its two loan rules from the controller profile. Omit the microphone from the SDK profile if you want it to stay closed. Dances and music can then claim the speaker directly.

## Naps, sleep and reminders

Run the matching SDK and controller. To keep the camera and microphone closed from the first instant the SDK starts, add `--start-asleep` to the SDK serve command. The standard SDK command opens configured devices before the controller connects.

In Studio choose **Take a nap** and enter minutes. **Wake up** ends the nap early. The [laptop profile](profiles/lamp_noodle/laptop.yaml) enables sleep from 11 PM to 7 AM local time. Waking during bedtime grants ten minutes of inactivity before sleep resumes. Set `sleep.enabled` to false to disable automatic bedtime.

Choose **Set reminder** to schedule a message once, at intervals or daily. For water, choose **Interval**, **120** minutes and **Bottle**. **List reminders** shows upcoming reminders, recent messages and cancel buttons. See the [implementation plan and operating details](docs/rest-and-reminders.md) for persistence, privacy and tests.

## Explore a behavior

Open **Explorer** in Behavior Studio or visit [the lifecycle explorer](http://127.0.0.1:8765/explorer) while the controller runs. The page shows a read-only snapshot of the resolved profile. Reload after restarting the controller. Use **Behavior trace** in Studio to see what actually happened in a run.

For the **full offline catalog**, run this from the controller checkout with the lamp SDK installed and the model file in place. It combines every registered behavior with the laptop profile's rules. It reads local manifests without starting services, opening devices or using an API key.

```powershell
uv run python scripts/render_behavior_diagram.py
```

Open `build/behavior-explorer.html`. After changing behaviors, schemas, profiles or the Explorer UI, rerun the command and refresh the browser. Each successful export replaces the same file. If validation fails, the previous export stays available.

To inspect a specific deployment, pass its name, for example `lamp_noodle/laptop`. For another adapter, use `<robot>/<config> --discover` against its running service. Use `--output PATH` for a separate destination or `--model PATH` for a different model. Offline exports include available Python predicate source. Review them before sharing. Studio omits Python source.

- Follow the arrows in **Flow preview** to see the main steps. The animation illustrates their order. It runs independently of the robot and you can pause it.
- In **Dance gangnam**, select **Neutral** under **Get ready** to follow the child behavior. Use the breadcrumb to return. Open **Technical details** to inspect individual lifecycle phases, checks and implementation details.
- **Validating** shows preconditions checked before reserving resources, such as a unique target for **Follow object**. **Preparing** shows checks marked `after_setup=True`, such as the neutral pose required for a dance.
- **Acquiring** separates required reservations from [optional operations](docs/behavior-contract.md#optional-operations). A handler requests an effect with `ctx.try_start()` after checking its primary task. Studio shows held outputs and effect failures. Foreground work can take an optional output while the original run continues.
- **Running** shows invariants and their failure reasons. **Follow object** keeps checking the original target while motion is on loan. Open **Suspended** to see those checks. Both camera detectors check for stalled scenes after the first frame.
- Links below the flow show related behaviors. **Follow object** needs **Detect objects** to be ready and can lend motion control to **Acknowledge**. These behaviors run separately.
- **Contract usage** opens on **In use** and counts each feature once per resolved behavior, including private children and defaults. **Overrides** hides default features. **Available** shows the full checklist and **Unused** shows only zero counts. The loans row counts participating behaviors, so one lender and one borrower count as two. A child trigger grants permission, while **Called by** shows actual declarations. A handler's Python checks and `close()` hook do not count as declared postconditions or cleanup steps. Review notes flag events without subscribers. The resolver rejects invalid interruption rules.

## Profiles

Use the same `<robot>/<config>` in both commands. The lamp adapter reads `adapter/profiles/<robot>/<config>.yaml` for devices, resources and allowed capabilities. The controller reads `profiles/<robot>/<config>.yaml` for a required `behaviors` list and optional `sleep`, `loans` and `interrupts` settings. See the [loan and interruption rules](docs/behavior-contract.md#resource-ownership-and-concurrency). A different robot or filename fails discovery. Explicit YAML paths work too.

The [laptop profile](profiles/lamp_noodle/laptop.yaml) uses [YAML anchors and aliases](docs/behavior-contract.md#yaml-anchors-and-aliases) to reuse lists. For example, `&gestures` names a list and `*gestures` refers to that same list in later rules.

Behavior Studio displays the active profile, its behaviors, resource ownership and run traces. The `visualizations` list in `GET /api/v1/actions` contains [adapter views](docs/adapter-v1.md#dashboard-discovery) such as a static diagram, interactive CAD model or camera preview. With no views the trace fills the workspace.

Profiles load at startup. After editing YAML, restart the affected service and restart the controller to repeat discovery. A dashboard tab connected to the same address picks up the new catalog automatically.

- `uv run behaviors check lamp_noodle/laptop` validates the profile against the running service without opening sessions.
- `uv run behaviors ready lamp_noodle/laptop` opens required providers, waits for workers and shuts down.
- `uv run behaviors serve lamp_noodle/laptop` also accepts HTTP commands. If a required worker fails, the runtime rejects new work until restarted.

Every profile entry and child call must refer to a registered behavior. To expose an SDK operation, [declare a behavior](docs/adding-a-behavior.md) and enable it in the profile. Include `neutral` in any profile that enables a dance. Enabling `set_reminder`, `list_reminders` or `cancel_reminder` requires `scheduler`. The controller checks these dependencies before opening device sessions.

## API

The actions and state responses share a `catalog_id` for each controller instance. Behavior Studio sends this value in the `X-Catalog-Id` header on commands. A stale ID returns HTTP 409 so a command from an old tab cannot start a behavior on a different profile. The header is optional for other clients.

| Request | Result |
|---|---|
| GET /api/v1/actions | Robot ID, config, visualizations, provider manifests, resolved behavior declarations and launch order |
| GET /api/v1/state | Readiness, active runs, claims and simulated pose. Add `?pose=0` to skip reading the pose. |
| GET /api/v1/resources | Owners per local resource |
| POST /api/v1/actions/run_behavior | Start an `explicit` behavior directly from Studio or another API client |
| GET /api/v1/runs/{run_id} | Live or retained receipt |
| POST /api/v1/actions/cancel_run | Request cancellation of a root by run_id |

The laptop profile exposes 24 explicit behaviors. Studio groups search and playback under **Play music**, giving 23 actions in the sidebar. Both `neutral` and `droop` also accept child calls. Dances use `neutral` during setup, and `rest` uses `droop` before sleep. See [Choose triggers](docs/adding-a-behavior.md#choose-triggers) for the available start permissions.

```powershell
$body = '{"name":"follow_object","arguments":{"object":"bottle"}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/actions/run_behavior -ContentType application/json -Body $body
```

**Follow object** takes only `object`. Choose a supported type from the dropdown and keep exactly one matching object in view. Multiple matches prevent a start or end an active run with `ambiguous_target`. Objects of other types can remain in view. If the target disappears, steering pauses. Following can resume on the same track for up to one second. Losing the original track ID or exceeding that time ends the run with `target_lost`.

The controller terminal logs one line per follow request. For a fresh frame it shows the match count, confidence and cutoff, plus any competing label that won the same box. Confidence refers to the strongest accepted match, or the highest score for the requested type if none qualified. A stale frame is flagged separately.

Tracked requests return HTTP 200. Inspect status and terminal reason. A new target while a different follow is active returns already_running in this prototype. Stop the first run before changing targets. An eligible repeated request for the same target reuses its run ID. The last 128 terminal receipts are held in memory.

### Music requests

Send these requests to `POST /api/v1/actions/run_behavior`. Search and playback have separate run IDs. To stop either one, send its `run_id` to `POST /api/v1/actions/cancel_run`.

1. Send `{"name":"search_music","arguments":{"query":"Clouds Mira"}}`. Poll `GET /api/v1/runs/{run_id}` until the search finishes. A successful response contains up to eight public, playable recordings in `result.tracks`.
2. After the user chooses a recording, send `{"name":"play_music","arguments":{"search_id":"search-run-id","track_id":"abc"}}`. Replace `search-run-id` with the successful search’s `run_id` and `abc` with the chosen entry’s `id`. If the result has expired, search again.

For the local demo, send `{"name":"play_music","arguments":{"demo":true,"sway":false}}`. The optional `sway` argument defaults to `true` for both playback modes.

## Where to extend it

- [Add a behavior](docs/adding-a-behavior.md) and register it in the catalog.
- [Register an adapter](docs/adapter-v1.md#registering-an-adapter) that implements the [provider protocols](src/behavior_controllers/adapters/protocols.py).
- [Read the contract](docs/behavior-contract.md) before changing arbitration or execution. Successful cancellation returns `CANCELLED`. A run in `FINALIZING` can still own resources.

## Verification

```powershell
uv run --inexact python -m unittest discover -s tests -v
uv run --inexact --with playwright python scripts/browser_smoke.py
```

The deployment tests run without the lamp SDK. Install the lamp adapter as above to include the runtime integration tests and run the browser test. The browser test uses installed Chrome, temporary loopback servers and mock devices. Stop any other lamp_noodle controller first. Neither suite needs physical hardware.

The [music tests](tests/test_music.py) use generated MP3 audio and mocked Audius responses. The browser test covers search cancellation, selecting between recordings with the same title and interrupting sway during the demo. Check audible output and microphone echo separately on the target hardware.
