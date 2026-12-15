# Implement `play_music` for Noodle

The experience to prove is simple. Noodle plays a song and sways. A face appears and Noodle turns to greet the person. The same recording keeps playing without pausing or restarting. When the greeting ends, Noodle can sway again. The same rule applies to tracking an object, pointing or nodding.

## Provider

Use [Audius](https://docs.audius.co/api/) for on-demand playback through Noodle's speaker. A request names one song and optionally the artist. Catalog coverage varies. If the requested recording is missing, say so and leave the speaker free. Never silently substitute a remix, cover or unrelated result.

Keep Audius search and streaming in the Python controller. The lamp SDK receives decoded samples through `audio.stream`. The offline demo uses `audio.output` for a complete, bounded clip. The first release needs only search, play and Stop. Leave account linking, liked songs, playlists and queues out of scope.

Spotify's [player API](https://developer.spotify.com/documentation/web-api/reference/start-a-users-playback) controls a Spotify device. Its [developer policy](https://developer.spotify.com/policy) restricts voice control. This implementation targets Audius and local playback. It does not connect to a Spotify library.

## First milestone

Prove speaker ownership and interruptible motion with one short test track. Start and stop it in Studio. Use generated audio or a fixture we have permission to play. The laptop profile exposes the offline demo through `play_music` with `{"demo": true}`. Starting the profile does not contact Audius or start playback.

### 1. Add a finite `sway` operation to the lamp SDK

- Reuse the sway pattern in `robot_lamp_sdk/src/capabilities/idle_shift.py`. Keep the existing randomized idle behavior intact. Music needs to request a sway directly.
- Start from the current pose, respect joint and speed limits, and settle back to that pose on natural completion. Cancellation should stop promptly without scheduling a return move that could fight the next owner.
- Register the capability and expose it in `robot_lamp_sdk/adapter/capabilities.py`. For the first version, use empty arguments, a `playback.v1` handle and a single write claim on `lamp.motion`. Use a gentle independent rhythm. Beat analysis can wait.

### 2. Use a finite playback root

Create `src/behavior_controllers/behaviors/play_music/` with `__init__.py` exporting `SPEC` and `SEARCH_SPEC` and `behavior.py` containing the handlers. One song has a natural end. Both roots are finite and independently cancellable. Register it in the [behavior catalog](../src/behavior_controllers/behaviors/__init__.py). Keep playback buffering in a small helper if needed.

Use the [optional operation contract](behavior-contract.md#optional-operations) and the existing [playback helper](../src/behavior_controllers/behaviors/helpers/playback.py). The playback dependencies below share one required speaker claim. Require a positive sample rate on both audio operations and `drainable: true` on the streaming operation in the [actual declarations](../src/behavior_controllers/behaviors/play_music/behavior.py).

```python
dependencies = (
    operation("audio.output", input="mono-f32.v1", output="empty.v1", access="write"),
    operation("audio.stream", output="audio-stream.v1", access="write"),
    playback("sway", optional=True),
)
```

| Resource | Ownership during playback |
|---|---|
| `audio.output` | Required for local playback. On the laptop, borrow it from `voice_session`. |
| `audio.input` | Stays with `voice_session`. Music never claims the microphone. |
| `lamp.motion` | Optional. Request it only while music is playing and sway is enabled. |
| `lamp.led` | Unclaimed by music. Other behaviors may use it freely. |

An optional operation still needs a compatible SDK manifest at profile resolution. Enable the behavior only on a profile that provides all three operations. If playback eventually runs entirely on a separate device, revisit the speaker claim before wiring it up.

### 3. Drive playback and motion together

- Validate the request in `prepare()`. Start playback only after admission. Allow one music run at a time and reject duplicates initially.
- Keep network calls and decoding off the controller thread. For `audio.stream`, feed bounded chunks at the adapter's advertised sample rate. Distinguish the end of input from the last audible sample. Use the SDK's `available_frames` and `queued_frames` to target at most half a second of queued audio. Start sway after `rendered_frames` advances. Yield during a stall and fail after 15 seconds without progress. Seal input with `finish()` and keep the loan until the device confirms completion. `flush()` discards samples.
- Poll primary playback first. Request sway on each poll while wanted. Treat a busy motion resource as normal. The runtime owns the optional handle and releases it on completion, preemption or exit.

```python
# Handler sketch. The player methods illustrate the intended behavior.
def poll(self):
    state = self.player.poll()  # Raise on playback failure.
    if state == "finished":
        return {}
    if state == "playing" and self.sway:
        self.ctx.try_start("sway", {})
    elif self.ctx.has_optional("sway"):
        self.ctx.stop_optional("sway")
```

- Let a safely failed sway stay disabled for this run. Avoid resetting its error every poll. An unconfirmed stop follows the existing [fault and cleanup rules](behavior-contract.md#failure-and-health).
- On cancellation, completion or failure, stop the audio handle, discard pending samples and shut down any worker within the cleanup budget. Keep cleanup idempotent. Never issue a final motion command after losing the grant.

### 4. Wire the profile and verify interactions

Declare `search_music` and `play_music` in the [laptop profile](../profiles/lamp_noodle/laptop.yaml). Both run on explicit requests. The same profile launches `voice_session` and grants `play_music` a speaker loan. Profiles without `voice_session` omit that loan and playback claims the speaker directly. The object detector checks for foreground motion ownership so optional sway cannot suppress a book alert. Keep music separate from the dance list because those actions have different motion permissions. No new scheduler task, lifecycle phase or per-alert interruption rule is needed.

| Situation | Expected result |
|---|---|
| Tracking already owns motion | Music starts immediately. Sway waits. |
| A greeting, nod or follow needs motion | Sway stops before the new motion starts. Audio continues on the same handle. |
| Motion becomes free again | Fresh demand can start another sway. Existing idle motion yields under its normal policy. |
| A light-only command runs | Playback and sway continue. |
| A dance needs the speaker | Initially reject the conflict. Decide later whether an explicit dance request should stop music. |
| Stop, rest or shutdown | End playback and sway. Return the speaker to a live voice session only after a confirmed stop and a healthy exit. |

## Second milestone — play one Audius track

1. **Configure the provider.** The controller installs PyAV as a standard dependency. The [REST reference](https://docs.audius.co/api/) permits unauthenticated public reads. If configured, send `AUDIUS_API_KEY` as `x-api-key` to `https://api.audius.co/v1` for higher rate limits. Keep credentials and signed URLs out of Studio, voice tools and traces. Only explicit requests contact Audius. The demo needs no extra dependencies.
2. **Search before claiming the speaker.** Run `GET /tracks/search` with a URL-encoded `query` and a small result limit on a worker. Keep only public, [streamable, ungated tracks](https://docs.audius.co/sdk/tracks/). Show title and artist in Studio. Always require a click on a recording, even for one match. Keep `search_music` separate from playback so it can be stopped by run ID. Search holds no robot resources. Keep `prepare()` free of network calls.
3. **Play the selection.** Submit `search_id` and `track_id` to `play_music`. Check the ID against a successful search receipt still in the runtime's bounded history. Expired results require another search. After admission, open `GET /tracks/{track_id}/stream` on a worker with bounded timeouts. Follow HTTPS redirects without forwarding credentials to other hosts. Decode incrementally, resample to the speaker rate and feed bounded chunks through the streaming handle. Use a separate process with a bounded queue to allow cancellation during DNS, network reads or decoding. Begin sway only when audio starts. Finish after the speaker drains.
4. **Stop locally.** Cancel pending search or the active run through Studio. Discard late results so a cancelled request cannot start playback. Close the stream and decoder, clear buffered audio and use the existing handle cleanup. Stop needs no Audius API call. If access changes, a request times out or decoding fails, report the failure and release any claims through the same cleanup path.

## Try it in Studio

Follow the [laptop setup](../README.md#run-coordinated-behaviors) for the SDK, simulator, model and `OPENAI_API_KEY`. The demo generates its audio locally. The laptop voice session still connects to OpenAI. Run the SDK with `uv run robot serve lamp_noodle/laptop`. From the controller checkout run

```powershell
uv run behaviors serve lamp_noodle/laptop
```

Open [Studio](http://127.0.0.1:8765/), choose **Play music**, then **Play offline demo**. The generated phrase lasts 16 seconds. Try **Acknowledge** during the song, or turn off **Sway when free** before starting. Stop the active run from the trace.

Public Audius search and playback work without an Audius key. Studio sends your search terms to Audius when you submit the search. Enter the title and optional artist, select **Search Audius**, then choose a recording. **Stop search** or closing the dialog discards the pending selection. Search never starts playback automatically.

The laptop voice session continues sending microphone audio to OpenAI during the loan. It may pick up music. Speech output is muted and voice has no music tools. Studio Stop remains available.

## Later milestones

1. **Voice.** Verify Audius permits the intended voice use before enabling it. Map an explicit song request to the same search and selection flow. Clarify ambiguous matches before borrowing the speaker. Update the [voice allowlist](../src/behavior_controllers/behaviors/voice_session/behavior.py) and [tool authorization](../src/behavior_controllers/behaviors/voice_session/tools.py). Let voice stop its own pending requests and runs. Preserve the existing restrictions on cancelling Studio runs.
2. **Real-device audio.** Speaker loans let voice keep listening while spoken replies are muted. Verify acoustic echo cancellation on the actual microphone and speaker before relying on spoken stop. Keep Studio Stop available. Defer mixing, ducking and beat synchronization.

## Verification

Offline tests use a simulated lamp, mock devices, generated MP3 audio and mocked provider responses. The Studio browser test covers the demo, nod handoff, stop, cancelled search, two results with the same title and stopping before decoded audio arrives. A separate headless Studio check returned eight live Audius results without credentials. The simulated speaker received non-silent decoded samples during sway, an injected face greeting and resumed sway. Studio Stop cancelled the single stream. A second live check confirmed a nod on that same playback path. These short checks used in-memory audio, with no hardware connected. End-of-track drain was tested offline. Physical motion, audible output, acoustic echo cancellation and authenticated quotas remain unverified.

## Acceptance checks

- [x] SDK tests cover sway completion, cancellation, joint limits and the motion-only manifest.
- [x] Controller tests verify audio starts once, survives repeated motion handoffs and stops once. Exercise a busy start, a failed sway and a failed audio stop with a voice lender.
- [x] Verify a pending foreground request wins over new sway and idle work. Use [the optional resource tests](../tests/test_optional_resources.py) as fixtures. Test actual automatic greetings and object tracking. A blocked dance must preserve both music and sway.
- [x] Verify natural completion returns the speaker, repeated sway cycles introduce no drift, and voice continues receiving microphone samples. Exercise buffer starvation and recovery.
- [x] Verify no orphaned workers, handles, loans or grants after completion, cancellation, rest and shutdown. An unconfirmed audio stop must prevent speaker resumption.
- [x] Run both repositories' simulated test suites and a Studio smoke test. Record any hardware checks still outstanding and update the behavior and profile docs.
- [x] With mocked Audius responses, test a direct match, ambiguous titles, no match and gated or unavailable tracks. Verify search never borrows the speaker.
- [x] Test Stop during search, buffering and playback. Simulate a timeout, rate limit, broken stream and decode failure. Verify no late playback or leaked speaker loan.
- [x] Separately run an opt-in Studio check with live Audius playback. Find a public track, play it, interrupt sway with a greeting and stop the track. Keep live calls out of the offline suite.
