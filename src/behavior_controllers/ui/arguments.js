// Build a reader alongside each control so omitted values stay omitted and
// JSON types survive the trip through HTML inputs.
export function label(name) {
  const text = name.replaceAll('_', ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function field(parent, name, spec, required, initial) {
  const row = document.createElement('label');
  const title = spec.title || label(name);
  const caption = document.createElement('span');
  caption.textContent = title;
  row.append(caption);
  if (!required) {
    const note = document.createElement('small');
    note.textContent = ' (optional)';
    caption.append(note);
  }
  const choices = spec.enum || (spec.type === 'boolean' ? [true, false] : null);
  const numeric = ['number', 'integer'].includes(spec.type);
  const lines = spec.type === 'array' && spec.items?.type === 'string';
  const json = !choices && !numeric && !lines && spec.type !== 'string';
  const input = document.createElement(choices ? 'select' : json || lines ? 'textarea' : 'input');
  input.required = required;
  input.setAttribute('aria-label', title);
  if (choices) {
    input.add(new Option(required ? 'Choose…' : 'Unspecified', ''));
    choices.forEach(value => input.add(new Option(label(String(value)), String(value))));
    const index = choices.indexOf(initial);
    if (index >= 0) input.selectedIndex = index + 1;
  } else {
    if (numeric) {
      input.type = 'number';
      input.step = spec.type === 'integer' ? '1' : 'any';
      if (spec.minimum != null) input.min = spec.minimum;
      if (spec.maximum != null) input.max = spec.maximum;
    } else if (lines) {
      input.placeholder = 'One name per line';
    } else if (json) {
      input.placeholder = 'Enter JSON';
    } else {
      if (spec.minLength) input.minLength = spec.minLength;
      if (spec.maxLength) input.maxLength = spec.maxLength;
    }
    if (initial !== undefined) input.value = json ? JSON.stringify(initial) : lines ? initial.join('\n') : initial;
  }
  row.append(input);
  if (spec.description) {
    const hint = document.createElement('small');
    hint.textContent = spec.description;
    row.append(hint);
  }
  parent.append(row);
  return () => {
    if (input.disabled || input.value === '') return undefined;
    if (choices) return choices[input.selectedIndex - 1];
    if (numeric) return input.valueAsNumber;
    if (lines) return input.value.split('\n').map(line => line.trim()).filter(Boolean);
    if (json) {
      try { return JSON.parse(input.value); }
      catch { throw Error('Enter valid JSON for ' + title + '.'); }
    }
    if (spec.pattern && !new RegExp(spec.pattern).test(input.value)) {
      input.focus();
      throw Error('Check the format of ' + title + '.');
    }
    return input.value;
  };
}

function fields(parent, schema, defaults = {}) {
  const readers = new Map();
  for (const [name, prop] of Object.entries(schema.properties || {})) {
    const required = schema.required?.includes(name);
    const initial = defaults[name] ?? prop.default ?? prop.examples?.[0];
    if (prop.type === 'object' && prop.properties && required) {
      const group = document.createElement('fieldset');
      const legend = document.createElement('legend');
      legend.textContent = prop.title || label(name);
      group.append(legend);
      parent.append(group);
      readers.set(name, fields(group, prop, initial));
    } else {
      readers.set(name, field(parent, name, prop, required, initial));
    }
  }
  if (!readers.size) return field(parent, 'arguments', schema, true, schema.default ?? schema.examples?.[0] ?? {});
  const exclusive = schema.not?.required;
  if (exclusive) {
    const hint = document.createElement('p');
    const names = exclusive.map(key => schema.properties[key].title || label(key));
    hint.textContent = 'Choose at most one of ' + names.join(' or ') + '.';
    parent.append(hint);
  }
  return () => {
    const values = Object.fromEntries([...readers].map(([name, read]) => [name, read()])
      .filter(([, value]) => value !== undefined));
    if (exclusive?.every(key => Object.hasOwn(values, key))) {
      throw Error('Clear one of the mutually exclusive options.');
    }
    if (Object.keys(values).length < schema.minProperties) {
      throw Error('Fill in at least ' + schema.minProperties + ' field(s).');
    }
    return values;
  };
}

function musicControls(container, spec) {
  const {properties, anyOf} = spec.interface.arguments;
  const action = field(container, 'action', properties.action, true, properties.action.enum[0]);
  const options = document.createElement('div');
  container.append(options);
  const selector = container.querySelector('select');
  let readOptions;
  selector.onchange = () => {
    options.replaceChildren();
    // Each parameterized command requires exactly one of its declared alternatives.
    const keys = anyOf.filter(rule => rule.properties.action.const === action())
      .flatMap(rule => rule.required || []);
    readOptions = keys.length ? fields(options, {
      properties:Object.fromEntries(keys.map(key => [key, properties[key]])),
      required:keys.length === 1 ? keys : [],
      minProperties:1, not:keys.length > 1 ? {required:keys} : undefined,
    }) : () => ({});
  };
  selector.onchange();
  return () => ({action:action(), ...readOptions()});
}

function reminderFields(container, spec) {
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
