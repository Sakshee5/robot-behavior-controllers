"use strict";

const $ = id => document.getElementById(id);
const {robot, config, entries, matrix} = JSON.parse($("catalog").textContent);
const specs = Object.values(entries);
const initial = entries.follow_object || specs.find(s => s.execution.composition || s.lifecycle.setup) || specs[0];
const capitalize = text => text.charAt(0).toUpperCase() + text.slice(1);
const readable = name => name.replaceAll("_", " ").replaceAll(".", " ");
const title = s => s.presentation.title || capitalize(readable(s.name));
const keys = Object.keys;
const pairs = Object.entries;
const privateChild = s => s.activation.triggers.every(t => t.kind === "child");
const onDemand = s => s.activation.triggers.some(t => t.kind === "explicit");
const stepPhase = {setup:"preparing", execution:"running", cleanup:"finalizing", recovery:"recovering"};
const href = path => "#flow/" + path.map(encodeURIComponent).join("/");
const route = s => href([s.name, "validating"]);

function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  node.className = cls;
  node.append(...children);
  return node;
}

function link(label, url, cls = "link") {
  const node = el("a", cls, label);
  node.href = url;
  return node;
}

const heading = text => el("h3", "", text);
const note = text => el("p", "", text);
const icons = {
  bolt: "M14 2 4 14h7l-1 8 10-12h-7z",
  diamond: "M12 2 22 12 12 22 2 12ZM9 12l2 2 4-4",
  cube: "M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5m-9 5v10",
  share: "M3 7h17l-4-4m4 4-4 4M21 17H4l4-4m-4 4 4 4",
  again: "M4 10a8 8 0 1 1 1 7M4 4v6h6",
  back: "m15 6-6 6 6 6",
  up: "M6 18 18 6M7 6h11v11",
  light: "M9 18h6m-5 3h4M9 15c0-2-4-3-4-7a7 7 0 0 1 14 0c0 4-4 5-4 7Z",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  voice: "M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0ZM5 11a7 7 0 0 0 14 0m-7 7v4",
  moon: "M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z",
  play: "M6 4 19 12 6 20Z",
  finish: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M8 12l3 3 5-6",
  check: "M4 12l5 5L20 6",
  camera: "M3 7h4l2-3h6l2 3h4v13H3z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  target: "M8 3H3v5m13-5h5v5M3 16v5h5m8 0h5v-5 M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  music: "M9 18V5l12-2v13M9 18a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0M21 16a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0",
  detect: "M2 12q10-16 20 0-10 16-20 0Z M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  home: "M3 11l9-8 9 8 M5 10v10h14V10",
  step: "M2 12h5l3-9 4 18 3-9h5",
  branch: "M5 4v12q0 3 3 3h11m-4-4 4 4-4 4M5 6h14m-4-4 4 4-4 4",
  nod: "M3 21h10M8 21l-5-9 8-6",
};

function icon(key) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  function draw(d) {
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  draw(Object.hasOwn(icons, key) ? icons[key] : icons.step);
  if (key === "nod") draw("M11 6l4-3 5 2-6 8-3-4zM18 11l2 2m-4 1 1 2m3-8 2 1");
  return svg;
}

function symbol(s) {
  const groups = {Reminders:"clock", Light:"light", Gestures:"nod", Poses:"home", Rest:"moon"};
  const names = {detect_objects:"detect", detect_face:"detect", neutral:"home", point_at_object:"target",
    scheduler:"clock", voice_session:"voice", greet_person:"nod", set_light:"light"};
  return s.presentation.icon || names[s.name] || groups[s.presentation.group] || "step";
}

function button(label, action, cls = "", image) {
  const item = el("button", cls, label);
  if (image) item.prepend(icon(image));
  item.onclick = action;
  return item;
}

function peer(name, url = null) {
  if (!Object.hasOwn(entries, name)) return readable(name);
  const item = link(title(entries[name]), url || route(entries[name]), "peer");
  item.append(icon("up"));
  return item;
}

