# Rest and reminder implementation plan

Both repositories use `codex/rest-and-reminders`. Deploy the SDK and controller together.

1. **robot_lamp_sdk**. Separate peripheral lifetime from the body. Add a session command that closes camera, microphone and speaker, freezes output and blocks other clients. Keep pose telemetry and the owning controller's droop and neutral operations available. Hide cached preview images. Reopen devices together on wake. Verify with fake drivers and two loopback clients.
2. **behavior_controllers**. Add a rest admission gate, drain foreground roots, pause launch workers, suspend devices, run droop, wait, then clean up through neutral and restart fresh workers. Keep scheduler and Studio live. Test early cancellation, interrupted entry, timed completion and failure paths.
3. **Scheduling**. Keep one launch service with separate idle, bedtime and reminder policies. Use local civil time for sleep and daily reminders, monotonic time for naps and inactivity, and persisted timestamps for reminders across restarts. Test overnight boundaries, manual override, deferred one-offs and skipped repeats.
4. **Actions**. Add reminder creation, listing and cancellation. For optional pointing, let `point_at_object` check the latest detections when the reminder fires. Deliver speech independently so target ambiguity or busy motion cannot suppress a reminder. Test stale and missing targets and concurrent use.
5. **Integration**. Connect voice tools, prompts, Studio controls, state and wake API. Exercise the laptop profile with simulated drivers and mock voice. Run both test suites and document the live-device checks separately.

## Runtime behavior

`rest` is a finite root. A delegated or explicit nap takes `{"mode":"nap","duration_s":900}`. Only the scheduler requests overnight sleep. On admission the runtime blocks competing roots including queued voice and event requests, cancels other activities and waits for cleanup. Launch workers stay registered and retain reservations. They stop polling while paused. The scheduler remains active. Every provider used by the profile must implement [rest control](adapter-v1.md#requirements-checked-before-opening-a-session).

After all providers confirm suspension and the droop child completes, the nap clock starts. On wake, neutral runs before devices reopen. On the laptop profiles, face detection, object detection and the new voice connection start together. Studio stays in waking mode until all services report ready on the same tick. Each service trace records `resumed` when startup begins and `wake_ready` when the service reports ready. Automatic greetings and voice commands wait until the robot is awake. Voice discards microphone samples captured during startup.

If a provider or worker fails during wake, the controller attempts to suspend every provider again and reports a fault. Inspect the device problem before restarting the controller.

Scheduled sleep starts once the local sleep window is open and `sleep.inactivity_timeout_s` has elapsed since the last interaction. The timer includes inactivity before bedtime. A controller that starts inside the window with no activity history sleeps immediately. Studio key presses, clicks and taps, reported speech starts and stops, and user requests through the API or voice refresh the timer. Automatic reminder cues leave the timer unchanged. A requested behavior keeps the lamp awake until it finishes, then the full timeout applies. Polling state, automatic movement and face events do not count.

Studio sends `POST /api/v1/actions/wake_up` with `{}`. Waking manually or cancelling the rest run restarts the inactivity timer. A nap ending during bedtime continues directly into scheduled sleep. Wake by timer or UI while the mic is off.

A stopped or disconnected controller leaves a sleeping SDK closed. The next controller adopts the sleeping session. Outside bedtime use **Wake up**. Nap deadlines and temporary overrides are in memory. Noodle opens devices at service startup by default. Add `--start-asleep` to its [service command](getting-started.md#start-noodle-and-the-controller) for a private startup. SO-101 opens laptop devices on first use.

## Reminder delivery

Send this body to `POST /api/v1/actions/run_behavior` to register a recurring water reminder.

```json
{
  "name": "set_reminder",
  "arguments": {
    "message": "Drink some water",
    "schedule": {"type": "interval", "every_s": 7200},
    "cue": {"type": "point_at_object", "object": "bottle", "duration_s": 3}
  }
}
```

For one-off or daily delivery use `{"type":"once","after_s":1200}` or `{"type":"daily","time":"18:00"}`. Omit the cue for a reminder without pointing. The CLI stores up to 32 reminders in plaintext at `~/.behavior_controllers/<robot>/<profile>.reminders.json` with atomic replacement. On the laptop profile, the voice session sends reminder text to OpenAI for spoken delivery. The scheduler skips repeats during sleep and defers one-offs. After downtime it emits at most one overdue occurrence per reminder. Schedules advance before delivery. Delivery is best effort, with no alarm or replay guarantee.

Studio shows a notification and keeps the most recent 16 messages in memory. Voice receives a separate commentary item. Pointing is automatic, can displace idle motion and skips unavailable or ambiguous targets. Detection identifies the class of object, not its contents or owner.

## Verification

Run `python -m unittest discover -s tests` in each project environment. From the controller checkout run `uv run --inexact --with playwright python scripts/browser_smoke.py` to exercise the connected SDK preview and Studio with mocked hardware.

For a live check, use the two launch commands in the README and request a short nap. Verify the OS camera and microphone indicators turn off, the preview disappears, and controls are blocked. Wake and confirm fresh preview and audio. Try a one-minute reminder with one bottle, then with no bottle. Check that the spoken message still arrives when pointing is skipped.
