"""Choose at most one fresh, unambiguous target in configured priority order."""

from collections import Counter

from ..helpers.encounter import Encounter


class ObjectEncounters:
    def __init__(self, labels, dwell_s, absence_s):
        self.encounters = {label: Encounter(dwell_s, absence_s) for label in labels}

    def observe(self, scene, *, available=True, following=None):
        counts = Counter(t.box.label for t in scene.tracks if t.seen == scene.timestamp)
        selected = None
        for label, encounter in self.encounters.items():
            count = counts[label]
            # A manual follow already handled this encounter. Respect a subsequent stop.
            if label == following and count:
                encounter.latched = True
            if encounter.observe(scene.timestamp, count == 1, count > 0,
                                 allow_alert=available and selected is None):
                selected = label
        return selected
