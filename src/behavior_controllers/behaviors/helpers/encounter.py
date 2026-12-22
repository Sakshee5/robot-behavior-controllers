"""Debounce a detection and rearm only after observed absence."""


class Encounter:
    max_sample_gap_s = 1.0

    def __init__(self, dwell_s=0.5, absence_s=3.0):
        self.dwell_s = dwell_s
        self.absence_s = absence_s
        self.last_sample = None
        self.qualifying_since = None
        self.absent_since = None
        self.latched = False

    def observe(self, timestamp, qualifies, present, *, allow_alert=True, since=float("-inf")):
        if timestamp < since:
            return False
        if self.last_sample is not None:
            if timestamp <= self.last_sample:
                return False
            if self.last_sample < since or timestamp - self.last_sample > self.max_sample_gap_s:
                # Missing camera time is evidence of neither presence nor departure.
                self.qualifying_since = self.absent_since = None
        self.last_sample = timestamp
        if qualifies or present:
            self.absent_since = None
        elif self.absent_since is None:
            self.absent_since = timestamp
        elif timestamp - self.absent_since >= self.absence_s:
            self.latched = False
        if not qualifies:
            self.qualifying_since = None
            return False
        if self.qualifying_since is None:
            self.qualifying_since = timestamp
        if not allow_alert or self.latched or timestamp - self.qualifying_since < self.dwell_s:
            return False
        self.latched = True
        return True
