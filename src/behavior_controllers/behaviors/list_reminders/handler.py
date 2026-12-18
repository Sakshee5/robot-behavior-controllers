from ..helpers.reminder_command import ReminderCommand


class ListReminders(ReminderCommand):
    def poll(self):
        return {"reminders": self.reminders.listing()}
