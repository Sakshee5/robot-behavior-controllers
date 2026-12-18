"use strict";

const $ = id => document.getElementById(id);
const {robot, config, entries, matrix, defaults} = JSON.parse($("catalog").textContent);
const specs = Object.values(entries);
const initial = specs.find(s => s.steps || s.setup) || specs[0];
const title = s => s.presentation.title || capitalize(s.name.replaceAll("_", " "));
const capitalize = text => text[0].toUpperCase() + text.slice(1);
const keys = Object.keys;
const joined = items => items.join(" · ");
const seconds = n => n + " s";
const privateChild = s => s.triggers.every(t => t.kind === "child");
const onDemand = s => s.triggers.some(t => t.kind === "explicit");
const duplicatePolicy = (s, child) =>
  child && ["reuse", "replace"].includes(s.concurrency_policy) ? "reject" : s.concurrency_policy;
const beforeClaims = s => s.preconditions.filter(c => !c.after_setup);
const afterSetup = s => s.preconditions.filter(c => c.after_setup);
const startPhase = s => beforeClaims(s).length ? "validating" : s.setup || afterSetup(s).length ? "preparing" : "running";
const stepPhase = {setup:"preparing", execution:"running", cleanup:"finalizing", recovery:"recovering"};
const href = path => "#flow/" + path.map(encodeURIComponent).join("/");
const route = (s, phase = startPhase(s)) => href([s.name, phase]);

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

function peer(name, phase) {
  return Object.hasOwn(entries, name) ? link(name + " ↗", route(entries[name], phase)) : name + " (absent)";
}

