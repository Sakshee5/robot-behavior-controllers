import {$} from '../dom.js';

export function showFrame(run) {
  $('snapshot').src = $('download').href = 'data:image/png;base64,' + run.result.data_base64;
  $('download').download = 'frame-' + run.run_id.slice(0,8) + '.png';
  if (!$('capture').open) $('capture').showModal();
}
