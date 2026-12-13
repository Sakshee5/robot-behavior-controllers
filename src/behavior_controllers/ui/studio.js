import {configure, label} from './arguments.js';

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
  acknowledge: 'M4 6v6a5 5 0 0 0 5 5h11m-5-5 5 5-5 5 M9 3l4 4 7-5',
  capture_frame: 'M3 7h4l2-3h6l2 3h4v13H3z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  follow_object: 'M8 3H3v5m13-5h5v5M3 16v5h5m8 0h5v-5 M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  dance: 'M9 18V5l12-2v13M9 18a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0M21 16a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0',
};

function icon(key) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svg.namespaceURI, 'path');
  path.setAttribute('d', paths[key] || paths.activity);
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
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)
  } : {});
  const result = await response.json();
  if (!response.ok) throw Error(result.error || response.statusText);
  return result;
}

let catalog;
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
    if ($('workspace').dataset.focus) focusView(null);
  }
});

// Actual rendering stays in the SDK, including the calibrated camera overlays.
function sendViewer(data) {
  if (catalog?.viewer_url) $('sim').contentWindow.postMessage(data, new URL(catalog.viewer_url).origin);
}
function positionViewer() {
  const frame = $('sim').getBoundingClientRect();
  function bounds(element) {
    const {left,top,width,height} = element.getBoundingClientRect();
    return {left:left-frame.left, top:top-frame.top, width, height};
  }
  const cameraOnly = $('workspace').classList.contains('camera-only');
  sendViewer({type:'viewer-layout', stage:bounds($('stage')), camera:bounds(cameraOnly ? $('stage') : $('frame'))});
}
function focusView(target) {
  const workspace = $('workspace');
  if (!target || workspace.dataset.focus === target) delete workspace.dataset.focus;
  else workspace.dataset.focus = target;
  workspace.scrollTop = 0;
  for (const id of ['stage','camera']) {
    const active = workspace.dataset.focus === id;
    const button = $('expand-' + id);
    button.title = active ? 'Restore layout' : 'Expand ' + (id === 'stage' ? 'simulator' : 'camera');
    button.setAttribute('aria-label', button.title);
    button.replaceChildren(icon(active ? 'shrink' : 'expand'));
  }
}
$('expand-stage').onclick = () => focusView('stage');
$('expand-camera').onclick = () => focusView('camera');
$('reset').onclick = () => sendViewer({type:'reset-view'});

function setupViewer() {
  if (!catalog.viewer_url) {
    $('workspace').classList.add('controls-only');
    return;
  }
  const streams = Object.values(catalog.providers).flatMap(provider => Object.keys(provider.streams));
  const camera = streams.some(key => ['camera.rgb','camera.rgbd'].includes(key));
  const lamp = streams.includes('lamp.state');
  $('camera').hidden = !camera || !lamp;
  $('workspace').classList.toggle('camera-only',camera && !lamp);
  $('sim').hidden = false;
  $('sim').onload = positionViewer;
  $('sim').src = catalog.viewer_url;
  const observer = new ResizeObserver(positionViewer);
  for (const id of ['stage','frame','sim']) observer.observe($(id));
}

const pending = new Set();
async function command(action, data) {
  const key = data.run_id || data.name;
  if (pending.has(key)) return;
  pending.add(key);
  try {
    const run = await api('actions/' + action, data);
    if (narrow.matches) collapse(true);
    if ($('workspace').dataset.focus) focusView(null);
    $('scope').value = 'all';
    $('feed').scrollTop = 0;
    renderTrace();
    if (run.result?.mime_type === 'image/png') showFrame(run);
    else notify(label(run.name) + ' · ' + label(run.reason || (data.run_id ? 'stopping' : run.phase.toLowerCase())));
  } catch (error) { notify(error.message); }
  finally { pending.delete(key); }
}

