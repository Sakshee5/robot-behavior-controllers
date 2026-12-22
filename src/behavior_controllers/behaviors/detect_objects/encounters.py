"""Choose at most one fresh, unambiguous target in configured priority order."""

from collections import defaultdict

from ..helpers.encounter import Encounter


class ObjectEncounters:
    def __init__(self, labels, dwell_s, absence_s):
        self.encounters = {label: Encounter(dwell_s, absence_s) for label in labels}

    def observe(self, scene, *, available=True, following=None, since=float("-inf")):
        visible = defaultdict(list)
        for track in scene.tracks:
            if track.seen == scene.timestamp:
                visible[track.box.label].append(track.box)
        selected = None
        for label, encounter in self.encounters.items():
            matches = visible[label]
            # A manual follow already handled this encounter. Respect a subsequent stop.
            if label == following and matches:
                encounter.latched = True
            # A weaker detection can maintain a track but must not start motion on its own.
            qualifies = len(matches) == 1 and matches[0].confidence >= .5
            if encounter.observe(scene.timestamp, qualifies, bool(matches),
                                 since=since, allow_alert=available and selected is None):
                selected = label
        return selected
