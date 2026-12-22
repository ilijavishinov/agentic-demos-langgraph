// The page: list of labs on the left, the conversation in the middle, the panel on the right.
import { drawGraph } from "./map.js";
import * as panel from "./panel.js";
import { h, inline, markdown } from "./text.js";
import { derive, groups, join } from "./trace.js";

const $ = (id) => document.getElementById(id);
const stored = (key, fallback) => { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } };
const store = (key, value) => localStorage.setItem(key, JSON.stringify(value));

const S = {
  labs: [], concepts: {}, notes: {}, providers: [], users: [],
  lab: null, options: {}, graph: null,
  thread: null, runs: [], snapshot: null, threads: [], memories: [],
  live: null, // {abort} while a run is going
  group: null, // which message of the thread the panel shows; null is the last one
  cut: null, // how many events the panel shows; null is all of them
  tab: stored("tab", "steps"), node: null, open: new Set(), mode: "", fork: null, lastTry: -1, failure: "",
  provider: stored("provider", "simulated"), user: "ana", pace: stored("pace", 1),
  seen: new Set(stored("seen", [])), known: new Set(stored("known", [])),
};

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({ error: `The server answered with ${response.status}.` }));
  if (!response.ok) throw new Error(data.error);
  return data;
}
const post = (path, body, signal) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });

// ---------------------------------------------------------------- Running
async function run(kind, extra = {}) {
  if (S.live) return;
  const last = S.runs.at(-1)?.request;
  // An open run goes on with the graph and the model that it started with.
  const options = kind === "input" || !last ? { ...S.options } : last.options;
  const provider = kind === "input" || !last ? S.provider : last.provider;
  const user = kind === "input" || !last ? S.user : last.user;
  const request = { kind, text: "", options, provider, user, ...extra };
  const entry = { request, status: "running", events: [] };
  const lab = S.lab.id;
  S.runs.push(entry);
  Object.assign(S, { live: { abort: new AbortController() }, group: null, cut: null, fork: null, failure: "" });
  const mine = S.live;
  draw();
  try {
    const response = await post("/api/run", { lab, thread: S.thread, pace: S.pace, ...request }, mine.abort.signal);
    if (!response.ok) {
      const { error } = await response.json();
      throw new Error(error);
    }
    S.thread = response.headers.get("X-Thread");
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const lines = (rest + value).split("\n");
      rest = lines.pop();
      for (const line of lines) {
        const event = JSON.parse(line);
        entry.events.push(event);
        learn(event);
      }
      later();
    }
    entry.status = entry.events.at(-1)?.status ?? "stopped";
  } catch (error) {
    if (error.name === "AbortError") entry.status = "stopped";
    else {
      S.failure = error instanceof TypeError ? "The server does not answer. Is it still running?" : error.message;
      if (!entry.events.length) S.runs = S.runs.filter((r) => r !== entry);
    }
  }
  if (S.live !== mine) return; // The person moved on to another lab or thread.
  S.live = null;
  await refresh(entry.status === "stopped" ? S.runs.length : 0);
}

/** Reads the thread again. The server has added checkpoints, and an end event if it was stopped. */
async function refresh(expected = 0) {
  const [lab, thread] = [S.lab, S.thread];
  for (let i = 0; thread && expected && i < 20; i++) { // A stopped run is saved a moment after the page left.
    await new Promise((done) => setTimeout(done, 150));
    const saved = await api(`/api/threads/${thread}?runs=1`).catch(() => null);
    if (saved?.runs.length >= expected) break;
  }
  try {
    const [snapshot, threads, memories] = await Promise.all([
      thread ? api(`/api/threads/${thread}?runs=1`) : null, api(`/api/labs/${lab.id}/threads`), api("/api/memories")]);
    if (S.lab !== lab || S.thread !== thread || S.live) return;
    Object.assign(S, { snapshot, threads, memories });
    if (snapshot) S.runs = snapshot.runs;
  } catch (error) {
    // A run that was stopped before its first event leaves no thread behind.
    if (thread && S.runs.every((r) => !r.events.length)) Object.assign(S, { thread: null, runs: [], snapshot: null });
    else S.failure ||= error.message;
  }
  draw();
}