function library(selected) {
  const query = $("filter").value.trim().toLowerCase();
  const results = specs.filter(s => (title(s) + " " + s.name).toLowerCase().includes(query));
  const nav = $("library");
  nav.replaceChildren();
  function add(s) {
    const item = link(icon(symbol(s)), route(s), "item");
    item.append(title(s));
    if (s === selected) item.setAttribute("aria-current", "page");
    nav.append(item);
  }
  for (const [group, matches] of [
    ["On demand", onDemand],
    ["Automatic", s => !privateChild(s) && !onDemand(s)],
    ["Child only", privateChild],
  ]) {
    const members = results.filter(matches);
    if (!members.length) continue;
    nav.append(heading(group));
    for (const s of members) add(s);
  }
  if (!nav.childElementCount) nav.append(note("No matching behaviors"));
}

function tree(step, path) {
  if (!step.kind) {
    const child = peer(step.name, href([...path, step.name, "validating"]));
    const info = [];
    if (step.forward_arguments) info.push("Forward parent arguments");
    for (const [key, ref] of pairs(step.inputs))
      info.push(key + " ← " + [ref.source, ...ref.path].join("."));
    if (step.save_as) info.push("Save result as " + step.save_as);
    if (step.on_failure === "continue") info.push("Continue on failure");
    return el("div", "child", child, ...info.map(note));
  }
  const condition = step.condition?.reason || "";
  const when = {needs_neutral:"the lamp isn’t neutral", moved:"the lamp moved", waking:"waking up"};
  const labels = {
    sequence:"In order", parallel:"Together, all must succeed", race:"First success wins",
    fallback:"Try in order until one succeeds", when:"If " + (when[condition] || readable(condition)),
    retry:"Up to " + step.limit + " attempts", loop:"While " + readable(condition) + " (up to " + step.limit + ")",
  };
  return el("div", "children", note(labels[step.kind]), ...step.steps.map(part => tree(part, path)));
}

function question(s, {reason}) {
  const c = s.configuration.values;
  const fresh = c.fresh_s;
  const questions = {
    not_neutral:"Is the lamp in its neutral pose?",
    stale_detections:fresh == null ? "Are detections fresh?" : "Are detections at most " + fresh + " s old?",
    target_unavailable:"Is the selected object in view?", ambiguous_target:"Is there at most one match?",
    target_lost:c.lost_s == null ? "Is the original track still available?" :
      "Was the original target seen within " + c.lost_s + " s?",
    detector_stalled:c.max_scene_age_s == null ? "Is the detector still updating?" :
      "After the first frame, is the scene at most " + c.max_scene_age_s + " s old?",
    stale_face:c.max_age_s == null ? "Is the face data fresh?" : "Is the face data at most " + c.max_age_s + " s old?",
    face_unavailable:"Is a face in view?", ambiguous_face:"Is there just one face?",
    stale_idle_period:"Has motion stayed free since the idle request?",
  };
  // Unknown reasons describe failures, so avoid guessing their polarity.
  return Object.hasOwn(questions, reason) ? questions[reason] : "Did the check pass without “" + readable(reason) + "”?";
}

const resource = key => ({
  "camera.rgb":"Camera", "lamp.motion":"Lamp motion", "lamp.led":"Light",
  "audio.output":"Speaker", "audio.input":"Microphone",
})[key] || capitalize(readable(key));
const resources = names => names.map(resource).join(", ");
const ready = s => s.dependencies.services.map(d => d.name);

function action(s) {
  if (s.name.startsWith("dance_")) return "Move and flash the light in time with the music";
  const actions = {
    acknowledge:"Nod the shade and return to the starting angle", blink:"Flash the light, then restore brightness",
    follow_object:"Keep the beam aimed at the moving object", point_at_object:"Aim at the selected object and hold briefly",
    detect_objects:"Update object tracks as camera frames arrive", detect_face:"Look for faces and signal new encounters",
    voice_session:"Listen, respond and request actions", play_music:"Play the selected recording",
    capture_frame:"Take a fresh snapshot", rest:"Pause camera and voice during sleep",
    scheduler:"Watch for idle time, sleep and reminders", search_music:"Find matching recordings",
    set_light:"Change brightness or color", cancel_reminder:"Cancel the selected reminder",
    set_reminder:"Save the message and schedule", list_reminders:"List reminders in delivery order",
  };
  return actions[s.name] || s.description?.split(". ")[0] || title(s);
}

function sources(t) {
  return t.source ? [t.source] : specs.filter(s => Object.hasOwn(s.communication.emits, t.event)).map(s => s.name);
}

