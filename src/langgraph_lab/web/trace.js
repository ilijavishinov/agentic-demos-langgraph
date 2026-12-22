// Turns the list of events into what the panel shows. Everything is computed from the events,
// so the slider can go back to any moment.

/** Runs that belong together: a message, and the answers or continuations that followed it. */
export function groups(runs) {
  const found = [];
  for (const run of runs) {
    if (!found.length || !["resume", "continue"].includes(run.request.kind)) found.push([]);
    found.at(-1).push(run);
  }
  return found;
}

/** One list of events with one clock. The time spent waiting for a person is left out. */
export function join(group = []) {
  const events = [];
  let offset = 0;
  for (const run of group) {
    for (const e of run.events) events.push({ ...e, t: e.t + offset });
    offset = events.at(-1)?.t ?? offset;
  }
  return events;
}

/** Parallel nodes write at the same time. Each one keeps its own text, or the words would mix. */
export function writer(all, e, make) {
  const key = `${e.node}|${e.ns.join("|")}`;
  if (!all.has(key)) all.set(key, make());
  return all.get(key);
}

/** A new model call of this node starts a new text. */
export function forget(all, node) {
  for (const key of all.keys()) if (key.startsWith(`${node}|`)) all.delete(key);
}

export function derive(events) {
  const view = { nodes: {}, used: {}, spans: [], notes: [], checkpoints: [], inner: {}, status: "", end: 0, writing: new Map() };
  const tasks = new Map(), calls = new Map();
  const structured = new Set(); // Nodes whose model fills a schema. That is JSON for the program, not for reading.
  // For each graph that runs: the nodes of this super-step and of the last one. They tell which edges were used.
  const steps = new Map();
  const stepOf = (ns, graph) => {
    const key = ns.join("|");
    if (!steps.has(key)) steps.set(key, { graph, before: ["__start__"], now: [], running: 0 });
    return steps.get(key);
  };
  const arrive = (graph, step, name) => {
    if (step.now.length && !step.running) { step.before = step.now; step.now = []; }
    for (const from of step.before) (view.used[graph] ??= new Set()).add(`${from}>${name}`);
  };

  const node = (graph, name) => {
    const all = (view.nodes[graph] ??= {});
    return (all[name] ??= { ids: new Set(), running: 0, state: "" });
  };

  for (const e of events) {
    view.end = Math.max(view.end, e.t);
    for (const n of e.notes ?? []) view.notes.push({ ...n, t: e.t });
    switch (e.type) {
      case "start":
        view.status = "running";
        node("", "__start__").state = "done";
        if (e.kind === "input") steps.clear();
        else for (const s of steps.values()) Object.assign(s, { now: [], running: 0 }); // The step that waited starts again.
        break;
      case "task_start": {
        const n = node(e.graph, e.name);
        n.ids.add(e.id);
        const span = { id: `${e.id}:${e.seq}:${e.t}`, task: e.id, kind: "step", name: e.name, graph: e.graph, from: e.t, input: e.input, reused: e.reused, depth: e.ns.length * 2 };
        view.spans.push(span);
        tasks.set(e.id, span);
        const step = stepOf(e.ns, e.graph);
        arrive(e.graph, step, e.name);
        step.now.push(e.name);
        if (e.ns.length) node(e.graph, "__start__").state = "done";
        if (e.reused) { n.state = "done"; span.to = e.t; break; }
        step.running++;
        n.running++;
        n.state = "running";
        break;
      }
      case "task_end": {
        const n = node(e.graph, e.name), span = tasks.get(e.id);
        n.running = Math.max(0, n.running - 1);
        const state = e.error ? "failed" : e.interrupts.length ? "waiting" : "done";
        n.last = state === "done" ? n.last : state;
        n.state = n.running ? "running" : state;
        if (span) Object.assign(span, { to: e.t, output: e.result, error: e.error, state, cached: e.cached });
        stepOf(e.ns).running--;
        // When a step is done, the graph that ran inside it has reached its end.
        const inside = [...e.ns, `${e.name}:${e.id}`].join("|");
        for (const [key, step] of steps) if (key === inside && state === "done") {
          arrive(step.graph, step, "__end__");
          node(step.graph, "__end__").state = "done";
        }
        break;
      }
      case "checkpoint": {
        const point = { ...e };
        if (e.ns.length) { (view.inner[e.graph ?? e.ns.at(-1).split(":")[0]] ??= []).push(point); break; }
        view.checkpoints.push(point);
        break;
      }
      case "llm_start": case "tool_start": {
        const parent = tasks.get(e.parent);
        const span = { id: e.id, kind: e.type === "llm_start" ? "model" : "tool", name: e.type === "llm_start" ? "Model call" : e.name, from: e.t, input: e.input, messages: e.messages, tools: e.tools, schema: e.schema, model: e.model, depth: (parent?.depth ?? 0) + 1, parent: e.parent };
        // Under its step, behind the calls that are there already.
        let at = parent ? view.spans.indexOf(parent) + 1 : view.spans.length;
        while (at < view.spans.length && view.spans[at].depth > (parent?.depth ?? 0)) at++;
        view.spans.splice(at, 0, span);
        calls.set(e.id, span);
        if (e.type === "llm_start") {
          forget(view.writing, e.node);
          structured[e.schema ? "add" : "delete"](e.node);
        }
        break;
      }
      case "llm_end": case "tool_end": {
        const span = calls.get(e.id);
        if (span) Object.assign(span, { to: e.t, output: e.output, error: e.error, usage: e.usage });
        if (![...calls.values()].some((c) => c.kind === "model" && c.to === undefined)) view.writing.clear();
        break;
      }
      case "token":
        if (!structured.has(e.node)) writer(view.writing, e, () => ({ node: e.node, text: "" })).text += e.text;
        break;
      case "end":
        view.status = e.status;
        for (const span of view.spans) span.to ??= e.t;
        for (const all of Object.values(view.nodes)) for (const n of Object.values(all)) {
          if (n.running) { n.running = 0; n.state = e.status === "error" ? "failed" : "done"; }
        }
        if (e.status === "done") {
          node("", "__end__").state = "done";
          const step = stepOf([]);
          step.running = 0;
          arrive("", step, "__end__");
        }
    }
  }
  // Inner steps belong under the step that contains them, not at the place where they started.
  view.spans = nest(view.spans, events);
  return view;
}

