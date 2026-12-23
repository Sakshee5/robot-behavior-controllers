import {configure, label} from './arguments.js';
import {createViews} from './views.js';

const $ = id => document.getElementById(id);
const paths = {
  panel: 'M3 4h18v16H3z M9 4v16',
  cpu: 'M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6',
  layers: 'M12 3 2 8l10 5 10-5z M2 12l10 5 10-5 M2 16l10 5 10-5',
  down: 'M6 9l6 6 6-6',
  box: 'M12 2 3 7v10l9 5 9-5V7z M3 7l9 5 9-5M12 12v10',
  reset: 'M3 11a9 9 0 1 1 2 7M3 4v7h7',
  expand: 'M9 4H4v5 M15 4h5v5 M4 15v5h5 M20 15v5h-5',
  shrink: 'M4 9h5V4 M20 9h-5V4 M4 15h5v5 M20 15h-5v5',
  mouse: 'M5 9a7 7 0 0 1 14 0v6a7 7 0 0 1-14 0z M12 7v3',
  video: 'M2 6h13v12H2z M15 10l7-4v12l-7-4',
  activity: 'M2 12h5l3-9 4 18 3-9h5',
  close: 'M6 6l12 12M6 18 18 6',
  play: 'M7 4l12 8-12 8z',
  stop: 'M5 5h14v14H5z',
  more: 'M4 12h.5M12 12h.5M20 12h.5',
  check: 'M4 6v6a5 5 0 0 0 5 5h11m-5-5 5 5-5 5 M9 3l4 4 7-5',
  camera: 'M3 7h4l2-3h6l2 3h4v13H3z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  target: 'M8 3H3v5m13-5h5v5M3 16v5h5m8 0h5v-5 M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  music: 'M9 18V5l12-2v13M9 18a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0M21 16a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0',
  image: 'M3 4H21V20H3z M3 16l6-6 6 6 3-3 3 3 M16 8h1',
};

function icon(key) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', Object.hasOwn(paths,key) ? paths[key] : paths.activity);
  if (key === 'more') path.setAttribute('stroke-width', '3.5');
  svg.append(path);
  return svg;
}
document.querySelectorAll('[data-icon]').forEach(node => node.replaceWith(icon(node.dataset.icon)));
document.querySelectorAll('[data-close]').forEach(button => button.onclick = () => button.closest('dialog').close());

function add(parent, tag, text = '', className = '') {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  parent.append(node);
  return node;
}

async function api(endpoint, data) {
  const response = await fetch('/api/v1/' + endpoint, data ? {
    method:'POST', headers:{'Content-Type':'application/json','X-Catalog-Id':catalog.catalog_id}, body:JSON.stringify(data)
  } : {});
  const result = await response.json();
  if (!response.ok) throw Error(result.error || response.statusText);
  return result;
}

let catalog;
const views = createViews($('workspace'), icon);
const behaviorTitle = name => catalog.behaviors[name]?.presentation?.title || label(name);
let hideMessage;
function notify(text) {
  clearTimeout(hideMessage);
  $('message').textContent = text;
  $('message').hidden = false;
  hideMessage = setTimeout(() => $('message').hidden = true, 3500);
}

function showFrame(run) {
  $('snapshot').src = $('download').href = 'data:image/png;base64,' + run.result.data_base64;
  $('download').download = 'frame-' + run.run_id.slice(0,8) + '.png';
  if (!$('capture').open) $('capture').showModal();
}

const narrow = matchMedia('(max-width:970px)');
function collapse(value) {
  document.body.classList.toggle('collapsed', value);
  $('toggle').setAttribute('aria-expanded', String(!value));
  $('workspace').inert = !value && narrow.matches;
}
collapse(narrow.matches);
narrow.onchange = () => collapse(narrow.matches);
$('toggle').onclick = () => collapse(!document.body.classList.contains('collapsed'));
$('shade').onclick = () => collapse(true);
document.addEventListener('keydown', event => {
  if (document.querySelector('dialog[open]')) return;
  if (event.key === '/' && !event.ctrlKey && !event.metaKey && event.target !== $('filter')) {
    event.preventDefault();
    collapse(false);
    $('filter').focus();
  }
  if (event.key === 'Escape') {
    if (event.target === $('filter') && event.target.value) return;
    if (narrow.matches) collapse(true);
    if ($('workspace').dataset.focus) views.focus(null);
  }
});

