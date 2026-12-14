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
        self.override_until = None

    def in_window(self):
        return self.window.contains(self.wall_clock())

    def wake(self):
        self.override_until = self.clock() + self.window.inactivity_timeout_s if self.in_window() else None

    def activity(self):
        if self.override_until is not None:
            self.wake()

    def due(self):
        if not self.in_window():
            self.override_until = None
            return False
        return self.override_until is None or self.clock() >= self.override_until