function newThread() {
  S.live?.abort.abort();
  Object.assign(S, { thread: null, runs: [], snapshot: null, live: null, group: null, cut: null, fork: null, failure: "", lastTry: -1 });
  S.open.clear();
}

async function openThread(id) {
  newThread();
  S.thread = id;
  await refresh();
  const options = S.runs.at(-1)?.request.options;
  if (options) await setOptions({ ...options });
}

async function setOptions(options) {
  S.options = options;
  const lab = S.lab;
  const graph = await api(`/api/labs/${lab.id}/graph?${new URLSearchParams(options)}`);
  if (S.lab === lab) S.graph = graph;
  drawTop();
  draw();
}

const defaults = (lab) => Object.fromEntries(lab.options.map((o) => [o.id, o.choices[0][0]]));

async function startTry(index) {
  const t = S.lab.tries[index];
  if (!t.same_thread) newThread();
  S.lastTry = index;
  await setOptions({ ...defaults(S.lab), ...t.options });
  run("input", { text: t.text });
}

function learn(event) {
  const before = S.seen.size;
  for (const n of event.notes ?? []) if (n.concept) S.seen.add(n.concept);
  if (S.seen.size !== before) { store("seen", [...S.seen]); drawSide(); }
}

// ---------------------------------------------------------------- Left side
const guides = () => Object.keys(S.notes).filter((id) => !S.labs.some((l) => l.id === id));
const titleOf = (note) => note.match(/^# (.+)/m)?.[1] ?? "Guide";
const questions = () => Object.entries(S.notes).flatMap(([id, text]) => panel.splitNote(text).questions.map((q) => ({ ...q, from: id })));

function drawSide() {
  const here = location.hash.slice(1) || `lab/${S.labs[0].id}`;
  const link = (to, name, extra) => h("a", { href: `#${to}`, "aria-current": here === to ? "page" : null }, h("span", {}, name), extra ? h("span", {}, extra) : "");
  const all = questions();
  const top = $("side").scrollTop;
  $("side").replaceChildren(
    h("div", { class: "brand" }, "LangGraph Lab"),
    link("concepts", "Concepts", `${[...S.seen].filter((c) => S.concepts[c]).length}/${Object.keys(S.concepts).length}`),
    link("questions", "Interview questions", `${all.filter((q) => S.known.has(q.question)).length}/${all.length}`),
    ...[...new Set(S.labs.map((l) => l.group))].flatMap((group) => [h("h2", {}, group), ...S.labs.filter((l) => l.group === group).map((l) => link(`lab/${l.id}`, l.title))]),
    h("h2", {}, "Guides"), ...guides().map((id) => link(`guide/${id}`, titleOf(S.notes[id]))),
    h("h2", {}, "Settings"),
    h("div", { class: "settings" },
      pick("Model", S.provider, S.providers.map((p) => [p.id, `${p.label} (${p.detail})`]), (v) => { S.provider = v; store("provider", v); drawSide(); }),
      h("p", { class: "small quiet" }, S.provider === "simulated"
        ? "Follows simple rules, so runs are free and repeatable. The graph, memory and checkpoints around it are real LangGraph."
        : "A real model. Runs take longer, cost usage, and answer differently each time."),
      pick("Speed", S.pace, [[2, "slow"], [1, "normal"], [0, "instant"]], (v) => { S.pace = Number(v); store("pace", S.pace); }),
      h("button", { class: "button small", onclick: switchTheme }, "Light or dark")));
  $("side").scrollTop = top;
}

function switchTheme() {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  localStorage.setItem("theme", root.dataset.theme);
}

// ---------------------------------------------------------------- Middle
function drawLab() {
  $("main").replaceChildren(h("div", { class: "top" }), h("div", { class: "talk" }), h("div", { class: "composer" }));
  drawTop();
  const input = h("input", { "aria-label": "Your message", placeholder: S.lab.placeholder, maxlength: 4000, autocomplete: "off" });
  $("main").lastChild.append(h("form", { onsubmit: (e) => {
    e.preventDefault();
    if (S.live) { S.live.abort.abort(); return; }
    if (!input.value.trim()) return;
    run("input", { text: input.value });
    input.value = "";
  } }, input, h("button", { class: "button main", id: "send" }, "Send")));
}

const pick = (name, value, choices, change) => h("label", {}, name, h("select", { onchange: (e) => change(e.target.value) },
  choices.map(([id, text]) => h("option", { value: id, selected: String(id) === String(value) }, text))));

function drawTop() {
  const top = document.querySelector(".top");
  if (!top) return;
  top.replaceChildren(
    h("h1", {}, S.lab.title), h("p", {}, S.lab.summary),
    h("div", { class: "settings" },
      S.lab.options.map((o) => pick(o.label, S.options[o.id], o.choices, (v) => setOptions({ ...S.options, [o.id]: v }))),
      S.lab.usesUser ? pick("User", S.user, S.users.map((u) => [u, u]), (v) => (S.user = v)) : "",
      h("label", {}, "Thread", h("select", { id: "threads", onchange: (e) => (e.target.value ? openThread(e.target.value) : (newThread(), refresh())) }))));
  drawThreads();
}

function drawThreads() {
  const known = S.threads.some((t) => t.id === S.thread);
  $("threads")?.replaceChildren(
    h("option", { value: "", selected: !S.thread }, "new thread"),
    S.thread && !known ? h("option", { value: S.thread, selected: true }, S.thread.slice(0, 6)) : "",
    ...S.threads.map((t) => h("option", { value: t.id, selected: t.id === S.thread }, `${t.id.slice(0, 6)}: ${t.text.slice(0, 34)}`)));
}

function drawTalk() {
  const talk = document.querySelector(".talk");
  if (!talk) return;
  const atEnd = talk.scrollHeight - talk.scrollTop - talk.clientHeight < 80;
  const tries = h("div", { class: "tries" }, h("h2", {}, "Experiments"), S.lab.tries.map((t, i) => t.text
    ? h("button", { class: `try${S.lastTry === i ? " last" : ""}`, disabled: Boolean(S.live), onclick: () => startTry(i) }, h("b", {}, t.label), h("em", {}, `“${t.text}”`), h("span", { html: inline(t.watch) }))
    : h("div", { class: "try" }, h("b", {}, t.label), h("span", { html: inline(t.watch) }))));
  const said = S.runs.flatMap((r, i) => {
    const { kind, text, answers } = r.request, last = i === S.runs.length - 1;
    const out = [];
    if (kind === "input") out.push(h("div", { class: "turn" }, h("div", { class: "you" }, text)));
    else if (kind === "resume") out.push(h("p", { class: "event" }, `You answered: ${Object.values(answers).map((a) => a.action).join(", ")}`));
    else out.push(h("p", { class: "event" }, { continue: "Continued from the last checkpoint", replay: "Replay from an older checkpoint", fork: "Fork: changed values, then went on" }[kind]));
    const end = r.events.findLast((e) => e.type === "end");
    if (end?.answer) out.push(h("div", { class: "turn" }, h("div", { class: "reply prose", html: markdown(end.answer) })));
    if (end?.status === "error") out.push(problem(end, last));
    if (end?.status === "stopped") out.push(h("p", { class: "event" }, "Stopped. ", last ? continueButton() : ""));
    if (end?.status === "waiting" && last) out.push(...(S.snapshot?.interrupts ?? end.interrupts).map(approval));
    if (S.live && last) {
      const view = derive(r.events), busy = [...new Set(view.spans.filter((s) => s.kind === "step" && s.to === undefined).map((s) => s.name))];
      const writers = [...view.writing.values()];
      if (writers.length === 1) out.push(h("div", { class: "turn" }, h("div", { class: "reply" }, h("div", { class: "small quiet", html: inline(`\`${writers[0].node}\` writes`) }), writers[0].text)));
      out.push(h("p", { class: "event", html: inline(busy.length ? `Running ${busy.map((b) => `\`${b}\``).join(", ")}` : "Running") }));
    }
    return out;
  });
  talk.replaceChildren(tries, ...said, S.failure ? h("div", { class: "box bad", role: "alert" }, S.failure) : "");
  if (S.runs.length && (atEnd || S.live)) talk.scrollTop = talk.scrollHeight;
  const send = $("send");
  send.textContent = S.live ? "Stop" : "Send";
  send.classList.toggle("main", !S.live);
}

const continueButton = () => h("button", { class: "button", onclick: () => run("continue") }, "Continue");

function problem(end, last) {
  return h("div", { class: "turn box bad" }, h("div", {}, h("b", {}, end.error.type), h("div", {}, end.error.text)),
    last && end.can_continue ? h("div", { class: "row" }, continueButton(), h("span", { class: "small" }, "Goes on from the last checkpoint. Finished steps do not run again.")) : "");
}

function approval(waiting) {
  const fields = {};
  const answer = (action) => run("resume", { answers: { [waiting.id]: { action, ...(action === "edit" ? Object.fromEntries(Object.entries(fields).map(([k, f]) => [k, typeof waiting.editable[k] === "string" ? f.value : parse(f.value)])) : {}) } } });
  const name = { approve: "Approve", edit: waiting.actions.includes("approve") ? "Send with my changes" : "Send my answer", reject: "Reject" };
  return h("div", { class: "turn box wait" }, h("b", {}, waiting.question),
    Object.entries(waiting.details ?? {}).map(([k, v]) => h("div", { class: "small" }, `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`)),
    Object.entries(waiting.editable ?? {}).map(([k, v]) => {
      const text = typeof v === "string" ? v : JSON.stringify(v, null, 1);
      fields[k] = text.length > 60 || text.includes("\n") ? h("textarea", { rows: Math.min(text.split("\n").length + 1, 9), value: text }) : h("input", { value: text });
      return h("label", {}, k, fields[k]);
    }),
    h("div", { class: "row" }, waiting.actions.map((a) => h("button", { class: `button${a === "approve" ? " main" : ""}`, onclick: () => answer(a) }, name[a]))));
}
const parse = (text) => { try { return JSON.parse(text); } catch { return text; } };

// ---------------------------------------------------------------- Right side
function drawPanel() {
  const all = groups(S.runs);
  const shown = Math.min(S.group ?? all.length - 1, all.length - 1);
  const joined = join(all[shown]);
  const events = S.cut === null ? joined : joined.slice(0, S.cut);
  const view = derive(events);
  drawMap(view);
  drawScrub(all, shown, joined, events.length);
  drawTabs();
  const ctx = {
    lab: S.lab, graph: S.graph, view, events, concepts: S.concepts, notes: S.notes, snapshot: S.snapshot, memories: S.memories, thread: S.thread,
    live: Boolean(S.live), open: S.open, node: S.node, mode: S.mode, fork: S.fork, redraw: draw, showConcept,
    setMode: (m) => { S.mode = m; draw(); },
    replay: (p) => run("replay", { checkpoint: p.id }),
    editFork: (f) => { S.fork = f; draw(); },
    runFork(p, before) {
      let values;
      try { values = JSON.parse(S.fork.text); } catch { S.fork.error = "This is not valid JSON."; draw(); return; }
      const changed = Object.fromEntries(Object.entries(values).filter(([k, v]) => k in before && JSON.stringify(v) !== JSON.stringify(before[k])));
      if (!Object.keys(changed).length) { S.fork.error = "Change a value first, or use Replay."; draw(); return; }
      run("fork", { checkpoint: p.id, values: changed });
    },
    async forget(m) {
      const response = await post("/api/memories/delete", { namespace: m.namespace, key: m.key });
      if (response.ok) S.memories = S.memories.filter((x) => x !== m);
      draw();
    },
  };
  const box = $("tab"), top = box.scrollTop, left = box.scrollLeft;
  const atEnd = box.scrollHeight - top - box.clientHeight < 60;
  box.replaceChildren(...panel[S.tab](ctx).flat());
  box.scrollTop = S.live && atEnd && ["steps", "trace", "stream"].includes(S.tab) ? box.scrollHeight : top;
  box.scrollLeft = left;
}

function drawMap(view) {
  if (!S.graph) return;
  const chosen = (key) => (S.node?.graph === key ? S.node.name : "");
  const top = $("map").scrollTop, left = $("map").scrollLeft;
  const frames = Object.entries(S.graph.subgraphs).map(([name, graph]) => {
    const status = view.nodes[name] ?? {};
    const ran = view.nodes[""]?.[name]?.ids.size ?? 0;
    return h("div", { class: "frame" }, h("h3", { html: inline(`inside \`${name}\`${ran > 1 ? `, all ${ran} runs added up` : ""}`) }), h("div", { html: drawGraph(graph, status, view.used[name], name, chosen(name)) }));
  });
  $("map").replaceChildren(h("div", { html: drawGraph(S.graph.root, view.nodes[""], view.used[""], "", chosen("")) }), frames.length ? h("div", { class: "frames" }, frames) : "");
  Object.assign($("map"), { scrollTop: top, scrollLeft: left });
}

