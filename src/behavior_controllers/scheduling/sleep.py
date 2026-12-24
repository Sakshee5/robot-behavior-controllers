"""Daily window in the machine's local time. Inactivity uses elapsed time."""
import re
from dataclasses import dataclass
from datetime import datetime

HH_MM = r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$"


@dataclass(frozen=True)
class SleepWindow:
    enabled: bool = False
    start: str = "23:00"
    end: str = "07:00"
    inactivity_timeout_s: int = 600

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or data.keys() - cls.__dataclass_fields__.keys():
            raise ValueError("Invalid sleep settings")
        window = cls(**data)
        if (type(window.enabled) is not bool or window.start == window.end
                or type(window.inactivity_timeout_s) is not int or window.inactivity_timeout_s < 1
                or any(not isinstance(x, str) or not re.fullmatch(HH_MM, x) for x in (window.start, window.end))):
            raise ValueError("Expected distinct local HH:MM sleep times and positive inactivity_timeout_s")
        return window

    def contains(self, timestamp):
        now = datetime.fromtimestamp(timestamp).strftime("%H:%M")
        return self.enabled and (self.start <= now < self.end if self.start < self.end
                                 else now >= self.start or now < self.end)


class SleepPolicy:
    def __init__(self, window, clock, wall_clock):
        self.window = window
        self.clock = clock
        self.wall_clock = wall_clock
        self.last_activity = float("-inf")
        self._idle_deadline = None

    def in_window(self):
        return self.window.contains(self.wall_clock())

    def activity(self):
        self.last_activity = self.clock()
        # Activity before bedtime counts toward the same timeout as a manual wake.
        if self.window.enabled:
            self._idle_deadline = self.clock() + self.window.inactivity_timeout_s

    def begin_rest(self):
        # A nap that crosses bedtime should stay asleep even after a recent request.
        self._idle_deadline = None

    def idle(self):
        return self._idle_deadline is None or self.clock() >= self._idle_deadline

    @property
    def override_until(self):
        return self._idle_deadline if self.in_window() and not self.idle() else None

    def due(self):
        return self.in_window() and self.idle()
