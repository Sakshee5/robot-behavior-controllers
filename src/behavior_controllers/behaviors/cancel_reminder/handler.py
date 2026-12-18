from ..helpers.reminder_command import ReminderCommand


class CancelReminder(ReminderCommand):
    def poll(self):
        return self.reminders.cancel(self.arguments["id"])
