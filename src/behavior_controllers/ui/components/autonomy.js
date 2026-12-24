import {$, add, label} from '../dom.js';

const percent = value => Math.round(value * 100) + '%';
let last;

export function showAutonomy(brain) {
  $('brain').hidden = !brain;
  const signature = JSON.stringify(brain);
  if (!brain || signature === last) return;
  last = signature;
  const drives = $('drives');
  drives.replaceChildren();
  for (const [name, value] of Object.entries(brain.drives)) {
    const row = add(drives, 'div', '', 'brain-line');
    add(row, 'span', label(name));
    const bar = add(row, 'progress');
    bar.max = 1;
    bar.value = value;
    bar.setAttribute('aria-label', label(name));
    add(row, 'b', percent(value));
  }
  const stops = $('suppressions');
  stops.hidden = !brain.suppressions.length;
  stops.replaceChildren();
  for (const {activity, by, remaining_s: left} of brain.suppressions) {
    const row = add(stops, 'div', '', 'brain-line');
    add(row, 'span', label(activity) + ' suppressed by ' + label(by));
    add(row, 'b', Math.floor(left / 60) + ':' + String(left % 60).padStart(2, '0'));
  }
  $('brain-activity').textContent = brain.activity ? label(brain.activity) : 'Resting';
  const owner = brain.origin ? label(brain.origin) + ' · ' + label(brain.authority) : 'Idle';
  $('brain-owner').textContent = owner;
  if (brain.remaining_s !== null && brain.authority === 'background') {
    $('brain-activity').textContent += ' · ' + brain.remaining_s + 's left';
  }
  const latest = brain.history[0];
  const source = latest?.stimulus && latest.reason === brain.reason ? label(latest.stimulus) + ' · ' : '';
  const step = brain.step ? 'Current step · ' + label(brain.step) : '';
  const reason = brain.activity && brain.authority !== 'background'
    ? 'Last decision · ' + source + brain.reason : source + brain.reason;
  $('brain-reason').textContent = step || reason;
  const options = $('motivations');
  options.replaceChildren();
  for (const item of brain.options) {
    const row = add(options, 'div', '', 'motivation');
    add(row, 'strong', label(item.name));
    const wait = item.cooldown_s > 0 && item.state === 'Cooling down' ? ' · ' + item.cooldown_s + 's' : '';
    add(row, 'span', item.state + wait);
    const bar = add(row, 'progress');
    bar.max = 1;
    bar.value = item.boredom;
    bar.setAttribute('aria-label', label(item.name) + ' boredom');
    add(row, 'small', percent(item.boredom) + ' bored');
  }
  const choices = Object.entries(brain.weights);
  $('weights').textContent = choices.length
    ? choices.map(([name, weight]) => label(name) + ' ' + weight.toFixed(2)).join('  ·  ')
    : 'Waiting for the first choice';
  const history = $('decisions');
  history.replaceChildren();
  for (const decision of brain.history) {
    const row = add(history, 'li');
    add(row, 'time', new Date(decision.at * 1000).toTimeString().slice(0, 8));
    add(row, 'span', (decision.stimulus ? label(decision.stimulus) + ' · ' : '') + decision.reason);
  }
}
