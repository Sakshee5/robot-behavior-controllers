# Getting started with Noodle

[All guides](../README.md#explore-the-docs) · [Install](#install-the-lamp-adapter) · [Detection model](#set-up-object-detection) · [Voice options](#choose-whether-to-use-voice) · [Launch](#start-noodle-and-the-controller) · [Music and nodding](#try-the-music-and-nod-example)

The steps below run Noodle’s [laptop profile](../profiles/lamp_noodle/laptop.yaml) in **Behavior Studio**, the controller’s local dashboard. You’ll need [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/) with npm, a webcam and a speaker. Voice also requires a microphone and an OpenAI API key.

> **Microphone use** — The laptop profile starts a live voice session when Noodle is awake. Both `ready` and `serve` send continuous microphone audio to OpenAI, including during music and dances. Camera frames stay local. You can [run without voice](#run-without-voice) or use `check` to validate the profile without starting a conversation.

## Install the lamp adapter

The controller installs independently of any robot SDK. For Noodle, keep the two checkouts side by side. The PowerShell commands below assume the folders are named `robot_lamp_sdk` and `behavior_controllers`.

The lamp service and controller use separate Python environments. Both use the [shared protocol package](../behavior_adapter/). The service imports the lamp SDK. The controller requires no SDK installation. Neither process needs LeRobot.

In [`robot_lamp_sdk`](https://github.com/Sakshee5/robot-lamp-sdk), install the simulator once.

```powershell
npm.cmd --prefix sim ci --ignore-scripts
```

In `behavior_controllers`, install the controller. The lockfile includes the local `behavior_adapter` package.

```powershell
uv sync --locked
```

Run the lamp service from `robot_lamp_sdk`. The native `noodle` prompt and the `robot` service share `robot_lamp_sdk/.venv`. On first use, `uv` installs `behavior_adapter` from the neighboring controller checkout as an editable development dependency. Leave the controller in its own `behavior_controllers/.venv`. No activation is needed. If discovery fails, check that the service printed `READY`, the robot and profile names match and both terminals use the same robot service port.

To refresh the [offline lamp inventory](../profiles/lamp_noodle/laptop.manifest.json) after changing SDK capabilities, run this from `robot_lamp_sdk`.

```powershell
uv run robot check lamp_noodle/laptop --output ../behavior_controllers/profiles/lamp_noodle/laptop.manifest.json
```

## Set up object detection

From `behavior_controllers`, download [YOLO26s](https://huggingface.co/onnx-community/yolo26s-ONNX/blob/main/onnx/model.onnx) for CPU detection and [YuNet](https://huggingface.co/opencv/face_detection_yunet) for faces. Profiles that enable `detect_face` require YuNet. Git ignores local model files.

```powershell
New-Item -ItemType Directory -Force assets/models | Out-Null
$model = "assets/models/yolo26s.onnx"
Invoke-WebRequest "https://huggingface.co/onnx-community/yolo26s-ONNX/resolve/main/onnx/model.onnx" -OutFile $model
if ((Get-FileHash $model).Hash -ne "c72bc5ad4e7f7c87666a051d0f01fc02d084688c1ca78e825031827a0590efb1") {
    throw "Unexpected YOLO26s checksum. Verify the download before starting the controller."
}
$face = "assets/models/face_detection_yunet_2023mar.onnx"
Invoke-WebRequest "https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx" -OutFile $face
if ((Get-FileHash $face).Hash -ne "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4") {
    throw "Unexpected YuNet checksum."
}
```

### Optional NVIDIA acceleration on Windows x64

For a laptop with an NVIDIA GPU and a CUDA 12 compatible driver, install the CUDA libraries and [YOLO26x](https://huggingface.co/onnx-community/yolo26x-ONNX). The libraries take several GB of disk space. When upgrading an older Windows x64 checkout, remove the previous CPU-only runtime first with `uv pip uninstall onnxruntime`. Both packages write to the same Python module.

```powershell
uv sync --inexact --extra cuda --reinstall-package onnxruntime-gpu
$large = "assets/models/yolo26x.onnx"
Invoke-WebRequest "https://huggingface.co/onnx-community/yolo26x-ONNX/resolve/032eec52a570b81e5f9d66485b9322bd9b7f4053/onnx/model.onnx" -OutFile $large
if ((Get-FileHash $large).Hash -ne "73970a0227222a6e454b7b12f8453bd228183ebc688a62699e7ba57b3e105c42") {
    throw "Unexpected YOLO26x checksum."
}
```

The usual launch command prints the selected model and execution provider. Look for `yolo26x.onnx` and `CUDAExecutionProvider` after GPU warmup. Keep YOLO26s installed for CPU fallback. An explicit `--model` override keeps the selected weights even on CPU.

The controller preserves camera proportions with padding and accepts supported objects at 35% confidence for fixed cameras and 30% for the wrist camera. Starting an automatic follow requires a unique match at 50% or higher throughout the dwell period. YuNet runs on CPU and uses the eye and nose positions to filter out turned faces for greetings.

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
2. In this repository, copy [`profiles/lamp_noodle/laptop.yaml`](../profiles/lamp_noodle/laptop.yaml) to `quiet.yaml` in the same folder. Remove `voice_session_live` from `behaviors` and `settings`, its source entry from `delegations` and its lender entries from `loans`. Keep the scheduler delegation. Remove empty mappings.
3. Use `lamp_noodle/quiet` in both commands below. The detector still needs the model. Music and dances can claim the speaker directly.

## Start Noodle and the controller

Exit any interactive Noodle prompt to release the devices. Start the SDK in one terminal, wait for `READY`, then start the controller in a second terminal.

| Terminal | Command |
|---|---|
| `robot_lamp_sdk` | `uv run robot serve lamp_noodle/laptop` |
| `behavior_controllers` | `uv run behaviors serve lamp_noodle/laptop` |

The SDK owns the devices and serves the simulator. The controller puts the simulator and controls together in [Behavior Studio](http://127.0.0.1:8765/). [Explorer](http://127.0.0.1:8765/explorer) shows the full profile. Press Ctrl+C in the controller terminal first, then in the lamp terminal.

To check the profile without starting a conversation, run `uv run behaviors check lamp_noodle/laptop` in the controller terminal in place of `serve`. The SDK service must already be running. It opens its configured devices on startup. For a closed camera and microphone at startup, see [sleep mode](behavior-studio.md#naps-sleep-and-reminders).

## Try the music and nod example

1. Open [Behavior Studio](http://127.0.0.1:8765/) and select **Play music**.
2. [Connect Spotify Premium](behavior-studio.md#connect-spotify), enter a song title and select **Search Spotify**. Leave **Sway when free** checked and choose a recording. This requires an internet connection.
3. As soon as Noodle starts swaying, select **Acknowledge**. Watch the neck switch from swaying to nodding and back while the song continues.
4. Open [**Behavior trace**](lifecycle.md#read-a-run-in-studio) to see what started each behavior, which resources it claimed and when.

Next, [explore Behavior Studio](behavior-studio.md), [follow a dance through the controller](lifecycle.md) or [send your first HTTP request](api.md#start-a-behavior).
