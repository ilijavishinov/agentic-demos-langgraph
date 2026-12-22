// Draws a graph from left to right and colours it with what happened in the run.
import { escape } from "./text.js";

const HEIGHT = 30, ROW = 46, GAP = 30;
const FIXED = { __start__: "start", __end__: "end" };

/** Long generated names, in at most two short lines. */
function label(name) {
  if (FIXED[name]) return [FIXED[name]];
  if (name.startsWith("__error_handler__")) return ["error handler"];
  const [first, hook] = name.split(".");
  if (hook) return [first.replace("Middleware", "").replace("[email]", " email").replace("HumanInTheLoop", "Human check").replace("ModelCallLimit", "Call limit").replace("_messages", ""), hook.replace("_model", " model")];
  return [name];
}

/** Layers by the longest path, with helper points where an edge passes a layer. */
export function layout(graph) {
  const names = ["__start__", ...graph.nodes.filter((n) => !FIXED[n]), "__end__"].filter((n) => graph.nodes.includes(n));
  const next = Object.fromEntries(names.map((n) => [n, []]));
  for (const e of graph.edges) next[e.from]?.push(e.to);

  // An edge to a node that is still open in a depth-first walk goes back.
  const state = {}, back = new Set(), order = [];
  const visit = (n) => {
    state[n] = "open";
    for (const to of next[n]) {
      if (state[to] === "open") back.add(`${n}>${to}`);
      else if (!state[to]) visit(to);
    }
    state[n] = "closed";
    order.unshift(n);
  };
  names.forEach((n) => state[n] || visit(n));

  const layer = Object.fromEntries(names.map((n) => [n, 0]));
  const forward = graph.edges.filter((e) => !back.has(`${e.from}>${e.to}`));
  for (const n of order) for (const e of forward) if (e.from === n) layer[e.to] = Math.max(layer[e.to], layer[n] + 1);
  if (layer.__end__ !== undefined) layer.__end__ = Math.max(...Object.values(layer), 1);

  const layers = Array.from({ length: Math.max(...Object.values(layer)) + 1 }, () => []);
  for (const n of order) layers[layer[n]].push(n);
  const links = [];
  const paths = forward.map((e) => {
    const path = [e.from];
    for (let l = layer[e.from] + 1; l < layer[e.to]; l++) {
      const point = `·${e.from}>${e.to}·${l}`;
      layers[l].push(point);
      path.push(point);
    }
    path.push(e.to);
    for (let i = 1; i < path.length; i++) links.push([path[i - 1], path[i]]);
    return { ...e, path };
  });

  // Put each node near the middle of its neighbours. A few sweeps are enough for small graphs.
  const place = {};
  const number = () => layers.forEach((l) => l.forEach((n, i) => (place[n] = i - (l.length - 1) / 2)));
  number();
  for (let sweep = 0; sweep < 8; sweep++) {
    const down = sweep % 2 === 0;
    for (const l of down ? layers : [...layers].reverse()) {
      const middle = (n) => {
        const near = links.filter((k) => k[down ? 1 : 0] === n).map((k) => place[k[down ? 0 : 1]]);
        return near.length ? near.reduce((a, b) => a + b, 0) / near.length : place[n];
      };
      const wanted = new Map(l.map((n) => [n, middle(n)]));
      l.sort((a, b) => wanted.get(a) - wanted.get(b));
      l.forEach((n, i) => (place[n] = i - (l.length - 1) / 2));
    }
  }

  const boxes = {};
  const tallest = Math.max(...layers.map((l) => l.length));
  let x = 6;
  for (const l of layers) {
    const widths = l.map((n) => (n.startsWith("·") ? 0 : Math.max(...label(n).map((t) => t.length)) * 7 + 18));
    const wide = Math.max(...widths);
    l.forEach((n, i) => {
      const h = n.startsWith("·") ? 0 : label(n).length > 1 ? HEIGHT + 8 : HEIGHT;
      boxes[n] = { x: x + wide / 2, y: 8 + (tallest / 2 + place[n]) * ROW, w: widths[i], h };
    });
    x += wide + GAP;
  }
  const backs = graph.edges.filter((e) => back.has(`${e.from}>${e.to}`) && e.from !== e.to);
  return { names, boxes, paths, backs, width: x - GAP + 6, rows: 8 + tallest * ROW };
}

