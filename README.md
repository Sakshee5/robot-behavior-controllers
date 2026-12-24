# Behavior controllers

Noodle, a robot desk lamp, is playing a song and swaying along. You ask it to nod. Both actions need the same neck, but only one needs the speaker. **What should pause?**

A humanoid walking down the hall to the elevator. It spots you. It waves at you with its free arms without breaking stride. Does the wave affect navigation? It shouldn't.

The hardware tells us what the robot *can* do at once. How do we decide what it *should* do without hardcoding every possible interaction into every behavior?

**Behavior Controllers** is a Python architecture for coordinating tasks on a robot. Each **behavior** declares what can trigger it and which **resources** it needs, such as motors, cameras or speakers. The controller uses those requirements and the robot’s [coordination rules](docs/behavior-contract.md#profiles) to decide what can run together, what has to wait and when one behavior can take over.

For Noodle, the speaker is essential to playing music. Swaying is optional. So the sway pauses, Noodle nods three times, and the sway resumes. The song plays straight through.

That’s what makes it possible to add a gesture without changing the music player, or let a robot wave at someone without teaching its navigation code how to greet people.

**Every behavior follows the same rules for starting, running, sharing resources and exiting.** The declaration says what a behavior needs. The handler or child steps do the work. The profile says how behaviors may interact. The controller enforces those rules, whatever robot is connected.

Start with the [behavior template](template/) and the [handler contract](docs/behavior-contract.md#handler-contract) to add a task.

[Quick start](#run-coordinated-behaviors) · [How it works](#how-behaviors-share-a-robot) · [Connect another robot](#how-another-robot-fits-in) · [Explore the docs](#explore-the-docs)

## Try TurtleBot3 in Behavior Studio

[Drive a simulated TurtleBot3](docs/turtlebot3.md) with ROS 2 Nav2 and a live map. The companion includes voice, music and reminders. Launching it streams microphone audio to OpenAI. [Teach saved locations](docs/turtlebot3.md#teach-a-place-and-take-a-trip) by voice, send the robot on patrol or ask it to say something when it reaches a saved place.

## Try Microduck in Behavior Studio

[Walk a simulated Microduck](docs/microduck.md) with Pollen's pretrained policies. Watch the duck in the native MuJoCo window while you run **Cheer** and **Happy hop** from Studio. The [voice service](docs/microduck.md#talk-to-microduck) starts automatically and requires laptop audio and an OpenAI API key.

[Microduck Companion](docs/microduck.md#autonomy-in-studio) can choose to seek a ball, play soccer, wander, express curiosity or rest. Open **Decision details** in Studio to inspect its drives, human stops, cooldowns and recent choices.

## Try the SO-101 arm

[Run manual gestures on a physical SO-101 follower](docs/so101.md#physical-follower) from Studio or the HTTP API. The [wrist camera profile](docs/so101.md#wrist-camera-on-the-physical-follower) adds automatic face greetings, object following and on-demand pointing. The [simulator](docs/so101.md) uses the same face detection, greetings, object tracking and voice behaviors as Noodle.

## Meet Noodle

The controller also supports **[Noodle](https://github.com/Sakshee5/robot-lamp-sdk)**. The lamp moves and lights up in a 3D simulator. It sees, listens and plays sound through your computer’s webcam, microphone and speaker.

<p align="center">
  <a href="https://github.com/Sakshee5/robot-lamp-sdk">
    <img src="docs/noodle.png" width="360" alt="Noodle, a white desk lamp with a jointed neck, shining a warm pool of light onto the simulated desk">
  </a>
</p>

To try a single gesture, run `uv run noodle` in the [lamp SDK](https://github.com/Sakshee5/robot-lamp-sdk#quick-start). To see Noodle coordinate several tasks, [run the controller](#run-coordinated-behaviors).

## How behaviors share a robot

[Play music](src/behavior_controllers/behaviors/play_music/behavior.py) asks for the speaker and uses the neck motors whenever they’re free. [Acknowledge](src/behavior_controllers/behaviors/acknowledge/behavior.py) needs the motors to nod. Here’s how the controller divides the work.

| Resource | Before the nods | While Noodle nods | After the nods |
| --- | --- | --- | --- |
| Speaker | Play music | Play music | Play music |
| Neck motors | Play music · sway | **Acknowledge · nod** | Play music · sway |

Multiple behaviors can read the same input. Noodle’s face and object detectors both watch the camera. Each output, though, has one writer at a time. The [controller profile](profiles/lamp_noodle/laptop.yaml) selects the behaviors and sets rules for [resource loans and interruptions](docs/lifecycle.md#concurrency-and-resource-policy).

## How another robot fits in

To run existing behaviors on a third robot, start its adapter service and add a [controller profile](docs/adapter-v1.md#serving-an-adapter) with enabled behaviors and coordination rules. The controller derives resolved rules from that profile and the adapter’s claims.

The controller works with operations like `nod` and streams like `camera.rgb`. An **adapter** describes what a robot offers, including the resources each operation uses, and translates requests into calls to that robot’s SDK.

```mermaid
flowchart LR
    music([Play music]) --> controller[Behavior controller]
    nod([Acknowledge]) --> controller
    controller --> client[behavior_adapter client]
    client --> lamp[Lamp service] --> noodle[Noodle SDK]
    client --> arm[SO-101 service] --> sim[SO-101 SDK]
    client -.-> other[Your adapter] -.-> sdk["Your robot’s SDK"]
```

The controller and each SDK service run in separate Python environments. The [behavior_adapter package](behavior_adapter/) in this repository supplies the loopback client, server and manifest format. An SDK can use its own dependencies, including ROS or LeRobot, without installing them in the controller.

For example, the SO-101 snaps its gripper and Noodle nods with its shade. Both adapters expose `nod` and reuse **Acknowledge** unchanged. The behavior decides how many times to repeat the gesture. Each SDK decides how to move its own hardware.

## Run coordinated behaviors

Follow the one-time setup for [Noodle](docs/getting-started.md) or [SO-101](docs/so101.md). Keep the controller and SDK checkouts side by side. Each SDK and its adapter share one `.venv` at the SDK root. The controller uses its own `.venv` at the controller checkout root. `uv run` sets up the selected environment automatically.

> Both laptop profiles stream microphone audio to OpenAI while awake. Camera frames stay local. Noodle can also [run without voice](docs/getting-started.md#run-without-voice).

Pick one robot at a time. In **terminal 1**, open the indicated folder and start the SDK. Wait for `READY`. In **terminal 2**, run the matching command from `behavior_controllers`.

| Robot | Terminal 1 folder | Terminal 1 command | Terminal 2 command |
| --- | --- | --- | --- |
| Noodle | `robot_lamp_sdk` | `uv run robot serve lamp_noodle/laptop` | `uv run behaviors serve lamp_noodle/laptop` |
| SO-101 | `lerobot/so101_sdk` | `uv run robot serve so101/laptop` | `uv run behaviors serve so101/laptop` |

The `music_session` launch service starts or reuses [Spotify Soloist](docs/behavior-studio.md#connect-spotify) automatically after one-time setup.

Open [Behavior Studio](http://127.0.0.1:8765/) or [Explorer](http://127.0.0.1:8765/explorer). If you chose Noodle's quiet profile, use `lamp_noodle/quiet` in both commands.

[Connect Spotify Premium](docs/behavior-studio.md#connect-spotify), then choose **Play music**, search Spotify for a song and select a recording with **Sway when free** checked. While Noodle sways, press **Acknowledge**. Noodle nods three times and resumes swaying while the song continues. Open [Behavior trace](docs/lifecycle.md#read-a-run-in-studio) to see which behavior held each resource.

Press Ctrl+C in the controller terminal first, then in the SDK terminal.

## Explore the docs

| I want to… | Start here |
| --- | --- |
| Try tracking, music, voice or reminders | [Behavior Studio](docs/behavior-studio.md) |
| Follow a dance from Play to Stop | [The lifecycle of a behavior](docs/lifecycle.md) |
| Compare required resources, optional effects and loans | [Reading a resolved behavior](docs/behavior-contract.md#reading-a-resolved-behavior) |
| Configure a robot or change who gets control | [Profiles and resource ownership](docs/behavior-contract.md#profiles) |
| Run a behavior from my own program | [HTTP API](docs/api.md) |
| Write a behavior and decide what triggers it | [Adding a behavior](docs/adding-a-behavior.md) |
| Connect a different robot | [How communication works](docs/communication.md) and the [adapter contract](docs/adapter-v1.md) |
| Run tests or contribute | [Contributing](CONTRIBUTING.md) |
| Understand why this project started with a lamp | [Project vision](docs/project-vision.md) |
