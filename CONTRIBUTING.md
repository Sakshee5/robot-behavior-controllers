# Contributing to Behavior Controllers

New to the project? [Run the music and nod example](docs/getting-started.md) or [browse the guides](README.md#explore-the-docs).

## Where to extend it

- [Add a behavior](docs/adding-a-behavior.md) and register it in the catalog.
- [Register an adapter](docs/adapter-v1.md#registering-an-adapter) that implements the [provider protocols](src/behavior_controllers/adapters/protocols.py).
- [Read the contract](docs/behavior-contract.md) before changing arbitration or execution. Successful cancellation returns `CANCELLED`. A run in `FINALIZING` can still own resources.

## Verification

Run these commands from the controller checkout. The deployment tests run without the lamp SDK. [Install the lamp adapter](docs/getting-started.md#install-the-lamp-adapter) to include the runtime integration tests and run the browser test.

```powershell
uv run --inexact python -m unittest discover -s tests -v
uv run --inexact --with playwright python scripts/browser_smoke.py
```

The browser test uses installed Chrome, temporary loopback servers and mock devices. Stop any other `lamp_noodle` controller first. Neither suite needs physical hardware.

The [music tests](tests/test_music.py) use generated MP3 audio and mocked Audius responses. The browser test covers search cancellation, selecting between recordings with the same title and interrupting sway during the demo. Check audible output and microphone echo separately on the target hardware.

For a new adapter, run the [adapter conformance tests](docs/adapter-v1.md#adding-another-provider). After changing behaviors, profiles or Explorer, [refresh the offline Explorer for each affected profile](docs/lifecycle.md#offline-explorer).
