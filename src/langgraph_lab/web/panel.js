// The tabs of the observability panel. Each function gets one context object and returns elements.
import { forget, writer } from "./trace.js";
import { h, inline, json, markdown, python, seconds } from "./text.js";

export const TABS = { steps: "Steps", trace: "Trace", state: "State", memory: "Memory", checkpoints: "Checkpoints", stream: "Stream", code: "Code", notes: "Notes" };

const hint = (text) => h("p", { class: "hint", html: inline(text) });
const empty = (text) => h("p", { class: "quiet", html: inline(text) });
const shown = (value) => h("pre", { class: "json" }, value === undefined ? "" : json(value));

function toggled(ctx, key, summary, body) {
  const box = h("details", { open: ctx.open.has(key) }, h("summary", {}, summary));
  if (ctx.open.has(key)) box.append(body());
  box.addEventListener("toggle", () => {
    if (box.open === ctx.open.has(key)) return;
    ctx.open[box.open ? "add" : "delete"](key);
    if (box.open && box.children.length === 1) box.append(body());
  });
  return box;
}

const chips = (choices, chosen, pick) =>
  h("div", { class: "chips" }, Object.entries(choices).map(([id, name]) =>
    h("button", { class: "chip", "aria-pressed": String(chosen(id)), onclick: () => pick(id) }, name)));

// ---------------------------------------------------------------- Steps
export function steps(ctx) {
  if (!ctx.view.notes.length) return [hint("Every step of a run is explained here, in order."), empty("Click an experiment to start.")];
  const rows = ctx.view.notes.map((n) => {
    const concept = ctx.concepts[n.concept];
    return h("li", { class: n.tone },
      h("time", {}, seconds(n.t)),
      h("span", { html: inline(n.text) }),
      concept ? h("button", { class: "chip", onclick: () => ctx.showConcept(concept.id) }, concept.name) : h("span"));
  });
  return [hint("What happened, in order. Click a label on the right to learn the idea behind a line. Yellow lines come from the code of the lab."), h("ol", { class: "steps" }, rows)];
}

// ---------------------------------------------------------------- Trace
function message(m) {
  const calls = (m.tool_calls ?? []).map((c) => `${c.name}(${JSON.stringify(c.args)})`).join("\n");
  const who = { human: "human", ai: "model", system: "system", tool: `tool result${m.name ? `: ${m.name}` : ""}` }[m.message] ?? m.message;
  return h("div", { class: "msg" }, h("b", {}, who), [m.text, calls].filter(Boolean).join("\n"));
}

function detail(span) {
  const part = (title, ...body) => h("div", {}, h("h4", {}, title), body);
  const out = [];
  if (span.kind === "model") {
    if (span.messages?.length) out.push(part(`The model got ${span.messages.length} message${span.messages.length > 1 ? "s" : ""}`, span.messages.map(message)));
    if (span.tools?.length) out.push(part("Tools it may use", h("span", { class: "mono" }, span.tools.join(", "))));
    if (span.schema) out.push(part("The answer must fit the schema", h("span", { class: "mono" }, span.schema)));
    if (span.output) out.push(part("It answered", span.output.message ? message(span.output) : shown(span.output)));
    if (span.usage?.total_tokens) out.push(part("Tokens", `${span.usage.input_tokens} in, ${span.usage.output_tokens} out. Model: ${span.model}`));
  } else {
    out.push(part("Input", shown(span.input)));
    if (span.output !== undefined && span.output !== null) out.push(part(span.kind === "step" ? "Update it returned" : "Output", shown(span.output)));
  }
  if (span.error) out.push(part("Error", shown(span.error)));
  return h("div", { class: "detail" }, out);
}

