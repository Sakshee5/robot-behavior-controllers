"""The map observation stays in the adapter. Names and trip history belong to the profile."""

import json
import math
import unicodedata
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
        self.output = self
        self.map_id = self.epoch = self.previous = None
        self.tables = {}

    def select_map(self, map_id):
        if map_id in self.tables:
            return self.tables[map_id]
        root = self.ctx.runtime.data_dir
        path = root / "places" / (sha256(map_id.encode()).hexdigest() + ".json") if root else None
        table = {}
        home = self.configuration["home"]
        if home and home["map_id"] == map_id:
            table["home"] = {"name": "home", "pose": {k: home[k] for k in POSE["properties"]}}
        if path and path.exists():
            data = validate_payload(SAVED, json.loads(path.read_text(encoding="utf8")))
            for item in data["places"]:
                table[key(item["name"])] = item
        self.tables[map_id] = (table, path)
        return table, path

    def observe(self, *, names_only=False):
        stamp, data = self.ctx.latest("base.pose")
        if not isinstance(data, dict) or not isinstance(data.get("map_id"), str) or not data["map_id"]:
            raise BehaviorFailure("map_unavailable")
        identity = data["map_id"], data.get("epoch")
        if identity != (self.map_id, self.epoch):
            self.table, self.path = self.select_map(identity[0])
            self.map_id, self.epoch = identity
            self.previous = None
        if names_only:
            return
        if data.get("valid") is not True or not 0 <= self.ctx.clock() - stamp <= self.configuration["max_age_s"]:
            raise BehaviorFailure("localization_unavailable", "Wait for a fresh map pose.")
        validate_payload(OBSERVATION, data)
        return {k: data[k] for k in POSE["properties"]}, data["stationary"]

    def lookup(self, name):
        if key(name) not in self.table:
            raise BehaviorFailure("unknown_place", f"Unknown place: {display(name)}")
        return self.table[key(name)]

    def remember(self, name, replace=False):
        pose, stationary = self.observe()
        if not stationary or self.ctx.foreground_busy_for("navigate_to"):
            raise BehaviorFailure("base_moving", "Stop before saving a location.")
        old = self.table.get(key(name))
        if old and not replace:
            if old["pose"] == pose:
                return old
            raise BehaviorFailure("replacement_required", "Confirm before replacing " + old["name"])
        item = {"name": display(name), "pose": pose}
        updated = {**self.table, key(name): item}
        data = validate_payload(SAVED, {"places": list(updated.values())})
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, allow_nan=False), encoding="utf8")
            temp.replace(self.path)
        self.table[key(name)] = item
        return item


class PlaceCommand(BehaviorHandler):
    def prepare(self, arguments):
        self.places = self.ctx.output("named_places")
        self.arguments = arguments


class Remember(PlaceCommand):
    def poll(self):
        if not self.ctx.run.requested:
            raise BehaviorFailure("direct_request_required")
        return self.places.remember(**self.arguments)


class ListPlaces(PlaceCommand):
    def poll(self):
        self.places.observe(names_only=True)
        return {"names": [self.places.table[k]["name"] for k in sorted(self.places.table)]}


class Locate(PlaceCommand):
    def poll(self):
        pose, stationary = self.places.observe()
        closest = min(self.places.table.values(), key=lambda item: distance(item["pose"], pose), default=None)
        result = {"pose": pose, "stationary": stationary, "at": False}
        if closest:
            metres = distance(closest["pose"], pose)
            result.update(nearest=closest["name"], distance_m=metres, at=metres <= self.places.configuration["at_m"])
        return result
