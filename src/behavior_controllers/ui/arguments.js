import {label} from './dom.js';
import {field, fields} from './fields.js';
import {musicControls} from './components/music.js';
import {reminderFields} from './components/reminders.js';

export function configure(spec, run) {
  const dialog = document.getElementById('options');
  dialog.dataset.name = spec.name;
  const container = document.getElementById('fields');
  const error = document.getElementById('validation');
  document.getElementById('dialog-title').textContent = spec.presentation?.title || label(spec.name);
  document.getElementById('description').textContent = spec.description;
  error.textContent = '';
  container.replaceChildren();
  let read;
  if (spec.presentation?.form === 'reminder') read = reminderFields(container, spec);
  else if (spec.presentation?.form === 'music_controls') read = musicControls(container, spec);
  else if (spec.presentation?.form === 'nap') {
    const minutes = field(container, 'minutes', {type:'integer', minimum:1, maximum:1440}, true, 15);
    read = () => ({mode:'nap', duration_s:minutes() * 60});
  } else read = fields(container, spec.interface.arguments, spec.interface.arguments.default ?? spec.interface.arguments.examples?.[0]);
  dialog.querySelector('form').onsubmit = event => {
    event.preventDefault();
    try {
      const args = read();
      dialog.close();
      run(args);
    } catch (e) {
      error.textContent = e.message;
    }
  };
  dialog.showModal();
  const first = container.querySelector('input,select,textarea');
  first?.focus();
  if (first?.type === 'text') first.select();
}