export function trace(ctx) {
  const { spans, end } = ctx.view;
  if (!spans.length) return [hint("A trace shows how long each step, model call and tool took, and what went in and out. LangSmith shows the same tree."), empty("Click an experiment to start.")];
  const total = Math.max(end, 1);
  const models = spans.filter((s) => s.kind === "model");
  const sum = (key) => models.reduce((n, s) => n + (s.usage?.[key] ?? 0), 0);
  const tile = (value, name) => h("div", {}, h("b", {}, value), name);
  const rows = spans.flatMap((s) => {
    const to = s.to ?? end, left = (s.from / total) * 100;
    const open = ctx.open.has(s.id);
    const note = s.error ? ", failed" : s.state === "waiting" ? ", waits" : s.cached ? ", from the cache" : s.reused ? ", reused" : "";
    const bar = h("button", {
      class: `bar${s.error ? " failed" : ""}${s.state === "waiting" ? " waited" : ""}`, "aria-expanded": String(open),
      title: `${s.name}${note}: ${seconds(s.from)} to ${seconds(to)}`,
      onclick: () => { ctx.open[open ? "delete" : "add"](s.id); ctx.redraw(); },
    },
      h("span", { class: "name", style: `padding-left:${s.depth * 13}px` }, s.name + note),
      h("span", { class: "lane" }, h("span", { class: `mark k-${s.kind}${s.reused || s.cached ? " reused" : ""}${s.to === undefined ? " open" : ""}`, style: `left:${Math.min(left, 99)}%;width:${Math.max(((to - s.from) / total) * 100, 0.6)}%` })),
      h("span", { class: "took" }, seconds(to - s.from)));
    return open ? [bar, detail(s)] : [bar];
  });
  return [
    h("div", { class: "tiles" }, tile(seconds(end), "total time"), tile(models.length, "model calls"), tile(spans.filter((s) => s.kind === "tool").length, "tool calls"), tile(`${sum("input_tokens")} / ${sum("output_tokens")}`, "tokens in / out")),
    h("div", { class: "legend" }, [["step", "Step (node or task)"], ["model", "Model call"], ["tool", "Tool call"]].map(([k, name]) => h("span", {}, h("i", { class: `k-${k}` }), name))),
    h("div", { class: "bars" }, rows),
    h("div", { class: "axis" }, h("div"), h("div", {}, h("span", {}, "0"), h("span", {}, seconds(total / 2)), h("span", {}, seconds(total))), h("div")),
    h("p", { class: "hint", style: "margin-top:10px" }, "Click a line to see exactly what went in and came out. The time that it waited for you is left out."),
  ];
}

// ---------------------------------------------------------------- State
function table(values, before, channels) {
  const names = [...new Set([...Object.keys(channels ?? {}), ...Object.keys(values)])].filter((k) => !k.startsWith("__"));
  return h("div", { class: "wide", style: "overflow-x:auto" }, h("table", {},
    h("tr", {}, ["Key", "Merge rule", "Value"].map((t) => h("th", {}, t))),
    names.map((name) => {
      const changed = JSON.stringify(values[name]) !== JSON.stringify(before?.[name]);
      const rule = channels?.[name];
      return h("tr", { class: changed ? "changed" : "" },
        h("td", { class: "mono" }, name, changed ? h("div", { class: "small quiet" }, "changed") : ""),
        h("td", { class: "small quiet" }, rule?.reducer ? `reducer ${rule.reducer}` : "last value"),
        h("td", {}, h("div", { class: "scroll" }, name in values ? shown(values[name]) : h("span", { class: "quiet small" }, "not set"))));
    })));
}

export function state(ctx) {
  const all = ctx.events.filter((e) => e.type === "values" && e.data && typeof e.data === "object" && !Array.isArray(e.data));
  const intro = hint("The state after the last finished super-step. A blue edge marks what that step changed. Move the slider under the graph to go back in time.");
  if (!all.length) return [intro, empty(ctx.events.length ? "This graph has no shared state yet. A functional API entrypoint keeps only its return value." : "Click an experiment to start.")];
  const own = all.filter((e) => !e.ns.length);
  const out = [intro];
  if (own.length) out.push(table(own.at(-1).data, own.at(-2)?.data, ctx.graph?.root.channels));
  const inner = new Map();
  for (const e of all) if (e.ns.length) inner.set(e.ns.join("|"), [...(inner.get(e.ns.join("|")) ?? []), e.data]);
  for (const [ns, list] of inner) {
    const name = ns.split("|").at(-1).split(":")[0];
    out.push(h("div", { style: "margin-top:12px" }, toggled(ctx, `ns:${ns}`, h("span", { html: inline(`Own state of the subgraph \`${name}\`, namespace \`${ns.slice(0, name.length + 9)}…\``) }),
      () => table(list.at(-1), list.at(-2), ctx.graph?.subgraphs[name]?.channels))));
  }
  return out;
}

