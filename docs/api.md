# Controller HTTP API

[All guides](../README.md#explore-the-docs) · [First request](#start-a-behavior) · [Endpoints](#endpoints) · [Object tracking](#follow-an-object) · [Music](#music-requests)

[Start the controller](getting-started.md#start-noodle-and-the-controller) before making requests. The default base URL is `http://127.0.0.1:8765`. Send POST bodies as JSON with `Content-Type: application/json`.

## Start a behavior

Use PowerShell to request one nod, then read its [run receipt](behavior-contract.md#one-run-from-request-to-receipt). A successful HTTP response can describe a run that is still in progress. Inspect `status` and `reason` for the outcome.

```powershell
$base = "http://127.0.0.1:8765/api/v1"
$body = '{"name":"acknowledge","arguments":{"cycles":1}}'
$run = Invoke-RestMethod -Method Post -Uri "$base/actions/run_behavior" -ContentType application/json -Body $body
Invoke-RestMethod -Uri "$base/runs/$($run.run_id)"
```

To stop an active root run, post `{"run_id":"your-run-id"}` to `/api/v1/actions/cancel_run`. Poll the receipt until the controller finishes cleanup. It keeps the last 128 terminal receipts in memory.

## Endpoints

| Request | Result |
|---|---|
| GET /api/v1/actions | Robot ID, config, visualizations, provider manifests, resolved behavior declarations and launch order |
| GET /api/v1/camera.jpg | Local Studio feed when `camera_preview` is true. Send the current `catalog_id` as `X-Catalog-Id`. Frames are unavailable during sleep and when stale. |
| GET /api/v1/state | Readiness, active runs, claims and simulated pose. Add `?pose=0` to omit pose data. Required telemetry is still checked. During a transient outage `health` becomes `DEGRADED` and `blocked_actions` lists unavailable explicit actions. Independent services stay ready. |
| GET /api/v1/resources | Owners per local resource |
| POST /api/v1/actions/run_behavior | Start an `explicit` behavior directly from Studio or another API client |
| GET /api/v1/runs/{run_id} | Live or retained receipt |
| POST /api/v1/actions/cancel_run | Request cancellation of a root by `run_id` |
| POST /api/v1/actions/wake_up | Request a wake-up from [rest](behavior-studio.md#naps-sleep-and-reminders) with `{}` |
| POST /api/v1/actions/activity | Report user activity with `{}` while the controller is ready and awake |

The actions and state responses share a `catalog_id` for each controller instance. Behavior Studio sends this value in the `X-Catalog-Id` header on commands. A stale ID returns HTTP 409 so a command from an old tab cannot start a behavior on a different profile. The header is optional for other clients.

The lamp laptop profile exposes 25 explicit behaviors. Studio groups search and playback under **Play music**, giving 24 actions in the sidebar. Both `neutral` and `droop` also accept child calls. Dances use `neutral` during setup, and `rest` uses `droop` before sleep. See [Choose triggers](adding-a-behavior.md#choose-triggers) for the available start permissions.

## Resource fields

Inspect the resolved plan and the live receipt separately.

```powershell
$music = (Invoke-RestMethod "$base/actions").behaviors.play_music
$music.dependencies.operations | Select-Object name, availability, acquisition, resolved
$music.interface.arguments | ConvertTo-Json -Depth 8
$music.resources | ConvertTo-Json -Depth 8
(Invoke-RestMethod "$base/runs/$($run.run_id)").resources
```

The [resolved resource section](behavior-contract.md#reading-a-resolved-behavior) lists requirements and permissions. A receipt reports `resources.held` (root reservations or a child grant), `borrowed_from` and `lent_to` keyed by resource with the other run's name and ID, plus `optional_held` and `optional_errors`. Each loan reports its immediate neighbor. A suspended run can show both `borrowed_from` and `lent_to` for the same output while the last borrower holds it. Completed runs have released ownership.

When `phase` is `SUSPENDED`, check `suspension_reason`. A `loan` resumes automatically after the last borrowed resource returns. A `voluntary` suspension holds no reservations and needs an explicit resume. Both keep `status: RUNNING` and the same run ID.

Each run reports `origin` (such as `studio`, `api`, a detector or a service) and `authority` (`explicit`, `automatic` or `background`). Children inherit these values and report their immediate caller as `initiated_by`. Delegated requests also carry `source_run_id` and `call_id`. Cancellation records `cancelled_by` and `cancel_authority`. The Studio client marks requests with `X-Client: studio` for attribution. Both HTTP clients have the same permissions.

For `play_music` with `source: selection`, send a retained successful `search_music` run ID as `search_id` and a matching `item_id`. Repeat the search if the reference has expired.

### Migrating catalog clients

Read `schema_version` on `GET /api/v1/actions` or on an individual resolved behavior. Version `2` is the first explicitly versioned catalog. Older catalogs omit this field. The HTTP route version and the adapter manifest version are independent. `catalog_id` still identifies a running controller instance.

| Version 2 field | Meaning |
|---|---|
| `dependencies.results` | Map of required run ID arguments to the behaviors that produced their results. |
| `presentation.form` | Optional specialized Studio control. Clients can still use the argument schema. |
| `configuration.values` | Effective settings, previously directly under `configuration`. |
| `configuration.schema` | Allowed settings, types, bounds and declared defaults. |
| `interface.result`, `interface.failures` | Success payload schema and a dictionary of domain-specific reasons. Generic runtime failures remain possible. Read `reason` and `category` on a failed receipt. |
| `lifecycle.preconditions[].check_at` | Array of checkpoints. Earlier `after_setup: true` maps to `["before_execution"]` and false maps to `["validation"]`. Both can now apply. |
| `lifecycle.postconditions[].on` | Selected exits from `success`, `failure` and `cancellation`. |
| `lifecycle.suspendable` | Whether the handler can [voluntarily suspend and resume](behavior-contract.md#voluntary-suspension). Defaults to `false`. Loan permissions are independent. |
| Child calls | `on_failure` is `fail` or `continue`, replacing the `optional` flag. `save_as` stores a result and `inputs` maps arguments to a result `source` and `path`. |

The fields under `behaviors.<name>` now match the [grouped declaration](behavior-contract.md#field-groups). The run request body still takes `name` and `arguments` at the top level.

| Previous catalog field | Current path |
|---|---|
| `execution`, `composition` | `execution.type`, `execution.composition`. `execution.handler` gives the class name for Python handlers. |
| `triggers` | `activation.triggers` |
| `arguments`, `result_schema`, `accepts_empty` | `interface.arguments`, `interface.result`, `interface.accepts_empty` |
| `dependencies`, `ports`, `unavailable_operations` | `dependencies.operations`, `dependencies.streams`, `dependencies.services`, `dependencies.results`, `dependencies.checks`. Read `resolved.provider`, `resolved.claims` and `resolved.available` on each operation or stream. |
| `provides`, `emits`, `listens`, `delegates` | The same field names under `communication` |
| `claims`, `optional_claims` | `resources.required`, `resources.optional`. The policy and directional permissions also live under `resources`. |
| `concurrency_policy`, `max_instances` | `concurrency.policy`, `concurrency.max_instances` |
| Lifecycle steps and predicates | The same field names under `lifecycle` |
| `timeout_s`, `ready_timeout_s`, `acquisition_timeout_s`, `cleanup_timeout_s`, `recovery_timeout_s` | `timeouts.execution_s`, `timeouts.ready_s`, `timeouts.acquisition_s`, `timeouts.cleanup_s`, `timeouts.recovery_s` |

Adapter operations `play_audio` and `stream_audio` both write the `audio.output` resource. Upgrade the adapter and controller together.

## Follow an object

```powershell
$body = '{"name":"follow_object","arguments":{"object":"bottle"}}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/v1/actions/run_behavior -ContentType application/json -Body $body
```

**Follow object** takes only `object`. Use a type listed in the [Studio dropdown](behavior-studio.md#follow-an-object) and keep exactly one matching object in view. Multiple matches prevent a start or end an active run with `ambiguous_target`. Objects of other types can remain in view. If the target disappears, steering pauses. Following can resume on the same track for up to one second. Losing the original track ID or exceeding that time ends the run with `target_lost`.

The controller terminal logs one line per follow request. For a fresh frame it shows the match count, confidence and cutoff, plus any competing label that won the same box. Confidence refers to the strongest accepted match, or the highest score for the requested type if none qualified. A stale frame is flagged separately.

An eligible repeated request for the same target reuses its run ID. Requesting a different target while following returns `already_running`. Stop the first run before changing targets.

## Music requests

[Connect Spotify and pair Soloist](behavior-studio.md#connect-spotify) before playback. Send requests to `POST /api/v1/actions/run_behavior`. Search and playback have separate run IDs. To stop either one, send its `run_id` to `POST /api/v1/actions/cancel_run`.

**Choose a specific item.** Search by `type` and `query`. The catalog supports `track` (default), `album`, `artist` and `playlist`. For `my_playlists`, the name filter is optional. To browse personal tracks, specify `liked`, `top_tracks` or `recently_played` without a query. Search returns up to `limit` items, 1–10 with a default of 8.

```json
{"name":"search_music","arguments":{"type":"album","query":"Kind of Blue Miles Davis"}}
```

Poll `GET /api/v1/runs/{run_id}` for success. Each entry in `result.items` has an `id`, `type`, `title` and `subtitle`. Pass the search run ID and one matching item ID. Repeat the search if the result has expired.

```json
{"name":"play_music","arguments":{"source":"selection","search_id":"search-run-id","item_id":"chosen-id"}}
```

**Play a personal collection.** Use `liked`, `top_tracks` or `recently_played` directly without IDs. The controller requests up to `limit` tracks, 1–50 with a default of 20. Only `top_tracks` accepts `time_range`, for both browsing and playback. Choose `short_term`, `medium_term` (default) or `long_term`.

```json
{"name":"play_music","arguments":{"source":"top_tracks","time_range":"short_term","limit":12,"shuffle":true}}
```

All sources accept `shuffle` (default false), `repeat` (`off`, `track`, `context`) and optional `volume` (0–100). `sway` defaults to true on robots that support it. One run spans the selected context or batch. Playback always targets the paired local Soloist receiver.

**Control the current session.** Send one `control_music` action per request. For example, this turns the music down five percentage points.

```json
{"name":"control_music","arguments":{"action":"volume","delta":-5}}
```

| Action | Extra arguments | Effect |
|---|---|---|
| `volume` | Exactly one of `volume` (0–100) or `delta` (−100 to 100) | Set an integer percentage or adjust the current level by whole percentage points, limited to 0–100. |
| `pause` | None | Confirm the pause, stop sway and return the speaker to voice while preserving the session. |
| `resume` | None | Borrow the speaker again, continue the paused track and restore sway when available. |
| `next` | None | Skip to the next track in the selection. |
| `previous` | None | Go to the previous track in the selection. |
| `restart` | None | Seek to the beginning of the current track. |
| `seek` | `position_s` | Seek to an absolute position in whole seconds, starting at zero. |

Poll the command's run ID for completion. The result includes `action` and, when applicable, `volume` or `position_s`. The original `play_music` run keeps its ID. Stop it with `cancel_run` using the playback run ID.

The `music_not_playing` precondition checks for a controllable `play_music` session at validation and again before execution. A command cannot move to a replacement session. If a dance borrowed the speaker from playing music, controls are unavailable until the dance finishes.

While explicitly paused, voice can speak and music volume and seeking still work. If a dance borrows the speaker from voice, `resume` returns `resource_busy` and leaves the song paused. Retry after the dance. Resume before changing tracks. A single track has no next or previous selection. Personal collections wrap only when `repeat` is `context`. An unavailable track returns `track_unavailable`.

Only user requests may resume playback. An automatic delegation receives `resume_requires_request`. For the dashboard controls, see [Music in Behavior Studio](behavior-studio.md#music).
