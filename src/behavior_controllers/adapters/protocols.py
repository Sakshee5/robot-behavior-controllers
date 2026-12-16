"""Controller-side structural interface. SDKs do not import the controller."""

from contextlib import AbstractContextManager
from typing import Protocol


class Operation(Protocol):
    def poll(self) -> dict: ...

    def cancel(self) -> None:
        """Return once this handle has relinquished its outputs, or raise. Safe to repeat."""
        ...


class Session(Protocol):
    def latest(self, stream: str) -> tuple[float, object]: ...
    def start(self, name: str, arguments: dict) -> Operation: ...


class RestSession(Session, Protocol):
    def adopt_rest(self) -> bool: ...
    def set_rest(self, enabled: bool) -> None: ...


class OrderedSession(Session, Protocol):
    def read_since(self, stream: str, cursor: int | None) -> tuple[int, tuple]: ...


class StreamingOperation(Operation, Protocol):
    def append(self, samples) -> None: ...
    def flush(self) -> None: ...


class DrainableOperation(StreamingOperation, Protocol):
    def finish(self) -> None:
        """Seal input and report completion through poll() after the device drains."""
        ...


class Provider(Protocol):
    def describe(self) -> dict: ...
    def open(self) -> AbstractContextManager[Session]: ...
