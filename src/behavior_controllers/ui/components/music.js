import {$, add, label} from '../dom.js';
import {field, fields} from '../fields.js';

export function musicControls(container, spec) {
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

export function createMusicPicker({api, command, icon, notify}) {
  // Search is a cancellable run. Only an explicit selection or collection play starts audio.
  let musicSearch, musicPlayer, searchName, catalogName;
  const kind = $('music-kind'), items = $('music-items'), submit = $('music-search').querySelector('button');
  const song = $('song'), period = $('music-period'), limit = $('music-limit'), volume = $('music-volume');
  function configureMusic(spec, behaviors) {
    musicPlayer = spec;
    searchName = spec.dependencies.results.search_id;
    const search = behaviors[searchName].interface.arguments.properties;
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

  return configureMusic;
}
