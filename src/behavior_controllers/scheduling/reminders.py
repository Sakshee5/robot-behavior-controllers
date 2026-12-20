"""Persist validated schedules. Hardware actions are never loaded from disk."""
import json
from copy import deepcopy
from datetime import datetime, timedelta
from uuid import uuid4

from behavior_adapter.schemas.validation import validate_payload

from ..schema.objects import TRACKABLE
from .sleep import HH_MM


def fields(properties, required):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


REMINDER_SERVICE = "reminders.v1"
SECONDS = {"type": "integer", "minimum": 1, "maximum": 31536000}
SCHEDULE = {"oneOf": [
    fields({"type": {"const": "once"}, "after_s": SECONDS}, ["type", "after_s"]),
    fields({"type": {"const": "interval"}, "every_s": SECONDS}, ["type", "every_s"]),
    fields({"type": {"const": "daily"}, "time": {"type": "string", "pattern": HH_MM}}, ["type", "time"]),
]}
CUE = fields({"type": {"const": "point_at_object"}, "object": {"type": "string", "enum": sorted(TRACKABLE)},
              "duration_s": {"type": "number", "minimum": 0.1, "maximum": 30}}, ["type", "object"])
MESSAGE = {"type": "string", "minLength": 1, "maxLength": 240, "pattern": r"\S"}
ID = {"type": "string", "pattern": "^[0-9a-f]{32}$"}
CREATE = fields({
    "message": {**MESSAGE, "description": "Words to deliver. Keep scheduling and gesture instructions separate."},
    "schedule": SCHEDULE,
    "cue": {**CUE, "description": (
        "Optional pointing at delivery. Choose a supported object that clearly helps with the task, "
        "even if implied. Omit for speech only, stillness or an uncertain association."
    )},
}, ["message", "schedule"])
RECORD = fields({**CREATE["properties"], "id": ID, "next_due": {"type": "number", "minimum": 0}},
                ["id", "message", "schedule", "next_due"])
# Public receipts use an ISO timestamp. Persistence uses epoch seconds.
PUBLIC_RECORD = fields({**RECORD["properties"], "next_due": {"type": "string", "format": "date-time"}},
                       RECORD["required"])
DUE = fields({"id": ID, "message": MESSAGE, "cue": CUE}, ["id", "message"])


def next_daily(at, now):
    hour, minute = map(int, at.split(":"))
    due = datetime.fromtimestamp(now).replace(hour=hour, minute=minute, second=0, microsecond=0, fold=0)
    if due.timestamp() <= now:
        due += timedelta(days=1)
    return due.timestamp()


class Reminders:
    def __init__(self, wall_clock, path=None):
        self.clock = wall_clock
        self.path = path
        self.items = {}
        if path and path.exists():
            for row in json.loads(path.read_text(encoding="utf8")):
                validate_payload(RECORD, row)
                self.items[row["id"]] = row

    def _commit(self, items):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(list(items.values())), encoding="utf8")
            temp.replace(self.path)
        self.items = items

    def create(self, args):
        if len(self.items) >= 32:
            raise ValueError("Reminder limit reached")
        now = self.clock()
        schedule = args["schedule"]
        if schedule["type"] == "daily":
            due = next_daily(schedule["time"], now)
        else:
            due = now + schedule.get("every_s", schedule.get("after_s"))
        item = dict(deepcopy(args), id=uuid4().hex, next_due=due)
        result = self.describe(item)
        self._commit({**self.items, item["id"]: item})
        return result

    def cancel(self, key):
        if key not in self.items:
            raise ValueError("Unknown reminder")
        self._commit({k: v for k, v in self.items.items() if k != key})
        return {"id": key}

    @staticmethod
    def describe(item):
        return dict(deepcopy(item), next_due=datetime.fromtimestamp(item["next_due"]).astimezone().isoformat())

    def listing(self):
        return [self.describe(row) for row in sorted(self.items.values(), key=lambda r: r["next_due"])]

    def advance(self, awake):
        """Keep the original interval anchor and never replay a backlog."""
        now = self.clock()
        due = []
        updated = None
        for key, row in self.items.items():
            deadline = row["next_due"]
            schedule = row["schedule"]
            once = schedule["type"] == "once"
            if deadline > now or (once and not awake):
                continue
            if updated is None:
                updated = self.items.copy()
            if awake:
                due.append({k: row[k] for k in ("id", "message", "cue") if k in row})
            if once:
                del updated[key]
            elif schedule["type"] == "daily":
                updated[key] = dict(row, next_due=next_daily(schedule["time"], now))
            else:
                step = schedule["every_s"]
                updated[key] = dict(row, next_due=deadline + (1 + (now - deadline) // step) * step)
        if updated is not None:
            self._commit(updated)
        return due
