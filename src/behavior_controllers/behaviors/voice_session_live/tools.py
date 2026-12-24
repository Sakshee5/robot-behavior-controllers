"""Translate Live delegation events and replies on the two sides of the controller queue."""

import json
from queue import Full
from uuid import uuid4

from ..helpers.voice.behavior_execution import BehaviorExecution


class BehaviorTools(BehaviorExecution):
    def __init__(self, ctx, identity, prompt_set):
        super().__init__(ctx, identity, prompt_set)
        self.pending = {}

    def observe(self, envelope):
        # Only a completed delegation can actuate the robot. Partial and failed
        # delegations may already have streamed a complete-looking function call.
        event = envelope["event"]
        key = envelope["delegation_id"]
        # Network responses can span the transition to accepting actions.
        # Never stage a command that arrived before the controller was ready.
        if not self.ctx.can_trigger_actions:
            self.pending.pop(key, None)
            return
        kind = event["type"]
        if kind == "response.created":
            self.progress.append("Planner started")
        elif kind == "response.output_item.done" and event["item"]["type"] == "function_call":
            item = event["item"]
            if (key not in self.pending and len(self.pending) >= 32) or len(self.pending.get(key, ())) >= 16:
                raise RuntimeError("Too many outstanding GPT-Live calls")
            self.pending.setdefault(key, []).append(self.parse_call(item))
        elif kind == "response.completed":
            calls = self.pending.pop(key, [])
            if calls:
                self.progress.append("Tool call received")
                self.stage(calls)
            elif not event.get("response", {}).get("previous_response_id"):
                self.progress.append("Planner response · no new tool call")
        elif kind in ("response.failed", "response.incomplete", "response.cancelled"):
            self.pending.pop(key, None)
            self.progress.append("Planner " + kind.split(".")[1])

    def commentary(self, data):
        try:
            self.replies.put_nowait({"type": "session.commentary.append", "event_id": uuid4().hex,
                                     "delegation_id": None, "content": json.dumps(data)})
        except Full:
            pass  # Do not block the controller for optional commentary.

    def send_results(self, outputs):
        for call_id, result in outputs:
            self.replies.put_nowait({"type": "response.item.create", "item": {
                "type": "function_call_output", "call_id": call_id, "output": json.dumps(result)}})
        self.replies.put_nowait({"type": "response.create"})