function drawScrub(all, shown, joined, count) {
  if (!joined.length) { $("scrub").replaceChildren(h("span", {}, "Dashed lines are choices made at run time. Click a node to see its code.")); return; }
  // One stop per explained event, so that each press shows something new.
  const stops = joined.flatMap((e, i) => (e.notes?.length ? [i + 1] : []));
  if (stops.at(-1) !== joined.length) stops.push(joined.length);
  const at = S.cut === null ? stops.length - 1 : Math.max(stops.findIndex((s) => s >= count), 0);
  const go = (i) => { S.cut = i >= stops.length - 1 ? null : stops[Math.max(i, 0)]; draw(); };
  const focus = document.activeElement?.dataset?.scrub;
  $("scrub").replaceChildren(
    all.length > 1 ? h("select", { "aria-label": "Which run", onchange: (e) => { S.group = Number(e.target.value); S.cut = null; draw(); } },
      all.map((g, i) => h("option", { value: i, selected: i === shown }, `Run ${i + 1}: ${g[0].request.kind === "input" ? g[0].request.text.slice(0, 22) : g[0].request.kind}`))) : "",
    h("button", { "data-scrub": "back", "aria-label": "One step back", disabled: at === 0, onclick: () => go(at - 1) }, "◀"),
    h("input", { "data-scrub": "slide", type: "range", min: 0, max: stops.length - 1, value: at, "aria-label": "Moment of the run", oninput: (e) => go(Number(e.target.value)) }),
    h("button", { "data-scrub": "next", "aria-label": "One step forward", disabled: at === stops.length - 1, onclick: () => go(at + 1) }, "▶"),
    h("span", {}, `${at + 1} of ${stops.length}`));
  if (focus) document.querySelector(`[data-scrub="${focus}"]`)?.focus();
}

