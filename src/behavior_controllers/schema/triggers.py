"""Start permissions and event selectors for active listeners."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Trigger:
    kind: str
    event: str = ""
    source: str = ""


LAUNCH = Trigger("launch")
EXPLICIT = Trigger("explicit")
VOLUNTEERED = Trigger("volunteered")
CHILD = Trigger("child")


def on_event(event, *, source=""):
    return Trigger("event", event=event, source=source)