/** Puts the steps of a subgraph below the task in whose namespace they run. */
function nest(spans, events) {
  const owner = new Map();
  for (const e of events) if (e.type === "task_start" && e.ns.length) owner.set(e.id, e.ns.at(-1).split(":")[1]);
  const children = new Map(), roots = [];
  for (const span of spans) {
    const parent = span.kind === "step" ? owner.get(span.task) : span.parent;
    const known = parent && spans.some((s) => s.kind === "step" && s.task === parent);
    if (known) children.set(parent, [...(children.get(parent) ?? []), span]);
    else roots.push(span);
  }
  const out = [];
  const seen = new Set();
  const walk = (span, depth) => {
    if (seen.has(span)) return;
    seen.add(span);
    out.push({ ...span, depth });
    if (span.kind !== "step") return;
    // A resumed task has two bars with one id. Its calls go to the bar during which they ran.
    const same = spans.filter((s) => s.kind === "step" && s.task === span.task);
    const next = same.find((s) => s.from > span.from)?.from ?? Infinity;
    for (const child of children.get(span.task) ?? []) {
      if (child.from >= span.from - 60 && child.from < next - (next === Infinity ? 0 : 1)) walk(child, depth + 1);
    }
  };
  roots.forEach((span) => walk(span, 0));
  spans.forEach((span) => { if (!seen.has(span)) walk(span, 0); });
  return out;
}
