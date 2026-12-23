import {$, add} from '../dom.js';

export function showLocation({pose, nearest, distance_m, at}, notify) {
  const location = nearest ? (at ? 'At ' + nearest : distance_m.toFixed(2) + ' m from ' + nearest) : 'Robot';
  notify(location + ' · X ' + pose.x.toFixed(2) + ' · Y ' + pose.y.toFixed(2) + ' · yaw ' + pose.yaw.toFixed(2));
}

export function showPlaces(names, behaviors, command) {
  const list = $('saved-places');
  list.replaceChildren();
  if (!names.length) add(list,'p','No places saved on this map.');
  for (const name of names) {
    const row = add(list,'article');
    add(row,'strong',name);
    if (behaviors.go_to_place) {
      const go = add(row,'button','Go to ' + name);
      go.onclick = () => {
        $('places').close();
        command('run_behavior', {name:'go_to_place', arguments:{name}});
      };
    }
  }
  $('places').showModal();
}
