# behavior_adapter

This Python package contains the loopback client, server, [provider interfaces](src/behavior_adapter/protocols.py), binary framing and offline manifest helpers. It uses NumPy for binary samples and jsonschema for JSON payloads. The controller and the SDK services install it independently.

From the controller repository, `uv sync --locked` includes this package. The lamp and SO-101 SDKs each use their own SDK-root environment and declare the local package in the `dev` group. Their adapters share those environments. In another virtual environment, install just this directory with `uv pip install -e ../behavior_controllers/behavior_adapter`. A standalone distribution can be built with `uv build --wheel behavior_adapter`.

## Serve a deployment

An SDK adapter creates providers with `describe()` and `open()`. The latter returns a context manager for a session. For example, given a list of providers in the SDK process, the following exports their inventory and serves it on loopback.

```python
from behavior_adapter import RobotServer, write_manifest

write_manifest("office.manifest.json", "cart", "office", providers)
with RobotServer("cart", providers, port=8764, config="office") as host:
    host.serve_forever()
```

The controller calls `connect("cart", 8764, config="office")` to discover those providers. Each open connection owns one provider session and its operation handles. Closing the connection cancels outstanding handles, exits the SDK session and releases its devices according to that SDK's policy. An SDK with shared devices can pass an `open_session(provider)` context manager factory to the server.

## Shared payload schemas

The controller and SDK adapters import [`behavior_adapter.schemas`](src/behavior_adapter/schemas/). Use its constants for built-in inputs and outputs. The manifest carries a versioned ID for each. The provider supplies the resource claims.

```python
from behavior_adapter import schemas

look_at = {
    "input": schemas.IMAGE_POINT,
    "output": schemas.PLAYBACK,
    "claims": {"mast.pan": "write"},
}
form = schemas.parameters(look_at)
schemas.validate_arguments(look_at["input"], {"x": 0.5, "y": 0.25, "aspect": 1.5})
```

`schemas.parameters(operation)` returns a fresh JSON Schema for a built-in input or a copy of the provider's custom `parameters`. An operation cannot redefine a built-in input. Use a new ID for incompatible fields or units. SDKs own device-specific extensions and native conversions.

The service checks built-in arguments before starting an operation, validates streamed camera and audio arrays, and checks playback and snapshot results. It also checks frame counts for drainable speaker streams. A provider remains responsible for validating its extension payloads.

## Offline manifests

The [shared validator](src/behavior_adapter/manifest.py) checks the robot ID, manifest version, provider and route names, schema IDs and resource claims before the server starts or the SDK exports a file. `write_manifest(None, "cart", "office", providers)` prints the same JSON that a path would save. Both SDKs use it for `robot check`.

The controller can use `load_manifest(path, "cart", "office")` for offline checks and exports. These providers support discovery only. Running a behavior requires a live session.

## Protocol v1

Requests identify the protocol version, robot, configuration and action. The handshake uses `describe` then `open` with a provider name. Sessions support `latest`, `read_since`, `start`, `poll`, `cancel`, streaming audio controls, provider-scoped rest and `close`. The [wire codec](src/behavior_adapter/wire.py) sends JSON headers followed by bounded contiguous arrays.

The client waits up to 20 seconds for `open`, `set_rest` and `close`. A provider that needs extra time to park can declare `close_timeout_s` in its manifest (an integer from 20 to 120). This changes only that provider's `close` request. Ordinary requests keep their three-second timeout.

The `latest` reply includes the sample's monotonic `timestamp` and the adapter's `server_time` immediately after the read. When the clocks have different origins, as on Windows and WSL, the client subtracts the sample age from the local request start time. This includes transport delay in freshness checks. Older adapters that omit `server_time` require a shared monotonic clock.

An operation can advertise `retargetable: true` to accept `handle.retarget(arguments)` while running. The server validates each update against the same input schema and routes it to the active handle in the owning session. Polling, cancellation and output claims stay with that handle.

For retargetable wrist `look_at`, the optional `poll_hz` hint requests a steady controller polling rate (an integer from 10 to 100 Hz) independent of camera updates. Each motor step still requires an explicit poll.

A provider that is reconnecting a stream can raise `BlockingIOError` from `latest`. The server marks that error as retryable and the client raises the same exception without closing the connection. Consumers can retry on their next sample interval. Other provider errors retain their usual failure handling.

Services listen only on 127.0.0.1. Local clients are trusted. A transport disconnect triggers cancellation, but a local driver remains responsible for physical stopping and any independent watchdog. For motions where polling issues commands, set `background_poll = False` on the SDK session so idle clients cannot advance them.

For setup, see the [adapter contract](../docs/adapter-v1.md) and [offline Explorer](../docs/lifecycle.md#offline-explorer).
