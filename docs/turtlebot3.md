# TurtleBot3 in Behavior Studio

The [navigation profile](../profiles/turtlebot3/navigation.yaml) enables one explicit behavior. The [TurtleBot adapter](https://github.com/Sakshee5/turtle-bot-adapter) runs Nav2's Jazzy loopback simulation and supplies a live map. The simulator uses idealized motion. This demo requires no hardware or RViz.

## Start in Ubuntu 24.04 or WSL 2

Keep the adapter checkout named `turtlebot_adapter` next to `behavior_controllers`. Install ROS 2 Jazzy and the dependencies listed in the adapter README. From the controller checkout run

```bash
bash ../turtlebot_adapter/loopback.sh
```

The launcher uses a separate Linux environment in the user cache. It initializes the robot at (−2, −0.5) facing +X. Open [Behavior Studio](http://127.0.0.1:8765/) once the controller prints its URL.

1. Open the behaviors sidebar and choose **Navigate to**. Leave X at −1, Y at −0.5 and yaw at 0 for the first trip.
2. Select **Run behavior**. The mint arrow marks the robot. The blue ring marks the goal. The route comes from Nav2. The trace shows the exclusive write claim on `base.motion`.
3. Click a free point on the map to read coordinates. Enter them in **Navigate to** for another trip. Map clicks only measure coordinates. Yaw is in radians counterclockwise from +X.
4. Try a farther goal such as (1.5, 1.5) and press **Stop** in the active trace. Wait for **Cancelled** before starting another trip. Stop the launcher with Ctrl+C.

Nav2 decides when the goal is within tolerance. A successful run can end slightly short of the requested coordinates. The behavior times out after five minutes. Each run owns one goal and the profile rejects overlapping starts.

## Start the companion

Stop any previous demo. The [companion profile](../profiles/turtlebot3/companion.yaml) uses the same simulation with the default PulseAudio devices. In WSL, check that WSLg can use the Windows microphone and speaker. Set `OPENAI_API_KEY` in the controller's `.env` or the shell environment.

**Live audio starts on launch.** The voice session sends microphone audio to OpenAI while active, including during music. API charges may apply. Ctrl+C in the launcher stops the session. Closing the browser leaves it running. For silent navigation, omit `companion`.

```bash
bash ../turtlebot_adapter/loopback.sh companion
```

Open [Studio](http://127.0.0.1:8765/). Look for **Voice session** and **Scheduler** running.

1. Choose **Play music** and **Play offline demo**. The tune is local. Voice keeps the microphone and lends the speaker to music. Use **Stop** in Studio to end a Studio run early. To test voice control, say “Play the offline music demo” and then “Stop the music.” Voice can stop music it started in that conversation.
2. Try “Remind me in two minutes to stretch” and “What reminders do I have?” You can also create, list and cancel reminders in Studio. A reminder due during music appears in Studio and waits for the speaker before the voice session can announce it.
3. Run **Navigate to** during playback. Motion uses a separate resource. Raw map coordinates are available through Studio and the controller API. Voice uses saved names.

## Teach a place and take a trip

Use **Navigate to** in Studio to move the simulated robot to an open point. Wait for completion, then say “Remember this spot as my desk.” The companion saves the robot's observed position and heading. You can also use **Remember place** in Studio. Teaching requires a fresh, stationary robot and no active drive. If a different location already uses that name, confirm replacement before overwriting it.

| Try saying | What to expect |
| --- | --- |
| “What places do you know?” | **List places** shows names on this map. Choose a name to drive there from Studio. |
| “Where are you?” | **Where am I** locates the robot. It reports the nearest saved name as the current location within 35 cm. |
| “Go home. Then go to my desk.” | Home starts at the verified loopback spawn on this map. A named trip finishes after Nav2 succeeds and the robot stops near the target. |
| “Go back to your previous spot.” | Return to the last successful named trip's departure. History resets on restart or map change. Patrol legs and raw coordinates do not update it. |
| “Visit my desk and home in order.” | The controller checks the whole route before moving. Enter one name per line in Studio. |
| “Patrol home and my desk twice.” | This runs two rounds. Leave **Rounds** blank in Studio to patrol until cancelled. Dwell time defaults to two seconds per stop. |
| “Go to my desk and say ‘Dinner is ready’.” | Delivery pauses patrol, drives to the named place and plays the message once. Patrol resumes at the pending waypoint when the base is released. |
| “Cancel patrol.” | Voice can cancel its own patrol while music or a delivery continues. |
| “Stop moving.” | The voice planner chooses individual trips to cancel. Use **Stop** in Studio for trips started there or before a voice reconnection. |

**Delivery** uses local eSpeak NG on the controller host. Install `espeak-ng` in Ubuntu if absent. Speech plays through the system speaker at the simulated destination. Success confirms playback only. Music continues on the drive, pauses for the announcement and resumes from the last frame the adapter reported playing. Voice retains microphone access throughout. If the current speaker owner cannot lend it, delivery fails immediately at arrival.

**Patrol** lends the base to other requested trips, including raw coordinates and returns home. It resumes automatically on release, including after a cancelled detour. To stay at the destination, stop patrol. Cancelling a suspended patrol leaves the detour running.

**Arrival tolerance** is 30 cm in the companion's Nav2 demo. The controller checks for a stationary observation within 35 cm. Choose clearly separated locations, ideally at least a metre apart. Nearby destinations may already be inside the goal tolerance.

**Storage** lives under `~/.behavior_controllers/turtlebot3/places/` in Ubuntu. Each map has its own file. Changes to map cells or geometry produce a new identity. The simulator starts at its initial pose after restart and retains saved locations for the same map.

## Integration

The [behavior declaration](../src/behavior_controllers/behaviors/navigate_to/behavior.py) forwards the adapter's `map-pose2d.v1` form through `SDKCapabilityHandler`. A successful operation returns `empty.v1`. The adapter translates between the shared operation lifecycle and the ROS action. Only the adapter imports ROS packages.

To inspect the profile without ROS or a running simulator, run from this checkout

```bash
uv run behaviors export turtlebot3/navigation --manifest profiles/turtlebot3/navigation.manifest.json
uv run behaviors export turtlebot3/companion --manifest profiles/turtlebot3/companion.manifest.json
```