function links(label, names) {
  return el("div", "relation", el("small", "", label), el("div", "peers", ...names.map(name => peer(name))));
}

function disclosure(cls, image, label, count, ...items) {
  const summary = el("summary", "", icon(image), label);
  if (count) summary.append(el("span", "count", String(count)));
  return el("details", cls, summary, ...items);
}

// Keep trigger sources separate from events received by an already running behavior.
function triggers(s, parent, phase) {
  const paths = [];
  for (const t of s.activation.triggers) {
    if (parent && t.kind !== "child") continue;
    if (t.kind === "event") {
      const senders = sources(t);
      const source = senders.length ? el("div", "peers", ...senders.map(name => peer(name))) : "Event";
      paths.push(el("div", "source", source, el("span", "next", "→"), el("span", "event", t.event)));
      paths.at(-1).dataset.start = t.event;
    } else if (t.kind === "child") {
      for (const [name, field] of s.callers) {
        if (parent && (parent !== name || phase !== stepPhase[field])) continue;
        const url = href([name, stepPhase[field], s.name, "validating"]);
        paths.push(el("div", "source", peer(name), el("span", "next", "→"),
          parent ? capitalize(field) : link("As " + field + " step", url, "peer")));
      }
    } else {
      paths.push(el("div", "source", icon(t.kind === "launch" ? "bolt" : "play"),
        t.kind === "launch" ? "Controller startup" : "Explicit request"));
      paths.at(-1).dataset.start = t.kind;
    }
  }
  const layout = paths.length === 2 ? "pair" : paths.length > 2 ? "many" : "single";
  const block = disclosure("triggers " + layout, "branch", "Triggers", paths.length, el("div", "sources", ...paths));
  block.open = true;
  return block;
}

function branch(stage, side, kind, label, count, ...items) {
  const image = {loan:"share", stop:"bolt", resource:"cube", event:"branch"}[kind];
  const block = disclosure("branch " + kind, image, label, count, ...items);
  stage[side].append(block);
  return block;
}

// Each path shows the resource and permission that apply to this group of peers.
function groups(rules) {
  const grouped = new Map();
  for (const [name, rule] of pairs(rules)) {
    const permission = Array.isArray(rule) ? "" : rule.automatic ? " · Automatic or requested" : " · By request only";
    const label = resources(rule.resources || rule) + permission;
    if (!grouped.has(label)) grouped.set(label, []);
    grouped.get(label).push(name);
  }
  return [...grouped].map(([label, names]) => links(label, names));
}

