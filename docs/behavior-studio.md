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

You can ask Noodle to play a song or use **Play music** in the [local web dashboard](http://127.0.0.1:8765/). Both use the same [search and playback behaviors](api.md#music-requests).

- **Play offline demo** generates the [example tune](getting-started.md#try-the-music-and-nod-example) locally. Uncheck **Sway when free** before starting for audio alone.
- **Search Audius** sends the song title and optional artist to [Audius](https://docs.audius.co/api/). Choose a recording by title and artist to start playback. Search leaves the speaker free, even if there is only one match. **Stop search** or closing the dialog cancels a pending search.

### Music by voice

Try “Play Jenny by Steve Aoki and 3LAU” or “Play the offline demo without swaying.” For a song request, Noodle searches Audius, plays a clear match and asks which recording you mean if several fit. “Search for Jenny” asks for results only. You can then choose a track in conversation.

For music you requested in this conversation, say “Stop the music” to end playback or “Cancel the search” while waiting. You can always use **Stop** on the active run in Studio. The laptop microphone keeps sending audio to OpenAI and may pick up the song. Noodle can hear requests while playing, but its spoken replies are muted until playback ends.

The standard install includes PyAV. Use a lamp SDK that supports [streaming and sway](adapter-v1.md#music-playback). Public tracks need no Audius key. You can add `AUDIUS_API_KEY` to `.env` for higher rate limits. Only searches and track selections contact Audius. Playback uses the lamp speaker and supports one track at a time. Spotify libraries, playlists and queues are unsupported.

## Automatic behaviors and voice

The laptop profile starts four services when awake. They handle object detection, face detection, scheduling and voice. A sustained frontal face can trigger one greeting. A single book in view for 0.75 seconds can start automatic following with the current brightness. To trigger it again, remove all books for at least three seconds and bring one back. After a minute of free motion, the lamp can move briefly on its own. See [automatic behaviors](lifecycle.md#automatic-behaviors-in-the-laptop-profile) for timing and [resource conflicts](lifecycle.md#which-behavior-gets-control) for what happens when the lamp is already busy.

While awake, the laptop profile sends continuous microphone audio to OpenAI. Camera frames stay local. Read [what voice can access](communication.md#voice-sessions-and-permissions) or [configure a profile without voice](getting-started.md#run-without-voice).

## Naps, sleep and reminders

To keep the camera and microphone closed from the first instant the SDK starts, add `--start-asleep` to the SDK serve command. The standard SDK command opens configured devices before the controller connects.

In Studio choose **Take a nap** and enter minutes. **Wake up** ends the nap early. The [laptop profile](../profiles/lamp_noodle/laptop.yaml) enables sleep from 11 PM to 7 AM local time. Noodle sleeps after ten minutes of inactivity, including time before 11 PM. If you last spoke at 10:58 PM, Noodle stays awake until 11:08 PM. Waking Noodle manually restarts the timer. Set `sleep.enabled` to false to disable automatic bedtime.

Choose **Set reminder** to schedule a message once, at intervals or daily. Pick an optional object to point at when the reminder is due. **List reminders** shows upcoming reminders, recent messages and cancel buttons.

By voice, Noodle can infer a useful object from the purpose of the reminder and the conversation. Name a target to be specific or ask for speech only to skip pointing. The [planner](../src/behavior_controllers/behaviors/voice_session/prompts/delegation.md) chooses the cue when saving the reminder. At delivery, pointing requires one fresh match and available motion. The reminder still goes to voice if pointing fails. See [reminder delivery](rest-and-reminders.md#reminder-delivery) for persistence, sleep and privacy.

## Understand a run

Behavior Studio displays the active profile, its behaviors, resource ownership and run traces. The `visualizations` list in `GET /api/v1/actions` contains [adapter views](adapter-v1.md#dashboard-discovery) such as a static diagram, interactive CAD model or camera preview. With no views the trace fills the workspace.

Open [Explorer](lifecycle.md#explore-a-behavior) to inspect the rules for a behavior. Open a [Behavior trace](lifecycle.md#read-a-run-in-studio) to see the trigger, held resources and timing of a particular run. While music plays, the trace identifies the speaker lender and shows whether sway currently holds motion. A finished run has released its resources. The [HTTP API](api.md) exposes the same actions to other local clients.