function drawTabs() {
  if ($("tabs").children.length) {
    for (const b of $("tabs").children) { b.setAttribute("aria-selected", String(b.id === `tab-${S.tab}`)); b.tabIndex = b.id === `tab-${S.tab}` ? 0 : -1; }
    return;
  }
  const ids = Object.keys(panel.TABS);
  $("tabs").append(...ids.map((id, i) => h("button", { role: "tab", id: `tab-${id}`, "aria-controls": "tab", onclick: () => showTab(id), onkeydown: (e) => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (move) { const to = ids[(i + move + ids.length) % ids.length]; showTab(to); $(`tab-${to}`).focus(); }
  } }, panel.TABS[id])));
  drawTabs();
}

function showTab(id) {
  S.tab = id;
  store("tab", id);
  $("tab").scrollTop = 0;
  draw();
}

function chooseNode(target) {
  const el = target.closest?.("[data-node]");
  if (!el) return;
  S.node = { graph: el.dataset.graph, name: el.dataset.node };
  if (S.tab !== "code") showTab("code"); else draw();
  document.querySelector("#tab .hit")?.scrollIntoView({ block: "center" });
}

function showConcept(id) {
  const c = S.concepts[id], lab = S.labs.find((l) => l.id === c.lab), card = $("card");
  card.replaceChildren(
    h("h2", {}, c.name), h("p", { html: inline(c.short) }),
    h("h3", {}, "How it works"), h("p", { html: inline(c.how) }),
    h("h3", {}, "Common mistake"), h("p", { html: inline(c.trap) }),
    h("div", { class: "row" },
      h("a", { href: c.url, target: "_blank", rel: "noopener noreferrer" }, "LangGraph docs"),
      lab && lab !== S.lab ? h("a", { href: `#lab/${lab.id}`, onclick: () => card.close() }, `Try it: ${lab.title}`) : "",
      h("button", { class: "button", onclick: () => card.close() }, "Close")));
  card.showModal();
}

