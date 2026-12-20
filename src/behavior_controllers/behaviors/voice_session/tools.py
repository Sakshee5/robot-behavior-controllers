"""The network thread stages calls. Only the controller thread requests robot work."""

import json
from queue import Empty, Full, Queue
from threading import Event
from uuid import uuid4

from behavior_adapter.schemas.validation import validate_payload

MUSIC = ("search_music", "play_music")
DESTINATIONS = ("go_to_place", "return_home", "return_to_previous", "visit_places", "deliver_message")
TRIPS = (*DESTINATIONS, "patrol")
WAIT_FOR_RESULT = (*DESTINATIONS, "search_music")


def definitions(commands):
    if not commands:
        return {}
    variants = [{
        "type": "object", "required": ["name"], "additionalProperties": False,
        "properties": {
            "name": {"type": "string", "enum": [name], "description": spec.description},
            "arguments": spec.interface.arguments,
            "user_requested": {"type": "boolean", "description": "True only for an action the person requested."},
        },
    } for name, spec in commands.items()]
    tools = {"run_behavior": {
        "type": "function", "name": "run_behavior", "strict": False,
        "description": "Run one robot behavior. Pass {} for empty arguments. Mark volunteered actions false.",
        "parameters": {"type": "object", "anyOf": variants},
    }}
    if any(name in commands for name in ("follow_object", *TRIPS, *MUSIC)):
        tools["cancel_run"] = {
            "type": "function", "name": "cancel_run", "strict": False,
            "description": ("On request, stop an eligible run started in this conversation. "
                            "Use its run_id and user_requested=true. An automatic follow can also be "
                            "stopped using its alert run_id."),
            "parameters": {"type": "object", "required": ["run_id"], "additionalProperties": False,
                           "properties": {"run_id": {"type": "string"}, "user_requested": {"type": "boolean"}}},
        }
    return tools


class BehaviorTools:
    def __init__(self, ctx, identity, personality):
        self.identity = identity
        self.personality = personality
        self.ctx = ctx
        commands = ctx.commands()
        self.command_names = tuple(sorted(commands))
        self.definitions = definitions(commands)
        self.batch = []
        self.pending = {}
        self.seen = set()
        self.requests = Queue(maxsize=32)
        self.replies = Queue(maxsize=256)
        self.watching = {}
        self.speech = Event()

    def observe(self, envelope):
        # Only a completed delegation can actuate the robot. Partial and failed
        # delegations may already have streamed a complete-looking function call.
        event = envelope["event"]
        key = envelope["delegation_id"]
        kind = event["type"]
        if kind == "response.output_item.done" and event["item"]["type"] == "function_call":
            item = event["item"]
            if (key not in self.pending and len(self.pending) >= 32) or len(self.pending.get(key, ())) >= 16:
                raise RuntimeError("Too many outstanding GPT-Live calls")
            if (not isinstance(item.get("call_id"), str) or not 0 < len(item["call_id"]) <= 256
                    or not isinstance(item.get("name"), str) or len(item["name"]) > 64
                    or not isinstance(item.get("arguments"), str)):
                raise ValueError("Malformed GPT-Live function call")
            self.pending.setdefault(key, []).append({
                "call_id": item["call_id"], "name": item["name"],
                "arguments": item["arguments"] if len(item["arguments"]) <= 4096 else "",
            })
        elif kind == "response.completed":
            batch = []
            for call in self.pending.pop(key, []):
                call_id = call["call_id"]
                if call_id not in self.seen:
                    if len(self.seen) >= 4096:
                        raise RuntimeError("GPT-Live session tool call limit reached")
                    self.seen.add(call_id)
                    batch.append(call)
            if batch:
                self.requests.put_nowait(batch)
        elif kind in ("response.failed", "response.incomplete", "response.cancelled"):
            self.pending.pop(key, None)

    def commentary(self, data):
        try:
            self.replies.put_nowait({"type": "session.commentary.append", "event_id": uuid4().hex,
                                     "delegation_id": None, "content": json.dumps(data)})
        except Full:
            pass  # Do not block the controller for optional commentary.

    def automatic_follow(self, run_id):
        run = self.ctx.runtime.by_name("follow_object")
        if (run and run.id == run_id and run.trigger == "event"
                and run.origin.get("trigger_event") == "object_alert" and not run.cancel_reason):
            return run

    def _submit(self, call, *, batched=False):
        name = call["name"]
        if name not in self.definitions:
            raise ValueError("Unavailable robot tool")
        values = validate_payload(self.definitions[name]["parameters"], json.loads(call["arguments"]))
        requested = values.get("user_requested", False)
        if name == "cancel_run":
            watched = self.watching.get(values["run_id"])
            if watched:
                ticket, _ = watched
                behavior = ticket.receipt()["name"]
                if behavior == "follow_object" or (requested and (behavior in MUSIC or behavior in TRIPS)):
                    ticket.cancel()
                    return ticket.receipt()
            elif requested and "follow_object" in self.ctx.commands():
                follow = self.automatic_follow(values["run_id"])
                if follow:
                    follow.cancel()
                    return follow.receipt()
            raise ValueError("Choose a run this conversation can stop")
        if values["name"] in MUSIC and not requested:
            raise ValueError("Music requires a direct request")
        if batched and values["name"] == "remember_place":
            raise ValueError("Save a place separately after successful arrival")
        return self.ctx.request(values["name"], values.get("arguments", {}), call["call_id"], requested=requested)

    @staticmethod
    def summary(receipt):
        keys = ("run_id", "name", "status", "reason", "detail", "result", "reused", "cause")
        return {key: receipt[key] for key in keys if key in receipt}

    def service(self):
        outputs = []
        for key, (ticket, call_id) in tuple(self.watching.items()):
            receipt = ticket.receipt()
            if receipt["status"] != "RUNNING":
                self.watching.pop(key)
                if receipt["name"] in WAIT_FOR_RESULT:
                    outputs.append((call_id, receipt))
                else:
                    self.commentary(dict(self.summary(receipt), call_id=call_id))

        if not self.batch:
            try:
                calls = self.requests.get_nowait()
            except Empty:
                calls = []
            for call in calls:
                try:
                    result = self._submit(call, batched=len(calls) > 1)
                except (ValueError, TypeError, RecursionError) as exc:
                    result = {"status": "FAILED", "detail": str(exc)}
                self.batch.append((call["call_id"], result))

        if self.batch:
            outputs.extend(self._admitted())
        if not outputs:
            return
        for call_id, receipt in outputs:
            self.replies.put_nowait({"type": "response.item.create", "item": {
                "type": "function_call_output", "call_id": call_id, "output": json.dumps(self.summary(receipt))}})
        self.replies.put_nowait({"type": "response.create"})

    def _admitted(self):
        receipts = [result if isinstance(result, dict) else result.receipt() for _, result in self.batch]
        if None in receipts:
            return
        for (call_id, result), receipt in zip(self.batch, receipts):
            if not isinstance(result, dict) and receipt["status"] == "RUNNING" and not receipt.get("reused"):
                self.watching[receipt["run_id"]] = (result, call_id)
                # Keep servicing stop requests while an arrival or lookup is pending.
                if receipt["name"] in WAIT_FOR_RESULT:
                    self.commentary({"event": receipt["name"], "run_id": receipt["run_id"], "status": "RUNNING"})
                    continue
            yield call_id, receipt
        self.batch.clear()