// ---------------------------------------------------------------- Memory
export function memory(ctx) {
  const { snapshot, memories } = ctx;
  const values = snapshot?.values ?? {};
  const conversation = Array.isArray(values.messages) ? values.messages : [];
  const keys = Object.keys(typeof values === "object" ? values : {}).filter((k) => !k.startsWith("__"));
  const touched = ctx.events.filter((e) => e.type === "store");
  const inner = Object.entries(snapshot?.namespaces ?? {}).filter(([name]) => name);
  return [
    hint("Short-term memory is the saved state of one thread. Long-term memory is the store, which all threads share. Start a new thread: the left side is empty again, the right side stays."),
    h("div", { class: "two" },
      h("div", { class: "memory" },
        h("h3", {}, "Short-term: this thread"),
        h("p", { html: inline(ctx.thread ? `Checkpointer, \`thread_id\` \`${ctx.thread.slice(0, 8)}…\`, ${snapshot?.checkpoints.length ?? 0} checkpoints` : "No thread yet") }),
        conversation.length ? conversation.map(message) : keys.map((k) => h("div", { class: "item" }, h("span", {}, h("small", {}, k), String(typeof values[k] === "string" ? values[k] : JSON.stringify(values[k])).slice(0, 160)))),
        values.summary ? h("div", { class: "item" }, h("span", {}, h("small", {}, "summary of older messages"), values.summary)) : "",
        inner.length ? h("div", { class: "small quiet", style: "margin-top:8px" }, h("b", {}, "Subgraphs saved their own checkpoints: "), inner.map(([name, n]) => h("div", { class: "mono" }, `${name.replace(/:([0-9a-f]{6})[0-9a-f-]+/g, ":$1…")} (${n})`))) : ""),
      h("div", { class: "memory" },
        h("h3", {}, "Long-term: all threads"),
        h("p", {}, `Store, ${memories.length} item${memories.length === 1 ? "" : "s"}, grouped by namespace`),
        memories.length ? memories.map((m) => h("div", { class: "item" },
          h("span", {}, h("small", {}, m.namespace.join(" / ")), m.value.text ?? JSON.stringify(m.value)),
          h("button", { class: "link", "aria-label": `Forget: ${m.value.text ?? m.key}`, onclick: () => ctx.forget(m) }, "Forget"))) : empty("Nothing yet. Try the lab about memory."))),
    h("h3", { style: "font-size:14.5px;margin-bottom:4px" }, "Reads and writes in this run"),
    touched.length ? touched.map((e) => h("div", { class: "item" }, h("span", { html: inline(e.op === "put"
      ? `**Wrote** to \`${e.namespace.join(" / ")}\`: ${e.value.text ?? JSON.stringify(e.value)}`
      : `**Searched** \`${e.namespace.join(" / ")}\`${e.query ? ` for “${e.query}”` : ""}: ${e.found} found${e.items.length ? `. ${e.items.map((i) => `${i.value.text ?? i.key}${i.score != null ? ` (${i.score.toFixed(2)})` : ""}`).join("; ")}` : ""}`) }), h("small", {}, seconds(e.t)))) : empty("This run did not use the store."),
  ];
}

