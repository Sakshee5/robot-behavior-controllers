# Getting started with Noodle

[All guides](../README.md#explore-the-docs) · [Install](#install-the-lamp-adapter) · [Detection model](#set-up-object-detection) · [Voice options](#choose-whether-to-use-voice) · [Launch](#start-noodle-and-the-controller) · [First demo](#try-the-music-and-nod-example)

The steps below run Noodle’s [laptop profile](../profiles/lamp_noodle/laptop.yaml) in **Behavior Studio**, the controller’s local dashboard. You’ll need [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/) with npm, a webcam and a speaker. Voice also requires a microphone and an OpenAI API key.

> **Microphone use** — The laptop profile starts a live voice session when Noodle is awake. Both `ready` and `serve` send continuous microphone audio to OpenAI, including during music and dances. Camera frames stay local. You can [run without voice](#run-without-voice) or use `check` to validate the profile without starting a conversation.

## Install the lamp adapter

The controller installs independently of any robot SDK. For Noodle, keep the two checkouts side by side. The PowerShell commands below assume the folders are named `robot_lamp_sdk` and `behavior_controllers`.

In [`robot_lamp_sdk`](https://github.com/Sakshee5/robot-lamp-sdk), install the simulator once.

```powershell
npm.cmd --prefix sim ci --ignore-scripts
```

In `behavior_controllers`, install the controller and the lamp adapter.

```powershell
uv sync --inexact
uv pip install -e ../robot_lamp_sdk
```

<details>
<summary>What if the controller can’t find the lamp adapter?</summary>

The launcher automatically loads the sole installed adapter. If several are installed, add `--adapter lamp` to the controller command. After an exact `uv sync`, reinstall the adapter or use `uv run --with-editable ../robot_lamp_sdk behaviors serve lamp_noodle/laptop` for a single run.

</details>

## Set up object detection

From `behavior_controllers`, download the [YOLO26s model](https://huggingface.co/onnx-community/yolo26s-ONNX/blob/main/onnx/model.onnx) once. Only the controller needs these weights. Git ignores local model files.

```powershell
New-Item -ItemType Directory -Force assets/models | Out-Null
$model = "assets/models/yolo26s.onnx"
Invoke-WebRequest "https://huggingface.co/onnx-community/yolo26s-ONNX/resolve/main/onnx/model.onnx" -OutFile $model
if ((Get-FileHash $model).Hash -ne "c72bc5ad4e7f7c87666a051d0f01fc02d084688c1ca78e825031827a0590efb1") {
    throw "Unexpected YOLO26s checksum. Verify the download before starting the controller."
}
```

If you already have the faster nano model, append `--model assets/models/yolo26n.onnx` to the controller command to use it instead.

## Choose whether to use voice

### Run with voice

For voice, create `.env` in the controller checkout and replace the placeholder with your OpenAI API key.

```dotenv
OPENAI_API_KEY=your_openai_api_key
```

The `behaviors` command reads `.env` from the directory where you run it. Git ignores this file. If your shell already sets `OPENAI_API_KEY`, that value takes precedence and you can skip the file. Restart the controller after editing it.

See [voice sessions and permissions](communication.md#voice-sessions-and-permissions) for what the controller sends and which actions voice can start.

### Run without voice

Keep the original laptop profiles available by making a [matching pair of profiles](behavior-contract.md#profiles) named `lamp_noodle/quiet`.

1. In the lamp SDK, copy [`adapter/profiles/lamp_noodle/laptop.yaml`](https://github.com/Sakshee5/robot-lamp-sdk/blob/main/adapter/profiles/lamp_noodle/laptop.yaml) to `quiet.yaml` in the same folder. Remove the `microphone` block to leave the microphone closed. Keep the speaker for music and dances.
2. In this repository, copy [`profiles/lamp_noodle/laptop.yaml`](../profiles/lamp_noodle/laptop.yaml) to `quiet.yaml` in the same folder. Remove `voice_session` from `behaviors` and remove both entries in `loans` where it is the lender.
3. Use `lamp_noodle/quiet` in both commands below. The detector still needs the model. Music and dances can claim the speaker directly.

## Start Noodle and the controller

Exit any interactive Noodle prompt to release the devices. Start the SDK in one terminal, wait for `READY`, then start the controller in a second terminal.

| Terminal | Command |
|---|---|
| robot_lamp_sdk | `uv run robot serve lamp_noodle/laptop` |
| behavior_controllers | `uv run behaviors serve lamp_noodle/laptop` |

The SDK owns the devices and serves the simulator. The controller puts the simulator and controls together in [Behavior Studio](http://127.0.0.1:8765/). When you’re done, press Ctrl+C in each terminal.

To check the profile without starting a conversation, run `uv run behaviors check lamp_noodle/laptop` in the controller terminal in place of `serve`. The SDK service must already be running. It opens its configured devices on startup. For a closed camera and microphone at startup, see [sleep mode](behavior-studio.md#naps-sleep-and-reminders).

## Try the music and nod example

1. Open [Behavior Studio](http://127.0.0.1:8765/) and select **Play music**.
2. Leave **Sway when free** checked and select **Play offline demo**. The tune lasts 16 seconds.
3. As soon as Noodle starts swaying, select **Acknowledge**. Watch the neck switch from swaying to nodding and back while the tune continues.
4. Open [**Behavior trace**](lifecycle.md#read-a-run-in-studio) to see what started each behavior, which resources it claimed and when.

Next, [explore Behavior Studio](behavior-studio.md), [follow a dance through the controller](lifecycle.md) or [send your first HTTP request](api.md#start-a-behavior).