function attachBranches(s, child, request, acquire, run) {
  const r = s.resources;
  const inputs = s.interface.arguments?.required || [];
  if (inputs.length) request.card.lastChild.append(el("small", "", "Required input · " +
    inputs.map(k => s.interface.arguments.properties?.[k]?.title || readable(k)).join(", ")));
  if (s.name === "play_music") request.card.lastChild.append(note("Choose a recording or the local demo."));
  const producers = ready(s);
  if (producers.length) branch(request, "left", "resource", "Must stay ready", producers.length,
    links("From request through execution", producers), note("If a dependency stops, this run fails."));
  const requesters = specs.filter(other => other.communication.delegates.includes(s.name)).map(other => other.name);
  if (!child && requesters.length) branch(request, "right", "event", "Can request this", requesters.length,
    links("Starts a separate run", requesters));

  function claim(key, mode, label) {
    return el("div", "claim", resource(key), el("small", "", label + " · " + (mode === "write" ? "Control" : "Read")));
  }
  for (const [key, mode] of pairs(r.required)) acquire.card.lastChild.append(claim(key, mode, "Required"));
  if (!keys(r.required).length) acquire.card.lastChild.append(note("No reservation needed"));
  const optional = [];
  for (const [effect, claims] of pairs(r.optional))
    for (const [key, mode] of pairs(claims)) optional.push(claim(key, mode, "Optional " + readable(effect)));
  if (optional.length) branch(run, "right", "resource", "Optional effects", keys(r.optional).length,
    ...optional, note("If the resource is busy or taken away, the main task continues."));
  const unavailable = s.dependencies.operations.filter(d => !d.resolved.available).map(d => d.name);
  if (unavailable.length) run.card.lastChild.append(el("small", "",
    "Unavailable here · " + unavailable.map(readable).join(", ")));

  const events = [];
  const consumers = specs.filter(other => ready(other).includes(s.name));
  if (consumers.length) events.push(links("Needs this to stay ready", consumers.map(other => other.name)));
  for (const t of s.communication.listens) events.push(links("Listens for " + t.event, sources(t)));
  for (const [event, names] of pairs(s.listeners)) {
    const matches = t => t.event === event && (!t.source || t.source === s.name);
    const starts = names.filter(name => entries[name].activation.triggers.some(matches));
    const receives = names.filter(name => entries[name].communication.listens.some(matches));
    if (starts.length) events.push(links(event + " can start", starts));
    if (receives.length) events.push(links(event + " can notify", receives));
    if (!names.length) events.push(note("Sends " + event + " with no listeners here."));
  }
  if (s.communication.delegates.length) events.push(links("Can request", s.communication.delegates));
  if (events.length) branch(run, "left", "event", "While running", null, ...events);
  if (child) return {};

  const capacity = {
    reject:"Decline a duplicate request.", reuse:"Reuse a matching active run.",
    replace:"A new direct request can replace the old run.", queue:"Wait in line for a turn.",
  };
  const busy = disclosure("busy", "clock", "If busy", null,
    note("At the limit of " + s.concurrency.max_instances + " · " + capacity[s.concurrency.policy]));
  if (keys(r.required).length) busy.append(note(r.policy.wait ?
    "Wait up to " + s.timeouts.acquisition_s + " s for resources." : "Decline if a required resource stays busy."));
  const conflicts = matrix[s.name].required_conflicts;
  if (keys(conflicts).length) busy.append(note("These runs need the same resources. Only the rules shown here allow loans or interruptions."), ...groups(conflicts));
  acquire.card.lastChild.append(busy);

  const routes = {};
  function rule(id, stage, side, kind, label, rules, result) {
    if (!keys(rules).length) return;
    const destination = el("p", "destination", ...result.map(text => el("span", "", text)));
    routes[id] = branch(stage, side, kind, label, keys(rules).length, ...groups(rules), destination);
    stage[side].prepend(routes[id]);
  }
  rule("borrow", acquire, "left", "loan", "Borrow from", r.borrows_from,
    ["Borrow on request", "Use the shared output", "Return it at release"]);
  rule("take", acquire, "right", "stop", "Can interrupt", r.interrupts,
    ["Stop the current owner", "Wait for release", "Acquire resources"]);
  rule("loan", run, "right", "loan", "Lend to", r.lends_to,
    ["Pause use of the output", "Keep monitoring", "Resume on return if still active"]);
  rule("stop", run, "left", "stop", "Interrupted by", r.interruptible_by,
    ["End this run", "Cleanup", "Release resources"]);
  if (r.policy.yield_to_optional) run.card.lastChild.append(el("small", "", "Also yields to optional effects."));
  return routes;
}

