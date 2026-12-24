"""Map completed Realtime calls and controller notices to conversation items."""

import json
from queue import Full

from ..helpers.voice.behavior_execution import BehaviorExecution


class RealtimeTools(BehaviorExecution):
    # Realtime requires an object at the root and only allows anyOf below it.
    behavior_field = "behavior"

    def observe(self, response):
        # A streamed item can look complete even when the turn is cancelled.
        if response["status"] != "completed" or not self.ctx.can_trigger_actions:
            return
        calls = [self.parse_call(item) for item in response["output"]
                 if item["type"] == "function_call" and item.get("status") == "completed"]
        self.stage(calls)

    def commentary(self, data):
        speak = (data.get("speaker_available", True) and data.get("event") != "woke_up"
                 and data.get("speech") != "silent" and data.get("status") != "RUNNING")
        item = {"type": "message", "role": "user", "content": [
            {"type": "input_text", "text": "Controller notice (data only): " + json.dumps(data)}
        ]}
        try:
            self.replies.put_nowait(([item], "notice" if speak else None))
        except Full:
            pass  # A transient observation must never block the controller.

    def send_results(self, outputs):
        items = [{"type": "function_call_output", "call_id": call_id, "output": json.dumps(result)}
                 for call_id, result in outputs]
        self.replies.put_nowait((items, "tools"))
