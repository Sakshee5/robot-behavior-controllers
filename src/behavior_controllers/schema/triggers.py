"""Activation sources. Each event payload is the receiving run's argument object."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Trigger:
    kind: str
    event: str = ""
    source: str = ""
    interval_s: float | None = None
    arguments: dict = field(default_factory=dict)


LAUNCH = Trigger("launch")
EXPLICIT = Trigger("explicit")
SCHEDULED = Trigger("scheduled")
CHILD = Trigger("child")


def on_event(event, *, source=""):
    return Trigger("event", event=event, source=source)


def periodic(interval_s, arguments=None):
    return Trigger("periodic", interval_s=interval_s, arguments={} if arguments is None else arguments)