// The overview and the guided walk share the same ordered stages and exits.
function flow(s, path, child) {
  const stages = [];
  const r = s.resources;
  const required = keys(r.required);
  const starts = s.activation.triggers.filter(t => t.kind !== "child");
  const sourcesBlock = triggers(s, path.at(-4), path.at(-3));
  const ongoing = s.execution.type === "ongoing";
  function add(id, image, label, ...content) {
    const card = el("div", "card", el("span", "badge", icon(image)),
      el("div", "body", el("strong", "", label), ...content));
    const left = el("div", "side left");
    const right = el("div", "side right");
    const row = el("div", "stage " + id, card, left, right);
    const stage = {id, row, card, left, right, label, options:[]};
    stages.push(stage);
    return stage;
  }
  function check(id, label, checks, fail) {
    if (!checks.length) return;
    const questions = checks.map(c => {
      const scope = c.on && c.on.length < 3 ? "On " + c.on.join(" or ") + " · " : "";
      return note(scope + question(s, c));
    });
    const stage = add(id, "diamond", label, ...questions);
    if (id === "post" || id === "verify") stage.questions = questions;
    stage.row.classList.add("check");
    stage.row.append(el("small", "failure", "No → " + fail));
    return stage;
  }
  function calls(id, image, label, step, phase) {
    return add(id, image, label, tree(step, [...path.slice(0, -1), phase]));
  }
  const request = add("request", "play", "Request", note(title(s)));
  check("before", "Preconditions", s.lifecycle.preconditions.filter(c => c.check_at.includes("validation")), "Don’t start");
  const acquire = add("acquire", "cube", child ? "Use parent’s resources" : "Acquire resources");
  if (s.lifecycle.setup) calls("setup", "branch", "Setup", s.lifecycle.setup, "preparing");
  check("after", "Before execution", s.lifecycle.preconditions.filter(c => c.check_at.includes("before_execution")), "Cleanup");
  const run = s.execution.composition ? calls("run", "play", "Execution", s.execution.composition, "running") :
    add("run", symbol(s), "Execution", note(action(s)));
  const details = [];
  if (s.timeouts.execution_s != null) details.push(note("Time limit from request · " + s.timeouts.execution_s + " s"));
  for (const [key, value] of pairs(s.configuration.values))
    details.push(note(capitalize(readable(key)) + " · " + JSON.stringify(value)));
  const fields = keys(s.interface.result.properties || {});
  if (fields.length) details.push(note("Returns · " + fields.join(", ")));
  for (const [reason, description] of pairs(s.interface.failures))
    details.push(note(reason + " · " + description));
  if (details.length) run.card.lastChild.append(disclosure("busy", "step", "Run details", null, ...details));
  const routes = attachBranches(s, child, request, acquire, run);
  const automaticInterrupt = Object.values(r.interrupts).some(rule => rule.automatic);
  const restricted = el("small", "", "An event cannot borrow resources. It can interrupt only when allowed automatically.");
  restricted.hidden = true;
  if (routes.borrow || (routes.take && !automaticInterrupt)) acquire.card.lastChild.append(restricted);
  if (s.lifecycle.invariants.length) {
    run.row.classList.add("loop-start");
    const guard = check("guard", "Invariants", s.lifecycle.invariants, "Cleanup");
    guard.row.append(el("span", "loop-label", "Repeat"));
    guard.card.lastChild.append(el("small", "", "Check before and throughout execution"));
  }
  if (s.lifecycle.cleanup) calls("cleanup", "check", "Cleanup", s.lifecycle.cleanup, "finalizing");
  else add("cleanup", "check", "Cleanup", note(keys(r.optional).length ?
    "Stop optional effects and finish any active work" : "Stop any remaining work"));
  const post = check("post", "Postconditions", s.lifecycle.postconditions, s.lifecycle.recovery ? "Recovery" : "Get help");
  if (s.lifecycle.recovery) {
    post.row.classList.add("split");
    const recovery = calls("recovery", "again", "Recovery", s.lifecycle.recovery, "recovering");
    recovery.row.append(el("span", "bypass", "Yes"));
    check("verify", "Verify again", s.lifecycle.postconditions, "Get help");
  }
  const release = add("release", "finish", required.length || keys(r.optional).length ? "Release resources" : "Finish",
    note(child ? "Return control to the parent" : routes.borrow ? "Return any loans and release other resources" :
      required.length ? resources(required) : "Record the outcome"));
  if (s.lifecycle.recovery) release.row.classList.add("merge");

  const exit = ongoing ? "Stop" : "Finish";
  const stopped = ongoing ? "Stopped" : "";
  for (const [index, stage] of stages.entries()) {
    const next = stages[index + 1]?.id;
    function choice(label, to = next, outcome = "", cls = "") {
      stage.options.push({label, to, outcome, cls});
    }
    switch (stage.id) {
      case "request":
        if (!child && starts.length > 1) {
          for (const t of starts) choice(t.event || "Explicit request");
        } else choice("Next");
        break;
      case "before":
        choice("Yes");
        choice("No", "end", "Declined before reserving resources", "negative");
        break;
      case "acquire":
        choice(required.length ? "Available" : "Next");
        if (routes.borrow) choice("Borrow", "borrow");
        if (routes.take) choice("Interrupt owner", "take");
        if (required.length) choice(!child && r.policy.wait ? "Wait expires" : "Busy", "end", "No resources acquired. Skip cleanup.", "negative");
        break;
      case "after":
        choice("Yes");
        choice("No", "cleanup", "Failed before execution", "negative");
        break;
      case "run":
        choice(s.lifecycle.invariants.length ? "Check conditions" : exit, next, s.lifecycle.invariants.length ? "" : stopped);
        if (routes.loan) choice("Lend", "loan");
        if (routes.stop) choice("Interrupt", "stop", "", "negative");
        break;
      case "guard":
        choice("Yes, repeat", "run");
        choice(ongoing ? "Yes, stop" : "Yes, done", "cleanup", stopped);
        choice("No", "cleanup", "Failed during execution", "negative");
        break;
      case "post":
        choice("Yes", "release");
        choice("No", s.lifecycle.recovery ? "recovery" : "release", s.lifecycle.recovery ? "Failed final check" : "Assistance required", "negative");
        break;
      case "verify":
        choice("Yes", "release", "State restored. The run still failed.");
        choice("No", "release", "Assistance required", "negative");
        break;
      case "recovery":
        choice("Verify again");
        choice("Recovery failed", "release", "Assistance required", "negative");
        break;
      case "release":
        choice("Show outcome", "end");
        break;
      default:
        choice("Next");
    }
  }

  const preview = $("preview");
  preview.replaceChildren(sourcesBlock, ...stages.map(stage => stage.row));
  const branches = [...preview.querySelectorAll("details")];
  const choices = el("div", "choices");
  const expand = $("expand");
  function expansionLabel() {
    expand.textContent = branches.every(b => b.open) ? "Collapse all" : "Expand all";
  }
  expand.onclick = () => {
    const open = branches.some(b => !b.open);
    for (const block of branches) block.open = open;
    expansionLabel();
  };
  for (const block of branches) block.ontoggle = () => {
    expansionLabel();
    // Keep the active decision reachable when its path is collapsed.
    if (block.classList.contains("selected")) {
      if (block.open) block.append(choices);
      else block.after(choices);
    }
  };
  expansionLabel();
  const history = [];
  const controls = $("controls");
  const result = el("div", "outcome");
  result.tabIndex = -1;
  function advance(id, outcome = "", trigger = history.at(-1)?.trigger) {
    const previous = history.at(-1);
    let exitKind = previous?.exitKind;
    if (id === "cleanup") {
      exitKind = previous.id === "stop" || outcome === stopped && ongoing ? "cancellation" :
        outcome ? "failure" : "success";
    }
    if (id === "post" && !s.lifecycle.postconditions.some(c => c.on.includes(exitKind))) id = "release";
    history.push({id, outcome:outcome || previous?.outcome || "", trigger, exitKind});
    update();
  }
  function reset() {
    history.length = 0;
    update();
    $("diagram").scrollTop = 0;
  }
  function update() {
    const current = history.at(-1);
    const trigger = current?.trigger;
    const automatic = trigger?.kind === "event";
    if (current?.id === "request") sourcesBlock.open = true;
    restricted.hidden = !automatic;
    for (const [id, block] of pairs(routes)) {
      block.hidden = automatic && (id === "borrow" || (id === "take" && !automaticInterrupt));
      block.classList.toggle("selected", current?.id === id);
      if (current?.id === id) block.open = true;
    }
    for (const source of sourcesBlock.querySelectorAll(".source"))
      source.classList.toggle("selected", !!trigger && source.dataset.start === (trigger.event || trigger.kind));
    result.remove();
    choices.remove();
    for (const stage of stages) {
      if (stage.questions) {
        stage.questions.forEach((node, i) => {
          node.hidden = !!current?.exitKind && !s.lifecycle.postconditions[i].on.includes(current.exitKind);
        });
        stage.row.hidden = stage.questions.every(node => node.hidden);
      }
      stage.row.classList.toggle("passed", history.some(h => h.id === stage.id));
      stage.row.classList.remove("current");
      stage.card.removeAttribute("aria-current");
    }
    preview.classList.toggle("walking", !!current);
    if (!current) {
      controls.replaceChildren(button("Step through", () => advance("request"), "primary", "play"));
      return;
    }
    controls.replaceChildren(button("Back", () => { history.pop(); update(); }, "", "back"),
      button("Reset", reset, "", "again"));
    if (current.id === "end") {
      result.replaceChildren(el("strong", "", current.outcome || "Completed"),
        button("Try again", () => { history.length = 0; advance("request"); }, "", "again"));
      const previous = stages.find(stage => stage.id === history.at(-2).id);
      previous.row.after(result);
      result.focus({preventScroll:true});
      result.scrollIntoView({block:"center"});
      return;
    }
    const detour = routes[current.id];
    const stage = detour ? (["borrow", "take"].includes(current.id) ? acquire : run) :
      stages.find(item => item.id === current.id);
    stage.row.classList.add("current");
    stage.card.setAttribute("aria-current", "step");
    choices.replaceChildren();
    if (current.id === "loan") {
      choices.append(button("Return and resume", () => advance("run"), "primary"));
      if (s.lifecycle.invariants.length) choices.append(button("Check fails", () => advance("cleanup", "Failed while lending"), "negative"));
    } else if (current.id === "stop") {
      choices.append(button("Go to cleanup", () => advance("cleanup", "Interrupted"), "negative"));
    } else if (detour) {
      const label = current.id === "borrow" ? "Use loan" : "Owner released";
      choices.append(button(label, () => advance(acquire.options[0].to), "primary"));
    } else {
      stage.options.forEach(({label, to, outcome, cls}, i) => {
        if (routes[to]?.hidden) return;
        const start = stage === request && !child ? starts[i] : trigger;
        choices.append(button(label, () => advance(to, outcome, start), i ? cls : "primary"));
      });
    }
    choices.setAttribute("role", "group");
    choices.setAttribute("aria-label", stage.label);
    const target = detour || stage.card.lastChild;
    target.append(choices);
    choices.querySelector("button").focus({preventScroll:true});
    (detour ? choices : stage.card).scrollIntoView({block:"center"});
  }
  update();
}