function buildLibrary() {
  const actions = Object.values(catalog.behaviors).filter(s => s.triggers.some(t => t.kind === 'explicit'));
  $('count').textContent = actions.length;
  const groups = new Map();
  for (const spec of actions.sort((a,b) => a.name.localeCompare(b.name))) {
    const dance = spec.name.startsWith('dance_');
    const group = dance ? 'Dances' : 'Actions';
    if (!groups.has(group)) {
      const section = add($('actions'),'section');
      add(section,'h3',group);
      groups.set(group,section);
    }
    const title = label(spec.name);
    const row = add(groups.get(group),'div','','action');
    row.dataset.name = spec.name;
    const run = args => command('run_behavior',{name:spec.name, arguments:args});
    const options = () => configure(spec,run);
    const launch = add(row,'button','','launch');
    launch.title = spec.description || title;
    launch.append(icon(dance ? 'dance' : spec.name),title + (spec.accepts_empty ? '' : '…'));
    if (spec.accepts_empty) {
      launch.append(icon('play'));
      launch.onclick = () => run({});
      if (Object.keys(spec.arguments.properties || {}).length || spec.arguments.additionalProperties !== false) {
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
function enableActions(enabled) {
  for (const button of $('actions').querySelectorAll('button')) button.disabled = !enabled;
  $('parameters').querySelector('.primary').disabled = !enabled;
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
  running:'Running', finalizing:'Finalizing', terminated:'Terminated', hold:'Holding position',
  resume:'Tracking resumed', lent:'Resources lent', returned:'Resources returned'
};
function duration(ms) {
  if (ms < 1000) return ms + ' ms';
  return (ms / 1000).toFixed(2) + ' s';
}
function renderRun(parent, run, expanded) {
  const active = run.status === 'RUNNING';
  const service = catalog.launch.includes(run.name);
  const state = active ? run.phase : run.status;
  const row = add(parent,'div','','entry ' + state);
  const details = add(row,'details');
  details.dataset.id = run.run_id;
  details.open = expanded;
  const summary = add(details,'summary');
  add(summary,'span','','dot');
  const name = add(summary,'span',label(run.name),'name');
  const meta = add(name,'small');
  const time = new Date(run.started_at_unix * 1000);
  add(meta,'time',time.toTimeString().slice(0,8)).title = time.toLocaleString();
  meta.append(' · ' + (service ? 'Service' : run.parent_run_id ? 'Child' : active ? label(state.toLowerCase()) : duration(run.event_ms.at(-1))));
  add(summary,'span',state === 'SUCCESS' ? 'Completed' : label(state.toLowerCase()),'badge');
  summary.append(icon('down'));
  const info = add(details,'div','','run-info');
  const identity = add(info,'p', label(run.trigger) + ' · Run ');
  const id = add(identity,'code', run.run_id.slice(0,8));
  id.title = run.run_id;
  if (run.parent_run_id) identity.append(' · Parent ' + run.parent_run_id.slice(0,8));
  if (run.child_run_ids.length) add(info,'p','Children · ' + run.child_run_ids.map(x => x.slice(0,8)).join(', '));
  const claims = Object.entries(catalog.behaviors[run.name]?.claims || {});
  for (const [key,mode] of claims) add(info,'code',key + ' · ' + mode).style.display = 'block';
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
  if (run.name === 'capture_frame' && run.status === 'SUCCESS') {
    const view = add(row,'button','View frame','view');
    view.onclick = async () => {
      try { showFrame(await api('runs/' + run.run_id)); }
      catch (error) { notify(error.message); }
    };
  }
}

let current;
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
    if (!catalog) {
      catalog = await api('actions');
      $('robot').textContent = catalog.robot_id;
      buildLibrary();
      setupViewer();
    }
    const state = await api('state?pose=0');
    const next = JSON.stringify(state);
    if (signature !== next) {
      health(label(state.health.toLowerCase()),state.ready ? (state.health === 'READY' ? 'ready' : '') : 'error',state.fault || '');
      enableActions(state.ready);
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