/** `status` maps node names to {ids, state, last}. `used` holds "from>to" of edges that were taken. */
export function drawGraph(graph, status = {}, used = new Set(), key = "", selected = "") {
  const { names, boxes, paths, backs, width, rows } = layout(graph);
  const out = [];
  const edge = (d, e, tip) => {
    const on = used.has(`${e.from}>${e.to}`) ? " used" : "";
    out.push(`<path class="edge${e.conditional ? " maybe" : ""}${on}" d="${d}"><title>${escape(`${e.from} → ${e.to}${e.conditional ? " (chosen at run time)" : ""}`)}</title></path>`);
    const [x, y, dx, dy] = tip;
    out.push(`<path class="arrow${on}" d="M${x} ${y} l${-7 * dx - 4 * dy} ${-7 * dy - 4 * dx} l${8 * Math.abs(dy) * Math.sign(dy || 1)} ${8 * dx} z"/>`);
  };
  for (const e of paths) {
    const points = e.path.map((n) => boxes[n]);
    let from = { x: points[0].x + points[0].w / 2, y: points[0].y };
    let d = `M${from.x} ${from.y}`;
    points.slice(1).forEach((p, i) => {
      const last = i === points.length - 2;
      const to = { x: p.x - p.w / 2 - (last ? 5 : 0), y: p.y };
      const bend = Math.min((to.x - from.x) / 2, 40);
      d += ` C${from.x + bend} ${from.y} ${to.x - bend} ${to.y} ${to.x} ${to.y}`;
      from = { x: p.x + p.w / 2, y: p.y };
    });
    const end = points.at(-1);
    edge(d, e, [end.x - end.w / 2, end.y, 1, 0]);
  }
  // Edges that go back run below everything, each on its own level.
  let deepest = rows + (names.some((n) => ["waiting", "failed"].includes(status[n]?.state)) ? 8 : 0), widest = width;
  [...backs].sort((a, b) => Math.abs(boxes[a.from].x - boxes[a.to].x) - Math.abs(boxes[b.from].x - boxes[b.to].x)).forEach((e, i) => {
    const a = boxes[e.from], b = boxes[e.to];
    const level = rows + 4 + i * 11;
    deepest = Math.max(deepest, level + 6);
    const covered = (n) => names.some((o) => boxes[o].y > boxes[n].y && Math.abs(boxes[o].x - boxes[n].x) < (boxes[o].w + boxes[n].w) / 2);
    // With a node below it, the line leaves on the right side and arrives on the left side.
    const [aside, bside] = [covered(e.from), covered(e.to)];
    const columnEnd = Math.max(...names.filter((o) => Math.abs(boxes[o].x - a.x) < 1).map((o) => boxes[o].x + boxes[o].w / 2));
    const columnStart = Math.min(...names.filter((o) => Math.abs(boxes[o].x - b.x) < 1).map((o) => boxes[o].x - boxes[o].w / 2));
    const ax = aside ? columnEnd + 9 : a.x - 8 + (i % 3) * 5;
    widest = Math.max(widest, ax + 6);
    const bx = bside ? columnStart - 13 : b.x + 8 - (i % 3) * 5;
    const turn = Math.sign(bx - ax) * 8 || 0;
    const start = aside ? `M${a.x + a.w / 2} ${a.y} H${ax}` : `M${ax} ${a.y + a.h / 2}`;
    const stop = bside ? `V${b.y} H${b.x - b.w / 2 - 5}` : `V${b.y + b.h / 2 + 5}`;
    edge(`${start} V${level - 8} Q${ax} ${level} ${ax + turn} ${level} H${bx - turn} Q${bx} ${level} ${bx} ${level - 8} ${stop}`, e, bside ? [b.x - b.w / 2, b.y, 1, 0] : [bx, b.y + b.h / 2, 0, -1]);
  });
  for (const name of names) {
    const b = boxes[name], s = status[name];
    const lines = label(name);
    const count = FIXED[name] ? 0 : (s?.ids.size ?? 0);
    const word = { waiting: "waits for you", failed: "failed", running: "running", done: "done" }[s?.state] ?? "did not run";
    const text = lines.map((t, i) => `<text x="${b.x}" y="${b.y + (i - (lines.length - 1) / 2) * 13}">${escape(t)}</text>`).join("");
    const badge = count > 1 ? `<text class="badge" x="${b.x + b.w / 2}" y="${b.y - b.h / 2 - 7}">×${count}</text>` : "";
    const sign = s?.state === "failed" ? "✕ failed" : s?.state === "waiting" ? "waits" : "";
    const mark = sign ? `<text class="badge" x="${b.x + b.w / 2}" y="${b.y + b.h / 2 + 8}">${sign}</text>` : "";
    out.push(`<g class="node ${FIXED[name] ? "end " : ""}${s?.state ?? ""}${selected === name ? " selected" : ""}" ${FIXED[name] ? "" : `tabindex="0" role="button" data-graph="${escape(key)}" data-node="${escape(name)}" aria-label="${escape(name)}, ${word}${count > 1 ? `, ${count} times` : ""}"`}>
      <title>${escape(name)}: ${word}${count > 1 ? `, ${count} times` : ""}</title>
      <rect x="${b.x - b.w / 2}" y="${b.y - b.h / 2}" width="${b.w}" height="${b.h}" rx="${FIXED[name] ? 15 : 7}"/>${text}${badge}${mark}</g>`);
  }
  return `<svg class="graph" viewBox="0 0 ${widest} ${deepest + 4}" width="${widest}" style="max-width:100%;min-width:${Math.round(widest * 0.62)}px" role="group" aria-label="Graph">${out.join("")}</svg>`;
}
