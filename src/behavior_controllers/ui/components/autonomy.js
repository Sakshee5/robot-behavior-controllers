import {$, add, label} from '../dom.js';

const percent = value => Math.round(value * 100) + '%';
let last;

export function showAutonomy(brain) {
  $('brain').hidden = !brain;
  const signature = JSON.stringify(brain);
  if (!brain || signature === last) return;
  last = signature;
  const energy = percent(brain.energy);
  $('energy').value = brain.energy;
  $('energy-value').textContent = energy;
  $('brain-activity').textContent = brain.activity ? label(brain.activity) : 'Resting';
  const owner = brain.autonomous ? 'Autonomous' : brain.activity ? 'Foreground' : 'Idle';
  $('brain-owner').textContent = brain.autonomous ? owner + ' · ' + brain.remaining_s + 's left' : owner;
  const latest = brain.history[0];
  const source = latest?.stimulus && latest.reason === brain.reason ? label(latest.stimulus) + ' · ' : '';
  $('brain-reason').textContent = source + brain.reason;
  const options = $('motivations');
  options.replaceChildren();
  for (const item of brain.options) {
    const row = add(options, 'div', '', 'motivation');
    add(row, 'strong', label(item.name));
    const wait = item.cooldown_s > 0 && item.state !== 'Active' ? ' · ' + item.cooldown_s + 's' : '';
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
