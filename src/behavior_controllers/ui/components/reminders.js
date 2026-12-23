import {$, add, label} from '../dom.js';
import {field} from '../fields.js';

export function reminderFields(container, spec) {
  const readMessage = field(container, 'message', spec.interface.arguments.properties.message, true);
  const readKind = field(container, 'schedule', {enum:['once','interval','daily']}, true, 'interval');
  const kind = container.querySelector('select');
  const timing = document.createElement('div');
  container.append(timing);
  let readTime;
  kind.onchange = () => {
    timing.replaceChildren();
    const daily = readKind() === 'daily';
    readTime = daily
      ? field(timing, 'local_time', {type:'string', title:'Local time (HH:MM)', pattern:'^([01][0-9]|2[0-3]):[0-5][0-9]$'}, true, '09:00')
      : field(timing, 'minutes', {type:'integer', title:readKind() === 'once' ? 'In minutes' : 'Every (minutes)',
          minimum:1, maximum:525600}, true, 120);
  };
  kind.onchange();
  const cue = spec.interface.arguments.properties.cue;
  const readTarget = cue && field(container, 'object', {...cue.properties.object,
    title:'Point briefly at'}, false);
  return () => {
    const type = readKind();
    const schedule = type === 'daily' ? {type, time:readTime()}
      : {type, [type === 'once' ? 'after_s' : 'every_s']:readTime() * 60};
    const args = {message:readMessage(), schedule};
    if (readTarget?.()) args.cue = {type:cue.properties.type.const, object:readTarget()};
    return args;
  };
}

export function showReminders(items, behaviors, notices, command, configure) {
  $('new-reminder').onclick = () => {
    $('reminders').close();
    configure(behaviors.set_reminder, args => command('run_behavior', {name:'set_reminder', arguments:args}));
  };
  const list = $('upcoming');
  list.replaceChildren();
  if (!items.length) add(list, 'p', 'No upcoming reminders.');
  for (const item of items) {
    const row = add(list, 'article');
    if (behaviors.cancel_reminder) {
      const cancel = add(row, 'button', 'Cancel');
      cancel.onclick = () => {
        $('reminders').close();
        command('run_behavior', {name:'cancel_reminder', arguments:{id:item.id}});
      };
    }
    add(row, 'strong', item.message);
    const when = item.schedule.type === 'interval' ? 'Every ' + item.schedule.every_s / 60 + ' min' : label(item.schedule.type);
    add(row, 'small', when + ' · ' + new Date(item.next_due).toLocaleString());
    if (item.cue) add(row, 'small', 'Point at ' + item.cue.object);
  }
  const past = $('delivered');
  past.replaceChildren();
  if (notices.length) add(past, 'h3', 'Recent reminders');
  for (const entry of [...notices].reverse()) {
    add(past, 'p', new Date(entry.occurred_at * 1000).toLocaleTimeString() + ' · ' + entry.message);
  }
  $('new-reminder').hidden = !behaviors.set_reminder;
  $('reminders').showModal();
}
