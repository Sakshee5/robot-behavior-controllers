# Behavior Studio

[Start the lamp and controller](getting-started.md), then open [Behavior Studio](http://127.0.0.1:8765/) to run behaviors and see what Noodle is doing.

[All guides](../README.md#explore-the-docs) · [Tracking](#follow-an-object) · [Music](#music) · [Automatic behaviors and voice](#automatic-behaviors-and-voice) · [Naps and reminders](#naps-sleep-and-reminders) · [Explorer and traces](lifecycle.md#explore-a-behavior)

## Try a gesture

The [laptop profile](../profiles/lamp_noodle/laptop.yaml) enables 29 [behaviors](../src/behavior_controllers/behaviors/__init__.py). Use the sidebar button to show or hide behaviors. Press **/** to search. Actions with a play icon run immediately. A name ending in **…** opens a form with suggested arguments. A separate **…** button changes optional arguments for a single run.

**Acknowledge** nods three times by default. Open **…** to change **Cycles**. Use one or two nods for a subtle response or four or five for emphasis. To try two behaviors at once, [ask Noodle to nod during music](getting-started.md#try-the-music-and-nod-example). For direct joint movement, use the [lamp SDK](https://github.com/Sakshee5/robot-lamp-sdk).

Drag the simulator to orbit, scroll to zoom and double-click to reset the view. Expand the simulator or camera for a closer look. Captured frames can be reopened from recent runs.

Studio shows a live camera feed automatically for an available RGB stream. The default panel displays plain video. An SDK can supply a custom camera view, such as Noodle’s beam projection, in the same slot.

Try a dance next. Noodle moves to neutral if needed, then starts the choreography, lights and music together. Use **Stop** on the active run to cancel all three. **Neutral** can interrupt a gesture, dance or follow to return to rest. [Follow a dance from Play to Stop](lifecycle.md) to see how the controller handles each step.

## Follow an object

Place one bottle in view. Open **Follow object**, select `bottle` and start following. Try **Acknowledge** while the bottle stays visible. Tracking continues during the nods and steering resumes if the target is still present. See [how motion is shared](lifecycle.md#concurrency-and-resource-policy) and [why tracking can stop](api.md#follow-an-object).

## Music

Studio uses [search_music, play_music and control_music](api.md#music-requests). The Web API reads catalog and library data. [Spotify Soloist](https://developer.spotify.com/personal/documentation/soloist) handles audio on the controller computer, including when the browser is closed.

### Connect Spotify

1. Create a Web API app in the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard). Register the exact redirect URI `http://127.0.0.1:8888/callback`.
2. Add `SPOTIFY_CLIENT_ID=your_client_id` to the controller's `.env` file. Run `uv run spotify-login` and authorize read access to saved tracks, playlists, top tracks and recent history. Restart the controller after changing its environment. Keep the token file under `~/.behavior_controllers/` private.
3. Generate a separate Soloist API key with Premium. Download the [official build](https://developer.spotify.com/personal/documentation/soloist/reference/downloads-and-updates) for your system and extract it to `build/soloist/`. Soloist builds expire after 90 days. Update the binary in place and keep the data directory.
4. From the controller project directory, run `.\build\soloist\soloist.exe setup-api-key` once. Enter the key at the hidden prompt. On macOS and Linux use `./build/soloist/soloist setup-api-key`.
5. [Start the robot service and controller](getting-started.md) as usual. With `play_music` enabled, `uv run behaviors serve lamp_noodle/laptop` starts Soloist as **Behavior Controller**. No third terminal is needed.
6. For first-time pairing, open the Spotify app on the same local network and select **Behavior Controller** in Spotify Connect. Soloist [restores the saved session](https://developer.spotify.com/personal/documentation/soloist/concepts/authentication) on subsequent starts. You can close the Spotify app after pairing.

### Receiver lifecycle

Profiles with `music_session` manage the receiver through the standard launch lifecycle. Both `serve` and `ready` start launch services. `ready` closes them after the readiness check. Standalone search, `check` and `export` leave the receiver alone. The controller reuses a running local receiver, including one waiting for pairing. On normal shutdown or Ctrl+C, it finishes active behaviors before stopping the receiver it started. A separately started receiver stays running.

- **Check pairing.** While the controller runs, use `.\build\soloist\soloist.exe ctl status` in PowerShell. Look for `logged in: yes`. For an existing receiver, select its configured name in Spotify Connect.
- **Playback unavailable.** Other behaviors and catalog search still work. Check the startup warning, the installed binary, the saved Soloist key and pairing. Restart the controller after fixing setup. An externally started receiver must expose [its local WebSocket](https://developer.spotify.com/personal/documentation/soloist/reference/websocket-api) with `--ws 127.0.0.1:0`. Keep it on loopback because the socket has no authentication. Playback never falls back to another device.
- **Custom data directory.** Use the same OS account for setup and serving. For a custom directory, set `SOLOIST_DATA_DIR` in the controller environment and pass the same path with `--data-dir` to `setup-api-key` and `ctl status`. The controller uses that directory for startup and discovery.

### Play music

- Choose **Track**, **Album**, **Artist** or **Playlist**, enter a query, then select a result. **My playlists** can browse saved playlists or filter by name. Availability depends on the Spotify account and catalog.
- Choose **Liked**, **Top tracks** or **Recently played** for direct playback. Pick the number of songs and, for top tracks, the period. Shuffle rearranges this batch. Duplicate tracks count once.
- Set repeat, shuffle and optional volume before playing. Blank volume keeps the current level. **Sway when free** appears only when the robot supports it.
- Choose **Control music** under **Music**. For **Volume**, enter a percentage or a signed change. For example, `-10` lowers a song from 45% to 35%. **Seek** takes a position in seconds. **Restart** goes back to the beginning of this track.
- **Pause** stops music and sway. You can talk with the robot and hear its replies. **Resume** borrows the speaker again and continues the same song from the paused position. If a dance is using the speaker, wait until it finishes and resume again. Use **Next** or **Previous** while playing a collection, album or playlist.
- **Stop search** cancels lookup. **Stop** on the playback run ends the session. Pausing externally in Spotify, transferring devices or changing to a different selection also ends the run. A queued song may remain in Spotify. Turn off Spotify autoplay and clear any existing queue when you want silence after the selection.

### Voice delegation

Start music in Studio or ask Noodle to play a song or collection. Try "Play my liked songs", "Turn it down", "Pause the music", "Resume" or "Stop the music". Voice and Studio control the same playback session.

The microphone can capture music during playback and sends audio to OpenAI while voice is running. Spoken replies stay muted during the speaker loan.

## Automatic behaviors and voice

The laptop profile starts five services when awake. They handle object detection, face detection, scheduling, music sessions and voice. A sustained frontal face can trigger one greeting. A single book in view for 0.75 seconds can start automatic following with the current brightness. To trigger it again, remove all books for at least three seconds and bring one back. After a minute of free motion, the lamp can move briefly on its own. See [automatic behaviors](lifecycle.md#automatic-behaviors-in-the-laptop-profile) for timing and [resource conflicts](lifecycle.md#which-behavior-gets-control) for what happens when the lamp is already busy.

While awake, the laptop profile sends continuous microphone audio to OpenAI. Camera frames stay local. Read [what voice can access](communication.md#voice-sessions-and-permissions) or [configure a profile without voice](getting-started.md#run-without-voice).

## Naps, sleep and reminders

To keep the camera and microphone closed from the first instant the SDK starts, add `--start-asleep` to the SDK serve command. The standard SDK command opens configured devices before the controller connects.

In Studio choose **Take a nap** and enter minutes. **Wake up** ends the nap early. The [laptop profile](../profiles/lamp_noodle/laptop.yaml) enables sleep from 11 PM to 7 AM local time. Noodle sleeps after ten minutes of inactivity, including time before 11 PM. If you last spoke at 10:58 PM, Noodle stays awake until 11:08 PM. Waking Noodle manually restarts the timer. Set `sleep.enabled` to false to disable automatic bedtime.

Choose **Set reminder** to schedule a message once, at intervals or daily. Pick an optional object to point at when the reminder is due. **List reminders** shows upcoming reminders, recent messages and cancel buttons.

By voice, Noodle can infer a useful object from the purpose of the reminder and the conversation. Name a target to be specific or ask for speech only to skip pointing. The [planner](../src/behavior_controllers/behaviors/helpers/voice/session_templates/live_planner.md) chooses the cue when saving the reminder. At delivery, pointing requires one fresh match and available motion. The reminder still goes to voice if pointing fails. See [reminder delivery](rest-and-reminders.md#reminder-delivery) for persistence, sleep and privacy.

## Extending Studio

The profile selects behaviors. Each behavior declares its arguments, results and optional presentation. Studio builds the default form from the argument schema and shows run status in the trace. Missing or unknown presentation keys keep those defaults.

Reuse an existing component when the data fits. For example, a behavior returning `{"names": ["desk", "home"]}` can display saved destinations with this declaration.

```python
presentation=Presentation(group="Navigation", icon="target", result_view="saved_places")
```

The list offers a **Go to** button only when the profile enables `go_to_place`. Other result views include `place_saved`, `location_summary`, `reminders`, `reminder_set` and `png`. The [named place commands](../src/behavior_controllers/behaviors/named_places/behavior.py) show the corresponding navigation schemas.

- For a new interaction, add a reusable component under [ui/components](../src/behavior_controllers/ui/components/). Select it through `presentation.form` for inputs or `presentation.result_view` for results. Use the same key for any behavior with a compatible schema.
- Connect input readers in [arguments.js](../src/behavior_controllers/ui/arguments.js) and register result handlers in `resultViews` in [studio.js](../src/behavior_controllers/ui/studio.js). Result handlers receive the run when the action response includes a result. Keep commands on the normal controller API.
- For a robot's live simulator, map or camera, use [adapter visualizations](adapter-v1.md#dashboard-discovery). Studio discovers them independently of behavior forms and results.

## Understand a run

Behavior Studio displays the active profile, its behaviors, resource ownership and run traces. The `visualizations` list in `GET /api/v1/actions` contains [adapter views](adapter-v1.md#dashboard-discovery) such as a static diagram, interactive CAD model or camera preview. With no views the trace fills the workspace.

Open [Explorer](lifecycle.md#explore-a-behavior) to inspect the rules for a behavior. Open a [Behavior trace](lifecycle.md#read-a-run-in-studio) to see the trigger, held resources and timing of a particular run. While music plays, the trace identifies the speaker lender and shows whether sway currently holds motion. A finished run has released its resources. The [HTTP API](api.md) exposes the same actions to other local clients.
