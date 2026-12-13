"""Activation sources. Each event payload is the receiving run's argument object."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Trigger:
    kind: str
    event: str = ""
    source: str = ""


LAUNCH = Trigger("launch")
EXPLICIT = Trigger("explicit")
SCHEDULED = Trigger("scheduled")
CHILD = Trigger("child")


def on_event(event, *, source=""):
    return Trigger("event", event=event, source=source)