// ---------------------------------------------------------------- Text pages
function page(...children) {
  $("main").replaceChildren(h("div", { class: "page" }, children));
}

function conceptsPage() {
  const all = Object.values(S.concepts), seen = all.filter((c) => S.seen.has(c.id)).length;
  page(h("h1", {}, "Concepts"), h("p", { class: "quiet" }, `You have seen ${seen} of ${all.length} in a run. A concept counts as seen when it appears in the Steps tab.`),
    h("div", { class: "progress" }, h("div", { style: `width:${(seen / all.length) * 100}%` })),
    [...new Set(all.map((c) => c.group))].flatMap((group) => [h("h2", {}, group), h("div", { class: "concepts" }, all.filter((c) => c.group === group).map((c) =>
      h("button", { class: `concept${S.seen.has(c.id) ? " seen" : ""}`, onclick: () => showConcept(c.id) }, h("b", {}, c.name), h("span", { html: inline(c.short) }))))]));
}

let card = null; // The question on the practice card.
function questionsPage() {
  const all = questions(), open = all.filter((q) => !S.known.has(q.question));
  if (!open.includes(card)) card = open.find((q) => q.question === card?.question) ?? open[Math.floor(Math.random() * open.length)];
  const mark = (q, known) => { S.known[known ? "add" : "delete"](q.question); store("known", [...S.known]); if (known) card = null; drawSide(); questionsPage(); };
  const answer = h("div", { hidden: true });
  const practice = card ? h("div", { class: "memory", style: "margin:14px auto 26px;background:var(--surface)" },
    h("p", {}, "Say your answer aloud, then compare."),
    h("h2", { style: "font-size:18px;margin-bottom:12px", html: inline(card.question) }), answer,
    h("div", { class: "box", style: "border:0;padding:0" }, h("div", { class: "row" },
      h("button", { class: "button main", onclick: (e) => { answer.hidden = false; e.target.remove(); } }, "Show the answer"),
      h("button", { class: "button", onclick: () => mark(card, true) }, "I know this"),
      h("button", { class: "button", onclick: () => { const others = open.filter((q) => q !== card); card = others[Math.floor(Math.random() * others.length)] ?? card; questionsPage(); } }, "Another one")))) : h("p", { style: "margin:14px auto 26px" }, "You marked all questions as known.");
  if (card) answer.append(h("div", { class: "prose", style: "margin-bottom:14px", html: markdown(card.answer) }));
  const name = (id) => S.labs.find((l) => l.id === id)?.title ?? titleOf(S.notes[id]);
  page(h("h1", {}, "Interview questions"), h("p", { class: "quiet" }, `${all.length - open.length} of ${all.length} marked as known.`), practice,
    [...new Set(all.map((q) => q.from))].flatMap((from) => [h("h2", { style: "font-size:16px;margin:18px auto 7px" }, name(from)), ...all.filter((q) => q.from === from).map((q) => {
      const box = panel.question(q);
      box.append(h("button", { class: "link", style: "margin-top:9px", onclick: () => mark(q, !S.known.has(q.question)) }, S.known.has(q.question) ? "Known. Ask me again" : "Mark as known"));
      return box;
    })]));
}

