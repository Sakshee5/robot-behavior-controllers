from ..helpers.reminder_command import ReminderCommand


class SetReminder(ReminderCommand):
    def poll(self):
        return self.reminders.create(self.arguments)