// ---------------------------------------------------------------- Checkpoints
export function checkpoints(ctx) {
  const intro = hint("LangGraph saves the state after every super-step. **Replay** runs again from a checkpoint. **Fork** changes values first, then goes on. The old history stays.");
  const points = ctx.snapshot?.checkpoints ?? [];
  if (!points.length) return [intro, empty(ctx.live ? "The list appears when the run ends." : "Click an experiment to start.")];
  const byId = Object.fromEntries(points.map((p) => [p.id, p]));
  const line = new Set();
  for (let p = points[0]; p && !line.has(p.id); p = byId[p.parent]) line.add(p.id);
  const channels = ctx.graph?.root.channels ?? {};
  return [intro, points.map((p, i) => {
    const plain = Object.fromEntries(Object.entries(p.values && typeof p.values === "object" ? p.values : {}).filter(([k]) => channels[k] && !channels[k].reducer));
    const editing = ctx.fork?.id === p.id;
    const box = h("div", { class: `point${i === 0 ? " now" : ""}` },
      h("header", {},
        h("b", {}, `Step ${p.step}`),
        h("span", { class: "small quiet" }, { input: "input arrived", loop: "after a super-step", update: "changed by a fork", fork: "copied for a replay" }[p.source] ?? p.source),
        h("span", { class: "small", html: inline((p.next.length ? `next: ${[...new Set(p.next)].map((n) => `\`${n}\`${p.next.filter((x) => x === n).length > 1 ? ` ×${p.next.filter((x) => x === n).length}` : ""}`).join(", ")}` : "finished") + (p.interrupted ? (i ? ", an interrupt paused here" : ", **waits for you**") : "") + (p.error ? ", **failed**" : "") + (line.has(p.id) ? "" : " · other branch")) }),
        p.next.length ? h("button", { class: "button", disabled: ctx.live, onclick: () => ctx.replay(p) }, "Replay") : "",
        p.next.length && Object.keys(plain).length ? h("button", { class: "button", disabled: ctx.live, onclick: () => ctx.editFork(editing ? null : { id: p.id, text: JSON.stringify(plain, null, 2) }) }, editing ? "Cancel" : "Fork…") : ""));
    if (editing) {
      const area = h("textarea", { "aria-label": "Values as JSON", spellcheck: "false", value: ctx.fork.text, oninput: (e) => (ctx.fork.text = e.target.value) });
      box.append(h("p", { class: "hint", style: "margin-top:7px" }, "Change values, then run. Keys with a reducer are not listed, because an update is merged into them and does not replace them."), area,
        h("div", {}, h("button", { class: "button main", onclick: () => ctx.runFork(p, plain) }, "Run from here"), h("span", { role: "alert", style: "margin-left:10px;color:var(--bad)" }, ctx.fork.error ?? "")));
    }
    box.append(toggled(ctx, `cp:${p.id}`, h("span", { class: "small mono quiet" }, `checkpoint_id ${p.id.slice(0, 13)}…`), () => shown(p.values)));
    return box;
  })];
}

// ---------------------------------------------------------------- Stream
const MODES = {
  tasks: "A task starts or ends", checkpoints: "A checkpoint is saved", updates: "What a node returned", values: "The whole state after a step",
  messages: "Tokens of a model", custom: "Data that a node sends itself", callbacks: "Model and tool calls (LangChain callbacks)", store: "Long-term memory (this app reports it)",
};
const mode = (e) => e.mode ?? (e.type === "store" ? "store" : /^(llm|tool)_/.test(e.type) ? "callbacks" : "app");

export function stream(ctx) {
  const rows = [], writing = new Map();
  for (const e of ctx.events) {
    if (e.type === "llm_start") forget(writing, e.node);
    const m = mode(e);
    if (ctx.mode && ctx.mode !== m) continue;
    const row = { e, m, text: "", count: 0 };
    if (e.type !== "token") { rows.push(row); continue; }
    const mine = writer(writing, e, () => (rows.push(row), row)); // One row for each answer.
    mine.text += e.text;
    mine.count++;
  }
  return [
    hint(`The raw events. \`graph.astream(input, config, stream_mode=[…], subgraphs=True)\` yields them while the graph runs. ${ctx.mode ? `**${ctx.mode}**: ${MODES[ctx.mode] ?? "start and end, sent by this app"}.` : "Choose a mode to see only its events."}`),
    chips({ "": "all", ...Object.fromEntries(Object.keys(MODES).map((k) => [k, k])) }, (id) => (ctx.mode ?? "") === id, ctx.setMode),
    rows.length ? rows.map(({ e, m, text, count }) => {
      const { type, seq, t, notes, mode: __, ...data } = e;
      const short = type === "token" ? `${count} chunks from ${e.node}: ${text}` : `${type}${e.name ? ` ${e.name}` : ""}${type === "checkpoint" ? ` step ${e.step}` : ""}${type === "store" ? ` ${e.op}` : ""}${e.ns?.length ? ` in ${e.ns.at(-1).split(":")[0]}` : ""} ${type.endsWith("s") ? JSON.stringify(e.data) : ""}`;
      return h("div", { class: "raw" }, h("span", { class: "small quiet" }, m), toggled(ctx, `raw:${t}:${seq}`, short.slice(0, 160), () => shown(type === "token" ? { text, ns: e.ns } : data)));
    }) : empty(ctx.events.length ? "This run has no such events." : "Click an experiment to start."),
  ];
}

// ---------------------------------------------------------------- Code
export function code(ctx) {
  const source = ctx.lab.source.replace(/\s+$/, "");
  const lines = source.split("\n");
  let from = -1, to = -1;
  const name = ctx.node?.name;
  if (name) {
    from = lines.findIndex((l) => new RegExp(`^\\s*(async )?def ${name.replace(/\W/g, ".")}\\(`).test(l));
    if (from < 0) from = lines.findIndex((l) => l.includes(`"${name.split(".")[0].split("[")[0]}"`) || l.includes(`${name.split(".")[0].split("[")[0]}(`));
    else {
      const depth = lines[from].search(/\S/);
      to = from + 1;
      while (to < lines.length && (!lines[to].trim() || lines[to].search(/\S/) > depth || /^\s*\)/.test(lines[to]))) to++;
      while (from > 0 && lines[from - 1].trim().startsWith("@")) from--;
      while (!lines[to - 1].trim()) to--;
    }
    if (from >= 0 && to < 0) to = from + 1;
  }
  const html = python(source).split("\n").map((l, i) => `<span class="l${i >= from && i < to ? " hit" : ""}">${l}</span>`).join("");
  return [
    hint(name ? (from < 0 ? `\`${name}\` has no code of its own in this file. A library adds this node.` : `Marked: \`${name}\`. Click another node in the graph to jump there.`) : `This is all the code of the lab: \`${ctx.lab.file}\`. Click a node in the graph to jump to its function.`),
    h("pre", { class: "code", html }),
  ];
}

// ---------------------------------------------------------------- Notes
export function notes(ctx) {
  const { text, questions } = splitNote(ctx.notes[ctx.lab.id] ?? "");
  return [
    h("div", { class: "chips" }, ctx.lab.concepts.map((id) => h("button", { class: "chip", onclick: () => ctx.showConcept(id) }, ctx.concepts[id].name))),
    h("div", { class: "prose", html: markdown(text) }),
    questions.length ? h("h2", { style: "font-size:17px;margin:18px 0 8px" }, "Interview questions") : "",
    questions.map(question),
  ];
}

export const question = (q) =>
  h("details", { class: "qa" }, h("summary", { html: inline(q.question) }), h("div", { class: "prose", html: markdown(q.answer) }));

/** A note ends with "## Interview questions". Each "### " below it is one question. */
export function splitNote(source) {
  const [text, rest = ""] = source.split(/^## Interview questions\s*$/m);
  const questions = rest.split(/^### /m).slice(1).map((part) => {
    const [first, ...answer] = part.split("\n");
    return { question: first.trim(), answer: answer.join("\n").trim() };
  });
  return { text: text.trim(), questions };
}
