"""The network thread stages calls. Only the controller thread requests robot work."""

import json
from queue import Empty, Full, Queue
from threading import Event
from uuid import uuid4

from ...runtime.validation import validate_payload


def definitions(commands):
    if not commands:
        return {}
    variants = [{
        "type": "object", "required": ["name"], "additionalProperties": False,
        "properties": {
            "name": {"type": "string", "enum": [name], "description": spec.description},
            "arguments": spec.arguments,
            "user_requested": {"type": "boolean", "description": "True only for an action the person requested."},
        },
    } for name, spec in commands.items()]
    tools = {"run_behavior": {
        "type": "function", "name": "run_behavior", "strict": False,
        "description": "Run one lamp behavior. Pass {} for empty arguments. Mark volunteered actions false.",
        "parameters": {"type": "object", "anyOf": variants},
    }}
    if "follow_object" in commands:
        tools["cancel_run"] = {
            "type": "function", "name": "cancel_run", "strict": False,
            "description": ("Stop a follow from this conversation or an automatic object alert only when "
                            "the person asks. For an automatic follow pass its run_id and user_requested=true."),
            "parameters": {"type": "object", "required": ["run_id"], "additionalProperties": False,
                           "properties": {"run_id": {"type": "string"}, "user_requested": {"type": "boolean"}}},
        }
    return tools


class LampTools:
    def __init__(self, ctx):
        self.ctx = ctx
        self.definitions = definitions(ctx.commands())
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

    def _submit(self, call):
        name = call["name"]
        if name not in self.definitions:
            raise ValueError("Unavailable lamp tool")
        values = validate_payload(self.definitions[name]["parameters"], json.loads(call["arguments"]))
        if name == "cancel_run":
            watched = self.watching.get(values["run_id"])
            if not watched and values.get("user_requested"):
                follow = self.automatic_follow(values["run_id"])
                if follow:
                    follow.cancel()
                    return follow.receipt()
            if not watched or watched[0].receipt()["name"] != "follow_object":
                raise ValueError("Choose an active follow from this conversation or an automatic object alert")
            ticket, _ = watched
            ticket.cancel()
            return ticket.receipt()
        return self.ctx.request(values["name"], values.get("arguments", {}), call["call_id"],
                                requested=values.get("user_requested", False))

    @staticmethod
    def summary(receipt):
        keys = ("run_id", "name", "status", "reason", "detail", "result", "reused")
        return {key: receipt[key] for key in keys if key in receipt}

    def service(self):
        for key, (ticket, call_id) in tuple(self.watching.items()):
            receipt = ticket.receipt()
            if receipt["status"] != "RUNNING":
                self.watching.pop(key)
                self.commentary(dict(self.summary(receipt), call_id=call_id))

        if not self.batch:
            try:
                calls = self.requests.get_nowait()
            except Empty:
                return
            for call in calls:
                try:
                    result = self._submit(call)
                except (ValueError, TypeError, RecursionError) as exc:
                    result = {"status": "FAILED", "detail": str(exc)}
                self.batch.append((call["call_id"], result))

        receipts = [result if isinstance(result, dict) else result.receipt() for _, result in self.batch]
        if None in receipts:
            return
        for (call_id, result), receipt in zip(self.batch, receipts):
            if not isinstance(result, dict) and receipt["status"] == "RUNNING" and not receipt.get("reused"):
                self.watching[receipt["run_id"]] = (result, call_id)
            self.replies.put_nowait({"type": "response.item.create", "item": {
                "type": "function_call_output", "call_id": call_id, "output": json.dumps(self.summary(receipt))}})
        self.replies.put_nowait({"type": "response.create"})
        self.batch.clear()
