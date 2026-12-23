# Contributing to Behavior Controllers

New to the project? [Run the music and nod example](docs/getting-started.md) or [browse the guides](README.md#explore-the-docs).

## Where to extend it

- [Add a behavior](docs/adding-a-behavior.md) and register it in the catalog.
- [Serve an adapter](docs/adapter-v1.md#serving-an-adapter) that implements the [provider protocols](behavior_adapter/src/behavior_adapter/protocols.py).
- [Read the contract](docs/behavior-contract.md) before changing arbitration or execution. Successful cancellation returns `CANCELLED`. A run in `FINALIZING` can still own resources.

## Verification

Run the controller and shared protocol tests independently. The last two commands add SDK fixtures for integration tests only.

```powershell
uv run --isolated --locked python -m unittest discover -s tests -v
uv run --no-project --isolated --python 3.12 --with-editable ./behavior_adapter python -m unittest discover -s behavior_adapter/tests
uv run --isolated --locked --with-editable ../robot_lamp_sdk --with-editable ../lerobot/so101_sdk python -m unittest discover -s tests
uv run --isolated --with-editable ../robot_lamp_sdk --with playwright python scripts/browser_smoke.py
```

The browser test uses installed Chrome, temporary loopback servers and mock devices. Stop any other `lamp_noodle` controller first. Neither suite needs physical hardware.

The [music tests](tests/test_music.py) use mocked catalog responses and a loopback Soloist WebSocket simulator. The [receiver tests](tests/test_music_receiver.py) verify automatic startup, reuse and shutdown without running a real Spotify process. The browser test covers search cancellation, selecting between recordings with the same title and interrupting sway during playback. Check audible output and microphone echo separately on the target hardware.

For a new adapter, run the [adapter conformance tests](docs/adapter-v1.md#adding-another-provider). After changing behaviors, profiles or Explorer, [refresh the offline Explorer for each affected profile](docs/lifecycle.md#offline-explorer).