function guidePage(id) {
  const { text, questions: asked } = panel.splitNote(S.notes[id]);
  page(h("div", { class: "prose", html: markdown(text) }), asked.length ? h("h2", { style: "margin:26px auto 10px" }, "Interview questions") : "", asked.map(panel.question));
}

// ---------------------------------------------------------------- Drawing and routing
function draw() {
  if (!S.lab) return;
  drawThreads();
  drawTalk();
  drawPanel();
}
let planned = false;
function later() { // At most one drawing per frame, however many events arrive.
  if (planned) return;
  planned = true;
  requestAnimationFrame(() => { planned = false; draw(); });
}

async function route() {
  const [kind, id] = (location.hash.slice(1) || `lab/${S.labs[0].id}`).split("/");
  const lab = kind === "lab" ? (S.labs.find((l) => l.id === id) ?? S.labs[0]) : null;
  document.body.classList.toggle("reading", !lab);
  drawSide();
  if (lab) {
    if (lab !== S.lab || !document.querySelector(".talk")) {
      newThread();
      Object.assign(S, { lab, node: null, mode: "", options: defaults(lab), graph: null });
      drawLab();
      await setOptions(S.options);
      await refresh();
    }
  } else {
    newThread();
    S.lab = null;
    if (kind === "concepts") conceptsPage();
    else if (kind === "guide" && S.notes[id]) guidePage(id);
    else questionsPage();
  }
}