const heading = text => el("h3", "", text);
const note = text => el("p", "", text);
const code = text => el("code", "", text);
const smallLabel = text => el("small", "", text);
const readable = name => name.replaceAll("_", " ");
const icons = {
  play: "M6 4 19 12 6 20Z",
  pause: "M8 5v14M16 5v14",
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

const symbol = s => s.presentation.icon || ({detect_objects:"detect", neutral:"home"})[s.name] || "step";
const fold = (label, content) => el("details", "", el("summary", "", label), content);
const json = (label, obj) => fold(label, el("pre", "", JSON.stringify(obj, null, 2)));

function library() {
  const query = $("filter").value.trim().toLowerCase();
  const results = specs.filter(s => (title(s) + " " + s.name).toLowerCase().includes(query));
  $("library").replaceChildren();
  for (const [group, matches] of [
    ["On demand", onDemand],
    ["Automatic", s => !privateChild(s) && !onDemand(s)],
    ["Child only", privateChild],
  ]) {
    const members = results.filter(matches);
    if (!members.length) continue;
    $("library").append(heading(group));
    for (const s of members) {
      const item = link(icon(symbol(s)), route(s), "item");
      item.append(title(s));
      item.title = s.name + " · " + s.execution;
      item.dataset.name = s.name;
      $("library").append(item);
    }
  }
  if (!results.length) $("library").append(note("No matching behaviors"));
}

const rules = {
  sequence: "In order, return the last result",
  parallel: "All must succeed, cancel on failure",
  race: "First success wins, drain the rest",
  fallback: "Try in order until one succeeds",
  when: "Skip if false",
  retry: "Stop on success",
  loop: "Check before each iteration",
};

function tree(step, path, compact = false) {
  if (!step.kind) {
    const target = entries[step.name];
    const url = href([...path, step.name, startPhase(target)]);
    if (compact) return link(title(target) + (step.optional ? " (optional)" : "") + " ↗", url, "child");
    const flags = [step.optional ? "optional" : "required"];
    if (step.forward_arguments) flags.push("forward input");
    if (keys(step.arguments).length) flags.push(JSON.stringify(step.arguments));
    const child = link(code(step.name + " →"), url, "child");
    child.append(el("small", "", joined(flags)));
    return child;
  }
  if (compact) {
    const condition = step.condition?.reason;
    const label = {
      sequence: "In order", parallel: "Together", race: "First success", fallback: "Try in order",
      when: condition === "needs_neutral" ? "If the lamp isn’t neutral" : "If " + readable(condition || ""),
      retry: "Up to " + step.limit + " attempts", loop: "While " + readable(condition || "") + " (up to " + step.limit + ")",
    };
    return el("div", "steps", note(label[step.kind]), ...step.steps.map(part => tree(part, path, true)));
  }
  const label = [step.kind];
  if (step.condition) label.push(step.condition.reason);
  if (["retry", "loop"].includes(step.kind)) label.push("up to " + step.limit);
  const group = fold(joined(label), el("div", "branches", note(rules[step.kind]),
    ...step.steps.map(part => tree(part, path))));
  group.className = "group";
  group.open = true;
  return group;
}

const reasons = checks => checks.map(c => c.reason).join(", ");

function checkText(s, checks) {
  const freshness = (name, limit) => limit == null ? "Fresh " + name : name + " at most " + seconds(limit) + " old";
  const labels = {
    stale_detections: freshness("Detections", s.configuration.fresh_s),
    target_unavailable: "Selected object in view",
    ambiguous_target: "At most one match",
    target_lost: s.configuration.lost_s == null ? "Original track retained" :
      "Original track seen within " + seconds(s.configuration.lost_s),
    detector_stalled: "After the first frame, " + freshness("scene", s.configuration.max_scene_age_s),
    stale_face: freshness("Face data", s.configuration.max_age_s),
    face_unavailable: "Face in view",
    ambiguous_face: "Only one face",
    stale_idle_period: "Motion has stayed free since the idle request",
    not_neutral: "Confirm the lamp is neutral",
  };
  return checks.map(c => Object.hasOwn(labels, c.reason) ? labels[c.reason] : "Stop if " + readable(c.reason)).join(". ");
}

function phases(s, child) {
  const args = keys(s.arguments.properties || {});
  const claims = Object.values(s.resources.required);
  const modes = ["read", "write"].map(mode => {
    const n = claims.filter(m => m === mode).length;
    return n ? n + " " + mode + (n > 1 ? "s" : "") : "";
  }).filter(Boolean);
  const capacity = duplicatePolicy(s, child);
  const preparation = [s.setup && "Setup", afterSetup(s).length && "Check preconditions"].filter(Boolean);
  const stages = [
    ["validating", joined([args.length ? "Input · " + args.join(", ") : "Validate input",
      beforeClaims(s).length && "Check preconditions"].filter(Boolean))],
    ["acquiring", joined([child ? "Parent grant" : "Reserve", modes.join(", ") || "No required claims", "Duplicates · " + capacity])],
    ["preparing", joined(preparation) || "No setup or checks at this stage", s.setup],
    ["running", "Execution type · " + s.execution, s.steps],
  ];
  if (!child && keys(s.resources.lends_to).length)
    stages.push(["suspended", "Lend to " + keys(s.resources.lends_to).join(", ") + " → Running on return"]);
  stages.push(["finalizing", "Wrap up after success, failure or cancellation", s.cleanup]);
  if (s.recovery) stages.push(["recovering", "If a postcondition fails · recheck once", s.recovery]);
  stages.push(["terminated", "Release if acquired · record receipt"]);
  return stages;
}

function startText(s, child) {
  if (child) return "Called by " + title(entries[child]);
  const triggers = s.triggers.filter(t => t.kind !== "child");
  if (!triggers.length) return "Called by a parent";
  const labels = triggers.map(t => ({
    explicit: "on request", launch: "at startup",
    event: "on “" + t.event + "”",
  })[t.kind]);
  return capitalize(labels.join(" or "));
}

// Describe the lamp's actions in the flow preview.
function actionText(s) {
  const config = s.configuration;
  if (s.steps) return [symbol(s), "Run steps", "", s.execution === "ongoing" ? "When stopped" : "Return the result"];
  if (s.name === "acknowledge" && config.cycles)
    return ["nod", "Nod the shade", config.cycles + " nods by default", "Report the nod count"];
  if (s.name === "capture_frame" && config.max_frame_age_s)
    return ["camera", "Take a snapshot", "Check that the frame is fresh", "Return a PNG image"];
  if (s.name === "follow_object" && config.lost_s)
    return ["target", "Aim the light", "Track the selected object", "On request or if a tracking check fails"];
  if (s.name === "detect_face")
    return ["detect", "Watch for a face", "Emit one alert per encounter", "At shutdown or on error"];
  if (s.name === "voice_session")
    return ["step", "Listen and respond", "Keep listening during speaker loans", "At shutdown or on error"];
  if (s.name === "scheduler")
    return ["step", "Watch free motion", "Request one movement per idle period", "At shutdown"];
  if (s.name === "detect_objects" && config.interval_s)
    return ["detect", "Scan frames", "Update object tracks as frames arrive", "At shutdown or on error"];
  if (s.name === "neutral")
    return ["home", "Return to neutral", "Move to the resting pose", "Hold the pose"];
  if (s.name.startsWith("dance_"))
    return ["music", "Play the dance", "Move in time with the music", "When playback ends"];
  const duration = {ongoing:"Continue until stopped", immediate:"Run once", finite:"Run to completion"};
  return [symbol(s), title(s), duration[s.execution],
    s.execution === "ongoing" ? "When stopped" : "Return the result"];
}

function related(s, child) {
  const links = el("div", "related");
  function connect(name, message, phase) {
    if (!Object.hasOwn(entries, name)) return;
    const target = entries[name];
    const item = link(icon(symbol(target)), route(target, phase), "connection");
    item.append(el("div", "", el("strong", "", title(target) + " ↗"), note(message)));
    links.append(item);
  }
  for (const d of s.dependencies)
    if (d.kind === "ready") connect(d.name, "Must stay ready while this runs");
  for (const other of specs)
    if (other.dependencies.some(d => d.kind === "ready" && d.name === s.name))
      connect(other.name, "Needs this behavior to be ready");
  if (!child) {
    for (const [name, resources] of Object.entries(s.resources.lends_to))
      connect(name, "Can borrow " + resources.join(", ") + ", then return it", "running");
    for (const [name, resources] of Object.entries(s.resources.borrows_from))
      connect(name, "Can lend " + resources.join(", ") + " while this runs", "suspended");
  }
  for (const [name, field] of s.callers) connect(name, "Calls this during " + field, stepPhase[field]);
  for (const [event, names] of Object.entries(s.listeners))
    for (const name of names) {
      const listens = entries[name].listens.some(t => t.event === event && (!t.source || t.source === s.name));
      connect(name, (listens ? "Receives while active" : "Starts") + " on “" + event + "”");
    }
  if (links.childElementCount > 1) links.prepend(heading("Connected behaviors"));
  return links;
}

function preview(s, path, child) {
  const intro = $("intro");
  intro.replaceChildren();
  if (path.length > 2) {
    const trail = el("nav", "trail");
    for (let i = 0; i < path.length - 2; i += 2)
      trail.append(link(title(entries[path[i]]), href(path.slice(0, i + 2))), " / ");
    trail.append(title(s));
    intro.append(trail);
  }
  intro.append(el("h1", "", title(s)));
  if (s.description) intro.append(note(s.description));

  const flow = el("div", "sequence");
  const steps = [];
  function add(phase, image, label, caption, step) {
    const card = el("div", "card " + phase, el("div", "badge", icon(image)), el("strong", "", label));
    if (caption) card.append(note(caption));
    if (step) card.append(tree(step, [...path.slice(0, -1), phase], true));
    steps.push(card);
  }
  add("validating", "play", "Start", startText(s, path.at(-4)));
  const early = beforeClaims(s), late = afterSetup(s);
  if (early.length) add("validating", "check", "Before reserving resources", checkText(s, early));
  if (s.setup || late.length) {
    add("preparing", "branch", "Get ready", "", s.setup);
    if (late.length) steps.at(-1).append(note(checkText(s, late)));
  }
  const [image, action, caption, result] = actionText(s);
  add("running", image, action, caption, s.steps);
  if (s.invariants.length)
    steps.at(-1).append(el("div", "invariants", smallLabel("While running"), note(checkText(s, s.invariants))));
  if (s.cleanup || s.postconditions.length)
    add("finalizing", "check", "Wrap up", s.postconditions.length ? "Check the final state" : "", s.cleanup);
  add("terminated", "finish", s.execution === "ongoing" ? "Stop" : "Finish", result);

  const interval = 2.4;
  const period = steps.length * interval;
  flow.style.setProperty("--period", period + "s");
  if (image === "nod" && s.configuration.cycles === 3) flow.classList.add("triple");
  steps.forEach((card, i) => {
    card.style.setProperty("--delay", i * interval + "s");
    if (i) {
      const arrow = el("div", "arrow", el("i", ""));
      arrow.style.setProperty("--delay", (i * interval - period * 0.12) + "s");
      flow.append(arrow);
    }
    flow.append(card);
  });
  const connections = related(s, child);
  $("preview").replaceChildren(flow);
  if (connections.childElementCount) $("preview").append(connections);
}

function diagram(s, path, child, stages) {
  preview(s, path, child);
  $("phases").replaceChildren(...stages.map(([phase]) =>
    link(capitalize(phase), href([...path.slice(0, -1), phase]), "stage")));
}

function row(key, value) {
  return el("div", "row", el("span", "", key), el("div", "", value));
}

function inspectPhase(s, path, child, stages) {
  const phase = path.at(-1);
  const [, summary, step] = stages.find(([name]) => name === phase);
  const panel = $("inspector");
  panel.replaceChildren(el("h2", "", capitalize(phase)), note(summary));
  const add = (...items) => panel.append(...items);
  function conditions(checks, label) {
    if (!checks.length) return;
    add(heading(label));
    for (const c of checks) add(row(checkText(s, [c]), code(c.reason)));
  }
  if (step) add(tree(step, path));
  if (phase === "validating") {
    add(note("Apply defaults and validate inputs before reserving resources. Failure goes directly to Terminated."));
    conditions(beforeClaims(s), "Preconditions before acquisition");
    if (s.concurrency_policy === "reuse" && !child)
      add(note("A matching key can return an active root without starting a new run."));
    add(heading("Declared triggers"));
    for (const t of s.triggers) {
      const detail = {explicit: "Direct API request from Studio or another client", launch: "Profile startup",
        event: (t.source || "Any source") + " → " + t.event,
        child: s.callers.length ? "Called by a parent" : "Allowed, no callers"};
      add(row(t.kind, detail[t.kind]));
    }
    add(heading("Inputs"));
    for (const key of keys(s.arguments.properties || {})) {
      const property = s.arguments.properties[key];
      add(row(key, joined([s.arguments.required?.includes(key) ? "Required" : "Optional",
        property?.type || "any", ...property?.enum ? [property.enum.length + " choices"] : []])));
    }
    add(json("Argument schema", s.arguments));
  }
  if (phase === "acquiring") {
    add(note(child ? "The parent delegates a subset of its grant. Conflicting sibling access fails with delegation_conflict." :
      "Reserve the union of claims across all possible child paths. Writes take precedence over reads."));
    add(heading(child ? "Parent grant" : "Required resources"));
    if (!keys(s.resources.required).length) add(note("No required resources."));
    for (const [name, mode] of Object.entries(s.resources.required)) add(row(name, mode));
    if (s.resources.policy.yield_to_optional) add(note("Stops when an optional operation needs these resources."));
    for (const name of s.unavailable_operations) add(row(name, "Unavailable on this adapter"));
    if (keys(s.resources.optional).length) {
      add(heading("Optional operations"), note("The handler requests each effect when needed. After foreground requests, the controller grants all its resources together. Completion releases them."));
      for (const [name, claims] of Object.entries(s.resources.optional))
        add(row(name, Object.entries(claims).map(([key, mode]) => key + " · " + mode).join(", ")));
    }
    add(heading("Admission"), row("Max instances", String(s.max_instances)), row("Duplicate policy", duplicatePolicy(s, child)),
      row("Deadline", seconds(s.acquisition_timeout_s)));
    if (child) add(note("Children cannot reuse or replace peers."));
    else add(row("Busy resource", s.resources.policy.wait ? "Wait" : "Reject unless a handoff succeeds"));
    add(note("Admission failure skips setup and finalization and goes directly to Terminated."));
  }
  if (phase === "preparing") {
    add(note("Resources are held. A failure here goes to Finalizing."));
    conditions(afterSetup(s), "Preconditions after setup");
  }
  if ((phase === "running" || phase === "suspended") && s.invariants.length) {
    conditions(s.invariants, "Invariants");
    add(note(phase === "suspended" ? "Checks continue on every tick while resources are lent." :
      "Checked before start, on each tick and before accepting a result."));
  }
  if (phase === "running") {
    const execution = {immediate: "The first poll must return a result.", finite: "Work is expected to finish.",
      ongoing: "Work usually continues until stopped."};
    add(note(execution[s.execution]));
    for (const t of s.listens) add(row("Listens while active", (t.source || "Any source") + " → " + t.event));
    for (const n of s.delegates) if (Object.hasOwn(entries, n)) add(row("Can request", peer(n)));
    if (s.provides) add(row("Provides", code(s.provides)));
    if (s.ready_timeout_s) add(row("Ready within", seconds(s.ready_timeout_s)));
    for (const [event, listeners] of Object.entries(s.listeners)) {
      add(row("Emits " + event, listeners.length ? el("div", "links", ...listeners.map(n => peer(n))) : "No subscribers"));
    }
    if (keys(s.emits).length) add(json("Event schemas", s.emits));
    add(json("Result schema", s.result_schema));
  }
  if (phase === "suspended") add(note("A lender continues ticking and monitoring inputs. It must stop using lent outputs. The last return resumes Running if the lender is still suspended."));
  if (phase === "finalizing") {
    add(note("Stop outstanding children and optional operations, run cleanup and check postconditions. Required claims remain held even on cancellation."),
      row("Exit budget", seconds(s.cleanup_timeout_s)));
    if (s.postconditions.length) add(row("Postconditions", reasons(s.postconditions)),
      note(s.recovery ? "A failed check enters Recovering." : "A failed check requires assistance."));
  }
  if (phase === "recovering") add(note("Try recovery once and recheck postconditions. A restored state still yields a failed run. Unresolved failures require assistance."),
    row("Recovery budget", seconds(s.recovery_timeout_s)), row("Recheck", reasons(s.postconditions)));
  if (phase === "terminated") {
    add(note("Release claims or return the child grant before recording the receipt. An exit failure can supersede an earlier outcome."),
      row("Success", "Valid result and clean exit"), row("Failed", "See failure phase, reason and cause"),
      row("Cancelled", s.ready_timeout_s ? "Profile shutdown" : child ? "Stopped by parent or sibling" : "A stop with a clean exit"));
    if (s.ready_timeout_s) add(note("Termination of a launch worker faults the controller."));
  }
  add(heading("Behavior"), row("Name", code(s.name)));
  for (const [key, value] of Object.entries(s.configuration)) add(row(key, code(JSON.stringify(value))));
  if (s.predicates.length) add(fold("View predicates", el("div", "", ...s.predicates.map(p =>
    el("div", "", code(p.reason), smallLabel(p.location), el("pre", "", p.code))))));
  if (s.dependencies.length) add(heading("Dependencies"));
  for (const d of s.dependencies) {
    const target = d.kind === "ready" ? peer(d.name) : code(d.name);
    const details = [d.access, d.input, d.output];
    if (d.kind === "operations") {
      details.push("Interface " + d.availability, "Acquisition " + d.acquisition);
      if (!d.available) details.push("Unavailable");
    }
    for (const [key, mode] of Object.entries(d.claims || {})) details.push(key + " " + mode);
    add(row(d.kind === "operations" ? "Operation" : d.kind,
      el("div", "", target, el("small", "", joined(details.filter(Boolean))))));
  }
  if (s.callers.length) add(heading("Called by"));
  for (const [name, field] of s.callers) add(row(field, peer(name, stepPhase[field])));
  if (!child) {
    for (const key of ["lends_to", "borrows_from", "interrupts", "interruptible_by"]) {
      for (const [name, rule] of Object.entries(s.resources[key])) {
        const resources = rule.resources || rule;
        add(row(key.replaceAll("_", " "), el("div", "", peer(name),
          el("small", "", resources.join(", ") + (rule.automatic ? " · including automatic" : "")))));
      }
    }
  }
  const {features, listeners, callers, steps, predicates, ...declaration} = s;
  add(json("Behavior details", declaration));
}

const groups = {
  "Start permissions": {
    explicit: "You can start this behavior directly from Studio or through an API request. For example, press Acknowledge to make the lamp nod.",
    launch: "The controller starts this behavior automatically when the profile loads. For example, detect_objects starts with the laptop profile.",
    child: "A parent behavior can start this behavior and wait for it to finish. For example, a dance can call neutral before the music starts.",
    event: "A named event can start a new run. For example, face_alert can start greet_person and idle_motion_due can start idle_motion.",
  },
  "Execution type": {
    immediate: "The behavior must return a result the first time the controller checks. For example, capture_frame returns the current image or fails.",
    finite: "The behavior has a natural stopping point. For example, acknowledge finishes after the requested number of nods.",
    ongoing: "The behavior normally keeps working until stopped. For example, follow_object keeps aiming the lamp as the target moves.",
  },
  "Lifecycle": {
    setup: "Steps that prepare the robot before the main work starts. A dance can move the lamp to neutral first.",
    preconditions: "Checks run before reserving resources by default. With after_setup=True, a check runs after setup, as when a dance confirms the lamp reached neutral.",
    invariants: "Checks that must keep passing, even while resources are lent. Follow object stops if multiple matches appear or the original track is lost.",
    cleanup: "Steps the controller runs before releasing resources, even if the main work failed or was cancelled.",
    postconditions: "Checks that run after cleanup to verify the final state. For example, did the lamp return to neutral?",
    recovery: "If a postcondition fails, the controller tries these corrective steps once and checks again. The run still counts as failed.",
  },
  "Child steps": {
    call: "Start a child behavior and wait for its result. For example, a dance calls neutral during setup.",
    when: "Check a condition once. Run the step if true or skip it successfully if false.",
    sequence: "Run steps in order. A required failure stops the sequence. The last step supplies the result.",
    parallel: "Run steps together and wait for all of them. If a required step fails, cancel the remaining steps.",
    race: "Run steps together. The first success wins and cancels the rest. Other steps can keep trying if one fails.",
    fallback: "Try alternatives in order until one succeeds. For example, try a backup camera if the main camera fails.",
    retry: "Repeat a failed step until it succeeds or reaches the limit. With attempts set to 3, you get the first try and up to two retries.",
    loop: "Repeat a step while its condition holds, up to a limit. Check before each pass, including the first.",
    optional: "Let the parent continue with an empty result if the child fails. Controller faults still stop the run.",
    forward_arguments: "Pass the parent’s arguments to the child. Values set on the child call override matching arguments.",
  },
  "Inputs and outputs": {
    "custom arguments": "The arguments field defines what you can pass when starting a run. For example, tell follow_object to track a bottle.",
    configuration: "Settings the behavior reuses across runs. For example, acknowledge nods three times by default.",
    "result constraints": "The controller checks the final result against result_schema. For example, acknowledge must return the number of completed nods in an integer field called cycles.",
    listens: "Deliver observations to this active run without starting another one.",
    delegates: "Request independently admitted runs and track their receipts.",
    emits: "A behavior sends a notification when something happens. For example, a person_detected event could trigger a greeting.",
    provides: "Other behaviors can read the latest data whenever they need it. For example, follow_object reads object positions from detect_objects.",
  },
  Dependencies: {
    operations: "Commands the behavior needs from the robot adapter. For example, acknowledge uses the SDK’s nod operation.",
    streams: "Live data the behavior needs from the robot adapter. For example, detect_objects reads camera frames from camera.rgb.",
    ready: "Another behavior must be running and ready to supply compatible data. For example, follow_object needs tracks from detect_objects.",
  },
  Concurrency: {
    reject: "When all instances are busy, refuse another request for this behavior.",
    reuse: "An equivalent request can share the existing run. Asking to follow the same bottle twice returns the same run ID.",
    replace: "When all instances are busy, cancel an existing run to make room for the new request.",
    queue: "When all instances are busy, let new requests wait in order for a free slot.",
    "multiple instances": "The behavior allows more than one run at a time. Each run still needs access to its resources.",
  },
  "Resource policy": {
    "optional operations": "The handler can request an effect for one pass. Foreground work can stop it while the primary task continues.",
    yield_to_optional: "This background behavior can be interrupted when an optional operation needs its resources.",
    loans: "Behaviors that lend or borrow a resource under this profile. For example, follow_object lends motion to acknowledge while the lamp nods.",
    wait: "If a required resource is busy, wait for it to become available until the acquisition deadline.",
    interrupts: "The profile permits this requester to interrupt specific owners.",
    interruptible_by: "The profile permits these requesters to take over a conflicting resource.",
  },
};

// Profiles can register additional dependency checks.
for (const {kind} of specs.flatMap(s => s.dependencies)) {
  if (!Object.hasOwn(groups.Dependencies, kind)) {
    groups.Dependencies[kind] = kind === "model"
      ? "The behavior needs a model file. For example, detect_objects needs the object detector model to recognize objects in camera frames."
      : "The profile checks this dependency before startup. Open a listed behavior to see what it requires.";
  }
}

function featureLabel(group, key) {
  const button = el("button", "", code(key));
  button.setAttribute("aria-label", key);
  const tip = el("span", "feature-tip", groups[group][key]);
  const wrapper = el("div", "feature-help", button, tip);
  tip.id = "help-" + encodeURIComponent(group + "-" + key);
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  button.setAttribute("aria-describedby", tip.id);

  function reveal() {
    hideFeatureHelp();
    tip.hidden = false;
    tip.classList.toggle("above", button.getBoundingClientRect().bottom + tip.offsetHeight > innerHeight);
  }
  wrapper.onpointerenter = event => { if (event.pointerType === "mouse") reveal(); };
  wrapper.onpointerleave = event => { if (event.pointerType === "mouse") tip.hidden = true; };
  button.onfocus = () => { if (button.matches(":focus-visible")) reveal(); };
  button.onblur = () => { tip.hidden = true; };
  button.onclick = event => {
    if (event.pointerType === "touch" && !tip.hidden) tip.hidden = true;
    else reveal();
  };
  return wrapper;
}

function hideFeatureHelp() {
  const tip = document.querySelector(".feature-tip:not([hidden])");
  if (tip) tip.hidden = true;
}

document.addEventListener("keydown", event => { if (event.key === "Escape") hideFeatureHelp(); });
document.addEventListener("pointerdown", event => {
  if (!event.target.closest(".feature-help")) hideFeatureHelp();
});

function review(s) {
  const notes = [];
  const mention = label => notes.push(el("p", "", peer(s.name), "  " + label));
  for (const [event, listeners] of Object.entries(s.listeners)) {
    if (!listeners.length) mention("emits “" + event + "” with no subscribing behavior.");
  }
  return notes;
}

function resourceMatrix() {
  const columns = [...new Set(Object.values(matrix).flatMap(row => keys(row.access)))].sort();
  const table = el("table", "", el("thead", "", el("tr", "",
    ...["Behavior", ...columns, "Required conflicts", "Borrows from", "Interrupts"].map(label => el("th", "", label)))));
  const body = el("tbody", "");
  for (const [name, row] of Object.entries(matrix)) {
    const r = entries[name].resources;
    body.append(el("tr", "", el("th", "", peer(name, "acquiring")),
      ...columns.map(key => el("td", "", row.access[key] || "—")),
      ...[row.required_conflicts, r.borrows_from, r.interrupts].map(group =>
        el("td", "", keys(group).join(", ") || "—"))));
  }
  table.append(body);
  return el("details", "matrix", el("summary", "", "Resource matrix"),
    note("Conflicts show required access that overlaps another root's write or requires a write itself. Select a behavior for its permissions."),
    el("div", "", table));
}

function usage(filter = "used") {
  const area = $("usage");
  const rows = Object.entries(groups).map(([label, features]) => [label,
    keys(features).map(f => [f, specs.filter(s => label === "Dependencies"
      ? s.dependencies.some(d => d.kind === f) : s.features.includes(f))])]);
  const unused = rows.flatMap(([, items]) => items.filter(([, matches]) => !matches.length));
  const options = el("div", "options");
  for (const [key, text] of [["used", "In use"], ["overrides", "Overrides"], ["all", "Available"], ["unused", "Unused (" + unused.length + ")"]]) {
    const button = el("button", "", text);
    button.setAttribute("aria-pressed", key === filter);
    button.onclick = () => usage(key);
    options.append(button);
  }
  area.replaceChildren(el("h1", "", "Contract usage"),
    note("Counts include all " + specs.length + " resolved behaviors, including private children. Hover, focus or tap a name for help."),
    resourceMatrix(), options,
    note({
      used: "Features used in this profile, including defaults.",
      overrides: "Features beyond the defaults. Hidden defaults include " + defaults.join(", ") + ".",
      all: "All available features, including defaults and unused options.",
      unused: "Available features that no behavior in this profile uses.",
    }[filter]));
  const notes = specs.flatMap(review);
  if (notes.length && filter !== "unused") area.append(el("div", "review", heading("Worth reviewing"), ...notes));
  for (const [label, items] of rows) {
    const section = el("section", "", el("h2", "", label));
    for (const [key, matches] of items) {
      if (filter === "unused" && matches.length) continue;
      if ((filter === "used" || filter === "overrides") && !matches.length) continue;
      if (filter === "overrides" && label !== "Dependencies" && defaults.includes(key)) continue;
      section.append(el("div", "feature" + (matches.length ? "" : " unused"), featureLabel(label, key),
        el("strong", "", String(matches.length)), el("div", "links",
          ...matches.length ? matches.map(s => peer(s.name, label === "Resource policy" ? "acquiring" :
            key === "invariants" ? "running" : undefined)) : ["Unused in this profile"])));
    }
    if (section.children.length > 1) area.append(section);
  }
  if (!area.querySelector("section")) area.append(note("No matching features in this profile."));
}

function currentPath() {
  const fallback = [initial.name, startPhase(initial)];
  let path;
  try {
    path = location.hash.split("/").slice(1).map(decodeURIComponent);
  } catch {
    return fallback;
  }
  if (!path.length || path.length % 2) return fallback;
  for (let i = 0; i < path.length; i += 2) {
    if (!Object.hasOwn(entries, path[i])) return fallback;
    const s = entries[path[i]];
    if (!phases(s, i > 0 || privateChild(s)).some(([name]) => name === path[i + 1])) return fallback;
    if (i && !s.callers.some(([parent, field]) =>
      parent === path[i - 2] && stepPhase[field] === path[i - 1])) return fallback;
  }
  return path;
}

function show() {
  const coverage = location.hash === "#usage";
  $("usage").hidden = !coverage;
  $("flow").hidden = coverage;
  $("usage-tab").classList.toggle("active", coverage);
  $("flow-tab").classList.toggle("active", !coverage);
  if (coverage) {
    usage();
    return;
  }
  const path = currentPath();
  const s = entries[path.at(-2)];
  const child = path.length > 2 || privateChild(s);
  const stages = phases(s, child);
  $("flow-tab").href = href(path);
  for (const item of $("library").querySelectorAll(".item")) {
    item.classList.toggle("active", item.dataset.name === s.name);
    if (item.dataset.name === s.name) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  const context = href(path.slice(0, -1));
  if ($("diagram").dataset.context !== context) {
    diagram(s, path, child, stages);
    $("diagram").dataset.context = context;
    $("diagram").scrollTop = 0;
    $("technical").open = false;
    $("library").querySelector(".active")?.scrollIntoView({block:"nearest", inline:"nearest"});
  }
  for (const item of $("phases").children) {
    if (item.hash === href(path)) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  }
  inspectPhase(s, path, child, stages);
}

function setMotion(paused) {
  $("preview").classList.toggle("paused", paused);
  $("motion").replaceChildren(icon(paused ? "play" : "pause"), paused ? "Play animation" : "Pause animation");
}

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
setMotion(reducedMotion.matches);
reducedMotion.onchange = event => setMotion(event.matches);
$("motion").onclick = () => setMotion(!$("preview").classList.contains("paused"));
$("technical").ontoggle = () => {
  if ($("technical").open) $("technical").scrollIntoView({block:"start"});
};
$("profile").textContent = [robot, config].filter(Boolean).join(" / ");
$("count").textContent = specs.length;
$("filter").oninput = () => { library(); show(); };
window.addEventListener("hashchange", show);
library();
show();