const pending = new Set();
async function command(action, data) {
  const key = data.run_id || data.name;
  if (pending.has(key)) return;
  pending.add(key);
  try {
    const source = catalog;
    const run = await api('actions/' + action, data);
    if (catalog !== source) return;
    if (narrow.matches) collapse(true);
    if ($('workspace').dataset.focus) views.focus(null);
    $('scope').value = 'all';
    $('feed').scrollTop = 0;
    renderTrace();
    if (run.name === 'list_places' && run.result) showPlaces(run.result.names);
    else if (run.name === 'remember_place' && run.result) notify('Saved ' + run.result.name);
    else if (run.name === 'where_am_i' && run.result) {
      const {pose, nearest, distance_m, at} = run.result;
      const location = nearest ? (at ? 'At ' + nearest : distance_m.toFixed(2) + ' m from ' + nearest) : 'Robot';
      notify(location + ' · X ' + pose.x.toFixed(2) + ' · Y ' + pose.y.toFixed(2) + ' · yaw ' + pose.yaw.toFixed(2));
    }
    else if (run.result?.reminders) showReminders(run.result.reminders);
    else if (run.result?.next_due) notify('Reminder set for ' + new Date(run.result.next_due).toLocaleString());
    else if (run.result?.mime_type === 'image/png') showFrame(run);
    else notify(behaviorTitle(run.name) + ' · ' + label(run.reason || (data.run_id ? 'stopping' : run.phase.toLowerCase())));
  } catch (error) { notify(error.message); }
  finally { pending.delete(key); }
}

function showPlaces(names) {
  const list = $('saved-places');
  list.replaceChildren();
  if (!names.length) add(list,'p','No places saved on this map.');
  for (const name of names) {
    const row = add(list,'article');
    add(row,'strong',name);
    if (catalog.behaviors.go_to_place) {
      const go = add(row,'button','Go to ' + name);
      go.onclick = () => {
        $('places').close();
        command('run_behavior', {name:'go_to_place', arguments:{name}});
      };
    }
  }
  $('places').showModal();
}

