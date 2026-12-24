"""The network thread stages calls. Only the controller thread requests robot work."""

import json
from collections import deque
from dataclasses import dataclass
from queue import Empty, Queue
from threading import Event

from behavior_adapter.schemas.validation import validate_payload

from ....runtime.requests import Ticket
from .tool_definitions import definitions


@dataclass
class Invocation:
    ticket: Ticket
    wait: bool
    started: bool = False


class BehaviorExecution:
    behavior_field = None

    def __init__(self, ctx, identity, prompt_set):
        self.identity = identity
        self.prompt_set = prompt_set
        self.ctx = ctx
        commands = ctx.commands()
        self.command_names = tuple(sorted(commands))
        self.definitions = definitions(commands, behavior_field=self.behavior_field)
        self.seen = set()
        self.requests = Queue(maxsize=32)
        self.replies = Queue(maxsize=256)
        self.watching = {}
        self.speech = Event()
        # Network callbacks never mutate a run. Drain bounded diagnostics on
        # the controller thread without storing speech, arguments or results.
        self.progress = deque(maxlen=32)

    @staticmethod
    def parse_call(item):
        if (not isinstance(item.get("call_id"), str) or not 0 < len(item["call_id"]) <= 256
                or not isinstance(item.get("name"), str) or len(item["name"]) > 64
                or not isinstance(item.get("arguments"), str)):
            raise ValueError("Malformed voice function call")
        return {
            "call_id": item["call_id"], "name": item["name"],
            "arguments": item["arguments"] if len(item["arguments"]) <= 4096 else "",
        }

    def stage(self, calls):
        if not self.ctx.can_trigger_actions:
            return
        if len(calls) > 16:
            raise RuntimeError("Too many voice tool calls")
        batch = []
        for call in calls:
            call_id = call["call_id"]
            if call_id not in self.seen:
                if len(self.seen) >= 4096:
                    raise RuntimeError("Voice session tool call limit reached")
                self.seen.add(call_id)
                batch.append(call)
        if batch:
            self.requests.put_nowait(batch)

    def commentary(self, data):
        raise NotImplementedError

    def send_results(self, outputs):
        raise NotImplementedError

    def _submit(self, call):
        name = call["name"]
        if name not in self.definitions:
            raise ValueError("Unavailable robot tool")
        values = validate_payload(self.definitions[name]["parameters"], json.loads(call["arguments"]))
        if name == "run_behavior":
            if self.behavior_field:
                values = values[self.behavior_field]
            ticket = self.ctx.request(values["name"], values.get("arguments", {}), call["call_id"], authority="explicit")
            self.watching[call["call_id"]] = Invocation(ticket, values.get("wait_for_completion", False))
            return None
        if name == "list_active_runs":
            runs = [self.summary(receipt) for receipt in self.ctx.active_runs()]
            return {"status": "SUCCESS", "result": {"runs": runs}}
        if name == "cancel_run":
            if len(values) != 1:
                raise ValueError("Specify exactly one run_id or behavior name")
            if "name" in values:
                matches = [r for r in self.ctx.active_runs() if r["name"] == values["name"]]
                if len(matches) != 1:
                    raise ValueError("No unique active match. Use list_active_runs and choose a run_id.")
                run_id = matches[0]["run_id"]
            else:
                run_id = values["run_id"]
            receipt = self.ctx.cancel_run(run_id, authority="explicit")
        else:
            receipt = self.ctx.get_run(values["run_id"])
        return self.summary(receipt)

    def summary(self, receipt):
        keys = ("run_id", "name", "phase", "suspension_reason", "status", "reason", "trigger", "origin",
                "authority", "reused", "operation_active")
        # Operator visibility does not expose non-delegated payloads such as camera frames.
        if receipt.get("name") in self.command_names or "name" not in receipt:
            keys += ("detail", "result", "cause")
        return {key: receipt[key] for key in keys if key in receipt}

    def record_result(self, tool, result):
        action = "Stop" if tool == "cancel_run" else "Run" if tool == "run_behavior" else "Check"
        target = result.get("name", "request").replace("_", " ")
        status = result["status"].lower()
        if result.get("operation_active") is False:
            status = "waiting for resources or posture"
        self.ctx.record(f"voice:{action} {target} · {status}")

    def service(self):
        while self.progress:
            self.ctx.record("voice:" + self.progress.popleft())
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
            self.record_result("run_behavior", receipt)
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
                self.record_result(call["name"], result)
                outputs.append((call["call_id"], result))
        if outputs:
            self.send_results(outputs)
