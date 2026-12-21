"""The network thread stages calls. Only the controller thread requests robot work."""

import json
from dataclasses import dataclass
from queue import Empty, Full, Queue
from threading import Event
from uuid import uuid4

from behavior_adapter.schemas.validation import validate_payload

from ...runtime.requests import Ticket
from ...schema.triggers import VOLUNTEERED


def tool(name, description, parameters):
    return {"type": "function", "name": name, "strict": False,
            "description": description, "parameters": parameters}


def form(required=(), **properties):
    return {"type": "object", "required": list(required), "additionalProperties": False,
            "properties": properties}


def definitions(commands):
    requested = {"type": "boolean", "description": "True only for an action the person requested."}
    run_id = {"type": "string", "minLength": 1}
    tools = {
        "list_active_runs": tool("list_active_runs", "List independent running or suspended tasks and their IDs.", form()),
        "get_run": tool("get_run", "Check a task by ID. Results are available for delegated behaviors.",
                        form(["run_id"], run_id=run_id)),
        "cancel_run": tool("cancel_run", "Stop one task. A direct request may stop any operator task. "
                           "Otherwise only stop a run this conversation started.",
                           form(["run_id"], run_id=run_id, user_requested=requested)),
    }
    if commands:
        variants = []
        for name, spec in commands.items():
            volunteer = VOLUNTEERED in spec.activation.triggers
            variants.append(form(
                ["name"] if volunteer else ["name", "user_requested"],
                name={"type": "string", "enum": [name], "description": spec.description},
                arguments=spec.interface.arguments,
                user_requested=requested if volunteer else {"type": "boolean", "const": True},
                wait_for_completion={"type": "boolean", "default": False,
                                     "description": "Wait for the final result instead of returning the start receipt."},
            ))
        tools["run_behavior"] = tool("run_behavior", "Start one available behavior. Use {} for empty arguments.",
                                     {"type": "object", "anyOf": variants})
    return tools


@dataclass
class Invocation:
    ticket: Ticket
    wait: bool
    started: bool = False


class BehaviorTools:
    def __init__(self, ctx, identity, personality):
        self.identity = identity
        self.personality = personality
        self.ctx = ctx
        commands = ctx.commands()
        self.command_names = tuple(sorted(commands))
        self.definitions = definitions(commands)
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

    def _submit(self, call):
        name = call["name"]
        if name not in self.definitions:
            raise ValueError("Unavailable robot tool")
        values = validate_payload(self.definitions[name]["parameters"], json.loads(call["arguments"]))
        requested = values.get("user_requested", False)
        if name == "run_behavior":
            ticket = self.ctx.request(values["name"], values.get("arguments", {}), call["call_id"],
                                      requested=requested)
            self.watching[call["call_id"]] = Invocation(ticket, values.get("wait_for_completion", False))
            return None
        runtime = self.ctx.runtime
        if name == "list_active_runs":
            return {"status": "SUCCESS", "result": {"runs": [
                self.summary(run.receipt()) for run in runtime.active.values()
                if not run.spec.launch and not run.parent
            ]}}
        run_id = values["run_id"]
        try:
            receipt = runtime.get(run_id)
        except KeyError:
            raise ValueError("Unknown run ID") from None
        if receipt["parent_run_id"] or runtime.plan.entries[receipt["name"]].spec.launch:
            raise ValueError("Choose an independent task")
        if name == "cancel_run":
            if not requested and not any(call.ticket.owns(run_id) for call in self.watching.values()):
                raise ValueError("Stopping another operator's task requires a direct request")
            receipt = runtime.cancel(run_id)
        return self.summary(receipt)

    def summary(self, receipt):
        keys = ("run_id", "name", "phase", "status", "reason", "trigger", "reused")
        # Operator visibility does not expose non-delegated payloads such as camera frames.
        if receipt.get("name") in self.command_names or "name" not in receipt:
            keys += ("detail", "result", "cause")
        return {key: receipt[key] for key in keys if key in receipt}

    def service(self):
        outputs = []
        for call_id, invocation in tuple(self.watching.items()):
            receipt = invocation.ticket.receipt()
            if receipt is None:
                continue
            running = receipt["status"] == "RUNNING"
            if running and invocation.started:
                continue
            if not running or (receipt.get("reused") and not invocation.wait):
                del self.watching[call_id]
            # Send exactly one tool result. The other update is a notice so
            # a waiting caller can still inspect or stop work by its run ID.
            if (running and invocation.wait) or (invocation.started and not invocation.wait):
                self.commentary(dict(self.summary(receipt), call_id=call_id))
            else:
                outputs.append((call_id, self.summary(receipt)))
            invocation.started = True

        try:
            calls = self.requests.get_nowait()
        except Empty:
            calls = ()
        for call in calls:
            try:
                result = self._submit(call)
            except (TypeError, ValueError) as exc:
                result = {"status": "FAILED", "detail": str(exc)}
            if result is not None:
                outputs.append((call["call_id"], result))
        if outputs:
            for call_id, result in outputs:
                self.replies.put_nowait({"type": "response.item.create", "item": {
                    "type": "function_call_output", "call_id": call_id, "output": json.dumps(result)}})
            self.replies.put_nowait({"type": "response.create"})