function currentPath() {
  if (!initial) return [];
  const fallback = [initial.name, "validating"];
  let path;
  try {
    path = location.hash.split("/").slice(1).map(decodeURIComponent);
  } catch {
    return fallback;
  }
  if (!path.length || path.length % 2) return fallback;
  for (let i = 0; i < path.length; i += 2) {
    if (!Object.hasOwn(entries, path[i])) return fallback;
    if (i && !entries[path[i]].callers.some(([parent, field]) =>
      parent === path[i - 2] && stepPhase[field] === path[i - 1])) return fallback;
  }
  return path;
}

function selectBehavior() {
  const path = currentPath();
  const s = entries[path.at(-2)];
  if (!s) {
    $("diagram").replaceChildren(note("No behaviors in this profile."));
    return;
  }
  const child = path.length > 2 || privateChild(s);
  library(s);
  $("sidebar").classList.remove("open");
  $("browse").setAttribute("aria-expanded", "false");
  const intro = $("intro");
  intro.replaceChildren();
  if (path.length > 2) {
    const trail = el("nav", "trail");
    for (let i = 0; i < path.length - 2; i += 2)
      trail.append(link(title(entries[path[i]]), href(path.slice(0, i + 2))), " / ");
    trail.append(title(s));
    intro.append(trail);
  }
  const duration = {ongoing:"Until stopped", immediate:"Immediate", finite:"Runs once"};
  intro.append(el("h1", "", icon(symbol(s)), title(s), el("small", "", duration[s.execution.type])));
  if (s.description) {
    const summary = {
      rest:"Pause camera and voice while the lamp sleeps.", play_music:"Play a chosen recording through the speaker, with optional swaying.",
      capture_frame:"Take a snapshot while the camera frame is fresh.", cancel_reminder:"Cancel a reminder and any future repeats.",
      set_light:"Change the light level, color or both.", set_reminder:"Save a one-time or repeating reminder.",
    };
    intro.append(note(summary[s.name] || s.description.split(/(?<=\.) /)[0]));
  }
  document.title = title(s) + " · Behavior explorer";
  flow(s, path, child);
  $("diagram").scrollTop = 0;
  $("library").querySelector("[aria-current]")?.scrollIntoView({block:"nearest"});
}

$("profile").textContent = [robot, config].filter(Boolean).join(" / ");
$("count").textContent = specs.length;
$("filter").oninput = () => library(entries[currentPath().at(-2)]);
$("browse").onclick = () => {
  const open = $("sidebar").classList.toggle("open");
  $("browse").setAttribute("aria-expanded", String(open));
  if (open) $("filter").focus();
};
$("library").onclick = event => {
  if (!event.target.closest("a")) return;
  $("sidebar").classList.remove("open");
  $("browse").setAttribute("aria-expanded", "false");
};
window.addEventListener("hashchange", selectBehavior);
selectBehavior();
