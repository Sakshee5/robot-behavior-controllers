"""Serialize responses in the default Realtime conversation on the socket thread."""


class Turns:
    def __init__(self):
        self.active = None
        self.speaking = False
        self.pending = None

    def request(self, reason):
        # A notice may accompany a user turn, but must never enable tool calls by itself.
        if reason and (not self.pending or reason != "notice"):
            self.pending = reason

    def next_response(self):
        if self.active or self.speaking or not self.pending:
            return None
        event = {"type": "response.create"}
        if self.pending == "notice":
            event["response"] = {"tool_choice": "none"}
        self.active = self.pending
        self.pending = None
        return event
