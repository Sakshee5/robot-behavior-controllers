from ...runtime.handler import BehaviorHandler
from ...scheduling.reminders import REMINDER_SERVICE
from ...schema.dependencies import ready

REMINDERS = ready("scheduler", REMINDER_SERVICE)


class ReminderCommand(BehaviorHandler):
    def prepare(self, arguments):
        self.reminders = self.ctx.output("scheduler")
        self.arguments = arguments