function setUpGrip() {
  const set = (width) => {
    const w = Math.round(Math.min(Math.max(width, 380), innerWidth - 560));
    document.documentElement.style.setProperty("--panel", `${w}px`);
    store("panel", w);
  };
  if (stored("panel", 0)) set(stored("panel", 0));
  const grip = $("grip");
  grip.addEventListener("pointerdown", (e) => { grip.setPointerCapture(e.pointerId); e.preventDefault(); });
  grip.addEventListener("pointermove", (e) => { if (grip.hasPointerCapture(e.pointerId)) set(innerWidth - e.clientX); });
  grip.addEventListener("keydown", (e) => { const d = { ArrowLeft: 30, ArrowRight: -30 }[e.key]; if (d) set($("panel").offsetWidth + d); });
}

async function begin() {
  const content = await api("/api/content");
  Object.assign(S, { labs: content.labs, notes: content.notes, providers: content.providers, users: content.users, concepts: Object.fromEntries(content.concepts.map((c) => [c.id, c])) });
  if (!S.providers.some((p) => p.id === S.provider)) S.provider = "simulated";
  if (!panel.TABS[S.tab]) S.tab = "steps";
  setUpGrip();
  $("map").addEventListener("click", (e) => chooseNode(e.target));
  $("map").addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); chooseNode(e.target); } });
  addEventListener("hashchange", route);
  await route();
}

begin().catch((error) => $("main").replaceChildren(h("div", { class: "page" }, h("div", { class: "box bad", role: "alert" }, `The page could not start: ${error.message}`))));