$('wake').onclick = () => command('wake_up', {});
$('new-reminder').onclick = () => {
  $('reminders').close();
  configure(catalog.behaviors.set_reminder, args => command('run_behavior', {name:'set_reminder', arguments:args}));
};
function showReminders(items) {
  const list = $('upcoming');
  list.replaceChildren();
  if (!items.length) add(list, 'p', 'No upcoming reminders.');
  for (const item of items) {
    const row = add(list, 'article');
    if (catalog.behaviors.cancel_reminder) {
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
  const notices = current.reminder_notices || [];
  if (notices.length) add(past, 'h3', 'Recent reminders');
  for (const entry of [...notices].reverse()) {
    add(past, 'p', new Date(entry.occurred_at * 1000).toLocaleTimeString() + ' · ' + entry.message);
  }
  $('new-reminder').hidden = !catalog.behaviors.set_reminder;
  $('reminders').showModal();
}

// Search is a cancellable run. Only an explicit selection or collection play starts audio.
let musicSearch, musicPlayer, searchName, catalogName;
const kind = $('music-kind'), items = $('music-items'), submit = $('music-search').querySelector('button');
const song = $('song'), period = $('music-period'), limit = $('music-limit'), volume = $('music-volume');
function configureMusic(spec) {
  musicPlayer = spec;
  searchName = spec.dependencies.results.search_id;
  const search = catalog.behaviors[searchName].interface.arguments.properties;
  const fields = spec.interface.arguments.properties;
  catalogName = search.type.title;
  $('music-player').textContent = fields.source.title + ' on the local speaker';
  kind.replaceChildren(...search.type.enum.map(type => new Option(label(type), type)));
  kind.value = search.type.default;
  song.maxLength = search.query.maxLength;
  period.replaceChildren(...fields.time_range.oneOf.map(({title, const:value}) => new Option(title, value)));
  for (const [input, field] of [[limit, fields.limit], [volume, fields.volume]]) {
    input.min = field.minimum;
    input.max = field.maximum;
  }
  volume.value = '';
  const repeat = $('music-repeat');
  repeat.replaceChildren(...fields.repeat.enum.map(mode => new Option(label(mode), mode)));
  repeat.value = fields.repeat.default;
  $('music-shuffle').checked = fields.shuffle.default;
  $('sway').closest('label').hidden = !fields.sway;
  $('sway').checked = !!fields.sway?.default;
  resetMusic();
  $('music').showModal();
}
function resetMusic() {
  stopSearch();
  items.replaceChildren();
  const args = musicPlayer.interface.arguments;
  const rule = args.anyOf.find(branch => branch.properties.source.const === kind.value)?.properties;
  const personal = !!rule?.limit, mine = kind.value === 'my_playlists';
  period.disabled = !rule?.time_range;
  period.closest('label').hidden = period.disabled;
  if (!period.disabled) period.value = rule.time_range.default;
  limit.disabled = !personal;
  limit.closest('label').hidden = !personal;
  if (personal) limit.value = rule.limit.default;
  song.hidden = personal;
  song.required = !personal && !mine;
  song.placeholder = mine ? 'Filter your playlists (optional)' : 'Search ' + kind.value + 's';
  submit.textContent = personal ? 'Play collection' : mine ? 'Find playlists' : 'Search ' + catalogName;
  $('music-status').textContent = personal ? 'Play up to the selected number of songs.' : '';
}
kind.onchange = resetMusic;
function stopSearch() {
  const request = musicSearch;
  musicSearch = null;
  submit.disabled = false;
  $('stop-search').hidden = true;
  if (request?.id) api('actions/cancel_run', {run_id:request.id}).catch(error => notify(error.message));
}
$('music').onclose = stopSearch;
$('stop-search').onclick = () => {
  stopSearch();
  $('music-status').textContent = 'Search stopped.';
};
function play(args) {
  if (!volume.reportValidity()) return;
  if (volume.value !== '') args.volume = volume.valueAsNumber;
  args.repeat = $('music-repeat').value;
  args.shuffle = $('music-shuffle').checked;
  if (musicPlayer.interface.arguments.properties.sway) args.sway = $('sway').checked;
  $('music').close();
  command('run_behavior', {name:musicPlayer.name, arguments:args});
}
$('music-search').onsubmit = async event => {
  event.preventDefault();
  if (musicSearch) return;
  if (!limit.disabled) {
    if (!limit.reportValidity()) return;
    const options = {source:kind.value, limit:limit.valueAsNumber};
    if (!period.disabled) options.time_range = period.value;
    play(options);
    return;
  }
  const args = {type:kind.value};
  if (song.value.trim()) args.query = song.value.trim();
  else if (song.required) return;
  const request = musicSearch = {};
  items.replaceChildren();
  $('music-status').textContent = 'Searching ' + catalogName + '…';
  submit.disabled = true;
  $('stop-search').hidden = false;
  try {
    let run = await api('actions/run_behavior', {name:searchName, arguments:args});
    request.id = run.run_id;
    if (request !== musicSearch) {
      if (run.status === 'RUNNING') await api('actions/cancel_run', {run_id:request.id});
      return;
    }
    while (run.status === 'RUNNING') {
      await new Promise(resolve => setTimeout(resolve, 180));
      if (request !== musicSearch) return;
      run = await api('runs/' + request.id);
    }
    if (request !== musicSearch) return;
    if (run.status !== 'SUCCESS') throw Error(run.detail || label(run.reason));
    const matches = run.result.items;
    $('music-status').textContent = matches.length ? 'Choose an item to play.' : 'No playable matches found.';
    for (const item of matches) {
      const button = add(items, 'button');
      button.append(icon('play'));
      const info = add(button,'span');
      add(info,'strong',item.title);
      add(info,'small',item.subtitle || label(item.type));
      button.onclick = () => play({source:'selection', search_id:run.run_id, item_id:item.id});
    }
  } catch (error) {
    if (request === musicSearch) $('music-status').textContent = error.message;
  } finally {
    if (request === musicSearch) {
      request.id = null;
      stopSearch();
    }
  }
};

function buildLibrary() {
  $('actions').replaceChildren();
  const players = Object.values(catalog.behaviors).filter(s =>
    s.presentation?.form === 'music_picker' && s.dependencies.results.search_id);
  const searches = new Set(players.map(s => s.dependencies.results.search_id));
  const actions = Object.values(catalog.behaviors).filter(s =>
    !searches.has(s.name) && s.activation.triggers.some(t => t.kind === 'explicit'));
  $('count').textContent = actions.length;
  const groups = new Map();
  for (const spec of actions.sort((a,b) => a.name.localeCompare(b.name))) {
    const group = spec.presentation?.group || 'Actions';
    if (!groups.has(group)) {
      const section = add($('actions'),'section');
      add(section,'h3',group);
      groups.set(group,section);
    }
    const title = behaviorTitle(spec.name);
    const row = add(groups.get(group),'div','','action');
    row.dataset.name = spec.name;
    const run = args => command('run_behavior',{name:spec.name, arguments:args});
    const options = () => {
      if (players.includes(spec)) {
        configureMusic(spec);
      } else if (spec.name === 'cancel_reminder' && catalog.behaviors.list_reminders) {
        command('run_behavior', {name:'list_reminders', arguments:{}});
      } else configure(spec,run);
    };
    const launch = add(row,'button','','launch');
    launch.title = spec.description || title;
    launch.append(icon(spec.presentation?.icon),title + (spec.interface.accepts_empty ? '' : '…'));
    if (spec.interface.accepts_empty) {
      launch.append(icon('play'));
      launch.onclick = () => run({});
      if (Object.keys(spec.interface.arguments.properties || {}).length || spec.interface.arguments.additionalProperties !== false) {
        const more = add(row,'button','','more');
        more.title = 'Options for ' + title;
        more.setAttribute('aria-label',more.title);
        more.append(icon('more'));
        more.onclick = options;
      }
    } else {
      launch.setAttribute('aria-haspopup','dialog');
      launch.onclick = options;
    }
  }
  $('filter').oninput = () => {
    const query = $('filter').value.trim().toLowerCase().replaceAll('_',' ');
    for (const row of document.querySelectorAll('.action')) {
      row.hidden = !row.textContent.toLowerCase().includes(query);
    }
    for (const section of groups.values()) section.hidden = !section.querySelector('.action:not([hidden])');
    $('no-results').hidden = !!$('actions').querySelector('.action:not([hidden])');
  };
  $('filter').oninput();
  enableActions(false);
}
function enableActions(enabled, blocked = []) {
  for (const row of $('actions').querySelectorAll('.action')) {
    const unavailable = !enabled || blocked.includes(row.dataset.name);
    for (const button of row.querySelectorAll('button')) button.disabled = unavailable;
  }
  $('parameters').querySelector('.primary').disabled = !enabled || blocked.includes($('options').dataset.name);
}

function renderResources(active, resources) {
  const list = $('resources');
  list.replaceChildren();
  const keys = new Set(Object.values(catalog.providers).flatMap(provider => provider.resources));
  for (const key of Object.keys(resources)) keys.add(key);
  for (const key of keys) {
    const owners = Object.entries(resources[key] || {});
    const row = add(list,'div','','resource' + (owners.length ? ' busy' : ''));
    add(row,'i','','dot');
    add(row,'code',key);
    const names = owners.map(([id]) => active.find(run => run.run_id === id)?.name || id.slice(0,8));
    add(row,'span',names.join(', ') || 'Free');
    row.title = owners.map(([id,mode],i) => names[i] + ' · ' + mode + ' · ' + id.slice(0,8)).join('\n');
  }
  if (!keys.size) add(list,'p','No resources','muted');
}

const eventNames = {
  validating:'Validating arguments', acquiring:'Acquiring resources', preparing:'Preparing',
  running:'Running', finalizing:'Finalizing', terminated:'Terminated',
  lent:'Resources lent', returned:'Resources returned'
};
function duration(ms) {
  if (ms < 1000) return ms + ' ms';
  return (ms / 1000).toFixed(2) + ' s';
}
function renderRun(parent, run, expanded) {
  const active = run.status === 'RUNNING';
  const service = catalog.launch.includes(run.name);
  const state = run.paused ? 'PAUSED' : active ? run.phase : run.status;
  const row = add(parent,'div','','entry ' + state);
  const details = add(row,'details');
  details.dataset.id = run.run_id;
  details.open = expanded;
  const summary = add(details,'summary');
  add(summary,'span','','dot');
  const name = add(summary,'span',behaviorTitle(run.name),'name');
  const meta = add(name,'small');
  const time = new Date(run.started_at_unix * 1000);
  add(meta,'time',time.toTimeString().slice(0,8)).title = time.toLocaleString();
  meta.append(' · ' + (service ? 'Service' : run.parent_run_id ? 'Child' : active ? label(state.toLowerCase()) : duration(run.event_ms.at(-1))));
  if (run.suspension_reason) meta.append(run.suspension_reason === 'voluntary' ? ' · Voluntary' : ' · Resource loan');
  add(summary,'span',state === 'SUCCESS' ? 'Completed' : label(state.toLowerCase()),'badge');
  summary.append(icon('down'));
  const info = add(details,'div','','run-info');
  const identity = add(info,'p', label(run.trigger) + ' · Run ');
  const id = add(identity,'code', run.run_id.slice(0,8));
  id.title = run.run_id;
  if (run.source_run_id) identity.append(' · Source ' + run.source_run_id.slice(0,8));
  if (run.trigger_event) identity.append(' · ' + label(run.trigger_event));
  if (run.call_id) identity.append(' · Call ' + run.call_id);
  if (run.parent_run_id) identity.append(' · Parent ' + run.parent_run_id.slice(0,8));
  if (run.child_run_ids.length) add(info,'p','Children · ' + run.child_run_ids.map(x => x.slice(0,8)).join(', '));
  const declared = catalog.behaviors[run.name];
  const resources = run.resources;
  for (const [key, mode] of Object.entries(resources.held)) {
    const lender = resources.borrowed_from[key];
    add(info,'code',key + ' · ' + mode + (lender ? ' · borrowed from ' + lender.name : '')).style.display = 'block';
  }
  for (const [key, peer] of Object.entries(resources.lent_to)) {
    const lender = resources.borrowed_from[key];
    add(info,'p',key + (lender ? ' · borrowed from ' + lender.name : '') + ' · lent to ' + peer.name);
  }
  for (const op of declared.dependencies.operations)
    if (!op.resolved.available) add(info,'p',op.name + ' · unavailable on adapter');
  for (const [name, group] of Object.entries(declared.resources.optional)) {
    const held = resources.optional_held.includes(name);
    add(info,'p','Optional · ' + name + (held ? ' · held' : ' · unheld'));
    if (Object.hasOwn(resources.optional_errors, name))
      add(info,'p','Effect failed · ' + resources.optional_errors[name],'error');
    if (!held) for (const [key,mode] of Object.entries(group)) add(info,'code',key + ' · ' + mode).style.display = 'block';
  }
  const timeline = add(info,'ol','','timeline');
  run.events.forEach((event,index) => {
    const step = add(timeline,'li',eventNames[event] || label(event));
    add(step,'time','+' + duration(run.event_ms[index]));
  });
  if (run.failure_phase) add(info,'p',label(run.category.toLowerCase()) + ' during ' + run.failure_phase.toLowerCase(),'error');
  if (run.detail && run.detail !== run.reason) add(info,'p',run.detail,'error');
  if (run.status === 'FAILED') add(row,'p',label(run.reason),'run-info error');
  if (active && !run.parent_run_id && !service) {
    const stop = add(row,'button','Stop','stop');
    stop.prepend(icon('stop'));
    stop.disabled = ['FINALIZING','RECOVERING'].includes(run.phase);
    stop.onclick = () => command('cancel_run',{run_id:run.run_id});
    row.prepend(stop);
  }
  if (run.result_mime_type === 'image/png' && run.status === 'SUCCESS' && current.mode === 'awake') {
    const view = add(row,'button','View frame','view');
    view.onclick = async () => {
      try { showFrame(await api('runs/' + run.run_id)); }
      catch (error) { notify(error.message); }
    };
  }
}

let current;
let lastActivity = -Infinity;
function activity() {
  if (current?.sleep_enabled && current.mode === 'awake' && performance.now() - lastActivity >= 1000) {
    lastActivity = performance.now();
    api('actions/activity', {}).catch(error => notify(error.message));
  }
}
document.addEventListener('pointerdown', activity);
document.addEventListener('keydown', activity);
function renderTrace() {
  if (!current) return;
  const {active,history} = current;
  const filter = $('scope').value;
  const open = new Map([...$('feed').querySelectorAll('details')].map(d => [d.dataset.id,d.open]));
  const focused = document.activeElement.closest('#feed details')?.dataset.id;
  $('active-group').hidden = ['recent','failed'].includes(filter);
  $('recent-group').hidden = filter === 'active';
  $('active-count').textContent = active.length;
  $('runs').replaceChildren();
  $('recent').replaceChildren();
  const runs = [...active].reverse();
  const recent = history.filter(run => filter !== 'failed' || run.status === 'FAILED');
  runs.forEach((run,i) => renderRun($('runs'),run,open.get(run.run_id) ?? (i === 0 && !history.length && runs.length === 1)));
  recent.forEach((run,i) => renderRun($('recent'),run,open.get(run.run_id) ?? (i === 0 && run.status === 'FAILED')));
  if (!runs.length) add($('runs'),'p','No active runs','muted');
  if (!recent.length) add($('recent'),'p',filter === 'failed' ? 'No failures in recent runs' : 'Finished runs will appear here.','muted');
  if (focused) {
    const target = [...$('feed').querySelectorAll('details')].find(d => d.dataset.id === focused);
    target?.querySelector('summary').focus({preventScroll:true});
  }
}
$('scope').onchange = renderTrace;

let signature;
function health(text, tone, detail = '') {
  if ($('health').textContent !== text) $('health').textContent = text;
  $('health').className = tone;
  $('notice').hidden = !detail;
  if ($('notice').textContent !== detail) $('notice').textContent = detail;
}
async function refresh() {
  try {
    const state = await api('state?pose=0');
    if (!catalog || catalog.catalog_id !== state.catalog_id || signature === null) {
      enableActions(false);
      const nextCatalog = await api('actions');
      if (state.catalog_id !== nextCatalog.catalog_id) throw Error('Controller restarting');
      if (catalog?.catalog_id !== nextCatalog.catalog_id) {
        $('filter').value = '';
        $('scope').value = 'all';
        $('feed').scrollTop = 0;
        $('capture').close();
        $('reminders').close();
        $('music').close();
        $('options').close();
        $('message').hidden = true;
      }
      catalog = nextCatalog;
      $('robot').textContent = [catalog.robot_id,catalog.config].filter(Boolean).join('/');
      buildLibrary();
      views.setup(catalog.visualizations, catalog.camera_preview ? catalog.catalog_id : null);
    }
    const next = JSON.stringify(state);
    if (signature !== next) {
      health(label(state.health.toLowerCase()),state.ready ? (state.health === 'READY' ? 'ready' : '') : 'error',state.fault || '');
      const resting = state.mode && state.mode !== 'awake';
      if (resting) {
        $('options').close();
        $('reminders').close();
        $('music').close();
        $('capture').close();
        $('snapshot').removeAttribute('src');
        $('download').removeAttribute('href');
        if (state.ready) health(state.mode === 'asleep' ? (state.rest_reason === 'nap' ? 'Napping' : 'Sleeping') : label(state.mode), '');
      } else if (state.ready && state.temporary_wake) health('Awake temporarily', '');
      $('wake').hidden = !state.ready || !resting || state.mode === 'waking';
      enableActions(state.ready && !resting, state.blocked_actions);
      const previous = current?.reminder_notices?.at(-1);
      const notices = state.reminder_notices || [];
      if (current?.catalog_id === state.catalog_id && notices.at(-1)?.occurred_at !== previous?.occurred_at) {
        notify(notices.filter(n => !previous || n.occurred_at > previous.occurred_at).map(n => n.message).join(' · '));
      }
      current = state;
      renderResources(state.active,state.resources);
      renderTrace();
      for (const row of document.querySelectorAll('.action')) {
        row.classList.toggle('running', state.active.some(run => run.name === row.dataset.name));
      }
      signature = next;
    }
  } catch (error) {
    signature = null;
    health('Offline','error',error.message + ' · Retrying connection…');
    enableActions(false);
  }
  setTimeout(refresh,signature ? 140 : 1200);
}
refresh();
