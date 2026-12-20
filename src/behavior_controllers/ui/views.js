async function cameraPreview(surface, catalogId) {
  const image = new Image();
  image.alt = 'Live camera preview';
  const status = document.createElement('span');
  status.className = 'camera-status';
  status.textContent = 'Connecting';
  surface.append(image, status);
  while (image.isConnected) {
    let delay = 500;
    if (!document.hidden && surface.clientWidth) {
      try {
        const response = await fetch('/api/v1/camera.jpg', {
          headers: {'X-Catalog-Id': catalogId}, signal: AbortSignal.timeout(2500)
        });
        if (!response.ok) throw Error('Camera unavailable');
        const url = URL.createObjectURL(await response.blob());
        try {
          image.src = url;
          await image.decode();
        } finally { URL.revokeObjectURL(url); }
        status.textContent = 'Live';
        delay = 80;
      } catch {
        image.removeAttribute('src');
        status.textContent = 'Camera unavailable';
      }
    }
    status.classList.toggle('live', image.hasAttribute('src'));
    await new Promise(resolve => setTimeout(resolve, delay));
  }
}

// Only shared embeds use the layout protocol. Regular HTML and images fit
// their panels directly and need no knowledge of Behavior Studio.
export function createViews(workspace, icon) {
  const primary = document.getElementById('primary');
  const secondary = document.getElementById('secondary');
  const panels = [primary, secondary];
  const selected = new Map();
  const embedded = new Map();
  const observer = new ResizeObserver(position);
  let shared;

  function position() {
    for (const [frame, slots] of embedded) {
      const rect = frame.getBoundingClientRect();
      const viewports = Object.create(null);
      for (const [key, surface] of slots) {
        const {left,top,width,height} = surface.getBoundingClientRect();
        viewports[key] = {left:left-rect.left, top:top-rect.top, width, height};
      }
      frame.contentWindow?.postMessage({type:'viewer-layout', viewports}, new URL(frame.src).origin);
    }
  }

  function focus(target) {
    if (target && workspace.dataset.focus !== target) workspace.dataset.focus = target;
    else delete workspace.dataset.focus;
    workspace.scrollTop = 0;
    for (const [panel, view] of selected) {
      const active = workspace.dataset.focus === panel.id;
      const button = panel.querySelector('.expand');
      button.title = active ? 'Restore layout' : 'Expand ' + view.title;
      button.setAttribute('aria-label',button.title);
      button.replaceChildren(icon(active ? 'shrink' : 'expand'));
    }
  }

  function embed(url, title) {
    const frame = document.createElement('iframe');
    frame.title = title;
    frame.setAttribute('sandbox','allow-scripts allow-same-origin');
    frame.referrerPolicy = 'no-referrer';
    frame.src = url;
    return frame;
  }

  function render() {
    observer.disconnect();
    embedded.clear();
    shared?.remove();
    shared = null;
    const [a,b] = selected.values();
    if (a?.viewport && b?.viewport && a.url === b.url) {
      shared = embed(a.url, a.title + ' · ' + b.title);
      shared.className = 'shared';
      workspace.prepend(shared);
      observer.observe(shared);
    }
    for (const [panel, view] of selected) {
      const surface = panel.querySelector('.surface');
      surface.replaceChildren();
      panel.classList.toggle('overlay', !!shared && panel === primary);
      const heading = panel.querySelector('h2');
      heading.replaceChildren(icon(view.icon || (view.type === 'image' ? 'image' : 'box')), view.title);
      const hint = panel.querySelector('.hint');
      hint.hidden = !view.hint;
      if (view.hint) hint.replaceChildren(icon('mouse'),view.hint);

      const reset = panel.querySelector('.reset');
      reset.replaceChildren(icon('reset'));
      reset.hidden = !view.controls?.includes('reset_view');
      reset.onclick = null;
      if (view.type === 'camera') {
        cameraPreview(surface, view.catalogId);
      } else if (view.type === 'image') {
        const image = document.createElement('img');
        image.alt = view.title;
        image.onerror = () => image.replaceWith('Image unavailable');
        image.src = view.url;
        surface.append(image);
      } else {
        const frame = shared || embed(view.url,view.title);
        const send = data => frame.contentWindow?.postMessage(data,new URL(view.url).origin);
        if (view.viewport) {
          if (!embedded.has(frame)) embedded.set(frame,new Map());
          embedded.get(frame).set(view.viewport,surface);
          frame.onload = position;
          observer.observe(surface);
        }
        if (!shared) surface.append(frame);
        reset.onclick = () => send({type:'reset-view', viewport:view.viewport});
      }
    }
    focus(null);
  }

  function setup(views, catalogId) {
    if (catalogId) views = [...views, {
      type:'camera', title:'Camera preview', icon:'video', placement:'secondary', catalogId
    }];
    selected.clear();
    let main = views.filter(view => view.placement === 'primary');
    const extras = views.filter(view => view.placement === 'secondary');
    if (!main.length && extras.length) main = [extras.shift()];
    workspace.classList.toggle('controls-only', !views.length);
    for (const panel of panels) {
      const options = panel === primary ? main : extras;
      panel.hidden = !options.length;
      panel.replaceChildren();
      if (panel.hidden) continue;
      panel.append(document.getElementById('view-template').content.cloneNode(true));
      selected.set(panel, options[0]);
      panel.querySelector('.expand').onclick = () => focus(panel.id);
      const chooser = panel.querySelector('select');
      chooser.hidden = options.length === 1;
      if (!chooser.hidden) {
        panel.querySelector('h2').hidden = true;
        chooser.setAttribute('aria-label','Choose ' + panel.id + ' view');
        for (const option of options) chooser.add(new Option(option.title,option.id));
        chooser.onchange = () => {
          selected.set(panel, options[chooser.selectedIndex]);
          render();
        };
      }
    }
    render();
  }

  return {setup, focus};
}
