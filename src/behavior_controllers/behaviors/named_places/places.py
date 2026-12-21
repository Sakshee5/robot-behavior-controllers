"""Resolve saved names against the current map and pose supplied by the adapter."""

import json
import math
import unicodedata
from copy import deepcopy
from hashlib import sha256

from behavior_adapter.schemas.validation import validate_payload

from ...runtime.handler import BehaviorHandler
from ...schema.lifecycle import BehaviorFailure


def form(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


NAME = {"type": "string", "minLength": 1, "maxLength": 64, "pattern": r"\S"}
NUMBER = {"type": "number"}
POSE = form(x=NUMBER, y=NUMBER, yaw=NUMBER)
PLACE = form(name=NAME, pose=POSE)
HOME = form(map_id={"type": "string", "minLength": 1}, **POSE["properties"])
SAVED = form(places={"type": "array", "items": PLACE, "maxItems": 128})
OBSERVATION = form(**POSE["properties"], stationary={"type": "boolean"}, epoch={"type": "integer"},
                   valid={"const": True}, frame={"const": "map"}, map_id={"type": "string", "minLength": 1})


def display(name):
    return " ".join(unicodedata.normalize("NFC", name).split())


def key(name):
    return display(name).casefold()


def distance(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


class NamedPlaces(BehaviorHandler):
    def start(self):
        self.output = PlaceDirectory(self.ctx.runtime.data_dir, self.configuration,
                                     lambda: self.ctx.latest("base.pose"), self.ctx.clock)


class PlaceDirectory:
    """Map-scoped service. Consumers only need poses, destinations and saved names."""

    def __init__(self, root, configuration, latest, clock):
        self._root = root
        self._configuration = configuration
        self._latest = latest
        self._clock = clock
        self._map_id = self._epoch = None
        self._tables = {}

    def _select_map(self, map_id):
        if map_id in self._tables:
            return self._tables[map_id]
        root = self._root
        path = root / "places" / (sha256(map_id.encode()).hexdigest() + ".json") if root else None
        table = {}
        home = self._configuration["home"]
        if home and home["map_id"] == map_id:
            table["home"] = {"name": "home", "pose": {k: home[k] for k in POSE["properties"]}}
        if path and path.exists():
            data = validate_payload(SAVED, json.loads(path.read_text(encoding="utf8")))
            for item in data["places"]:
                table[key(item["name"])] = item
        self._tables[map_id] = (table, path)
        return table, path

    def observe(self, *, names_only=False):
        stamp, data = self._latest()
        if not isinstance(data, dict) or not isinstance(data.get("map_id"), str) or not data["map_id"]:
            raise BehaviorFailure("map_unavailable")
        identity = data["map_id"], data.get("epoch")
        if identity != (self._map_id, self._epoch):
            self._table, self._path = self._select_map(identity[0])
            self._map_id, self._epoch = identity
        if names_only:
            return
        if data.get("valid") is not True or not 0 <= self._clock() - stamp <= self._configuration["max_age_s"]:
            raise BehaviorFailure("localization_unavailable", "Wait for a fresh map pose.")
        validate_payload(OBSERVATION, data)
        return {k: data[k] for k in POSE["properties"]}, data["stationary"]

    @property
    def identity(self):
        return self._map_id, self._epoch

    def near(self, pose, target):
        return distance(pose, target) <= self._configuration["at_m"]

    def names(self):
        self.observe(names_only=True)
        return [self._table[k]["name"] for k in sorted(self._table)]

    def locate(self):
        pose, stationary = self.observe()
        closest = min(self._table.values(), key=lambda item: distance(item["pose"], pose), default=None)
        result = {"pose": pose, "stationary": stationary, "at": False}
        if closest:
            result.update(nearest=closest["name"], distance_m=distance(closest["pose"], pose),
                          at=self.near(pose, closest["pose"]))
        return result

    def lookup(self, name):
        if key(name) not in self._table:
            raise BehaviorFailure("unknown_place", f"Unknown place: {display(name)}")
        return deepcopy(self._table[key(name)])

    def remember(self, name, replace=False):
        pose, stationary = self.observe()
        if not stationary:
            raise BehaviorFailure("base_moving", "Stop before saving a location.")
        old = self._table.get(key(name))
        if old and not replace:
            if old["pose"] == pose:
                return deepcopy(old)
            raise BehaviorFailure("replacement_required", "Confirm before replacing " + old["name"])
        item = {"name": display(name), "pose": pose}
        updated = {**self._table, key(name): item}
        data = validate_payload(SAVED, {"places": list(updated.values())})
        if self._path:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temp = self._path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, allow_nan=False), encoding="utf8")
            temp.replace(self._path)
        self._table[key(name)] = deepcopy(item)
        return item


class PlaceCommand(BehaviorHandler):
    def prepare(self, arguments):
        self.places = self.ctx.output("named_places")
        self.arguments = arguments


class Remember(PlaceCommand):
    def can_teach(self):
        return self.ctx.outputs_free() and self.places.observe()[1]

    def poll(self):
        return self.places.remember(**self.arguments)


class ListPlaces(PlaceCommand):
    def poll(self):
        return {"names": self.places.names()}


class Locate(PlaceCommand):
    def poll(self):
        return self.places.locate()
