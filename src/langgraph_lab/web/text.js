// Small helpers: build elements, render Markdown, colour Python.

/** h("p", {class: "x", onclick: fn}, "text", child). Text is never read as HTML. */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "html") el.innerHTML = value; // Only for output of the functions below.
    else if (key === "value" || key === "checked") el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  el.append(...children.flat(9).filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

export const escape = (text) =>
  String(text).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

/** `code` and **bold** in one line of plain text. */
export function inline(text) {
  const codes = [];
  return escape(text)
    .replace(/`([^`]+)`/g, (_, code) => `\u0000${codes.push(code) - 1}\u0000`)
    .replace(/\[([^\]]+)\]\((https?:[^\s)]+|#[^\s)]*)\)/g, (_, label, url) =>
      url.startsWith("#") ? `<a href="${url}">${label}</a>` : `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}

/** The part of Markdown that the notes and the models use. Everything is escaped first. */
export function markdown(source) {
  const out = [];
  const lines = source.split("\n");
  const special = /^(#{1,4} |```|\s*[-*] |\s*\d+\. |\|)/;
  for (let i = 0; i < lines.length; ) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if (line.startsWith("```")) {
      const code = [];
      for (i++; i < lines.length && !lines[i].startsWith("```"); i++) code.push(lines[i]);
      i++;
      const text = code.join("\n");
      out.push(`<pre>${line.includes("python") ? python(text) : escape(text)}</pre>`);
      continue;
    }
    const heading = line.match(/^(#{1,4}) (.+)/);
    if (heading) { const n = heading[1].length; out.push(`<h${n}>${inline(heading[2])}</h${n}>`); i++; continue; }
    if (line.startsWith("|")) {
      const rows = [];
      for (; i < lines.length && lines[i].startsWith("|"); i++) rows.push(lines[i].slice(1, lines[i].lastIndexOf("|")).split("|").map((c) => inline(c.trim())));
      const [head, , ...body] = rows;
      out.push(`<div class="wide"><table><tr>${head.map((c) => `<th>${c}</th>`).join("")}</tr>${body.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</table></div>`);
      continue;
    }
    const list = line.match(/^\s*([-*]|\d+\.) /);
    if (list) {
      const items = [];
      for (; i < lines.length && lines[i].trim(); i++) {
        const item = lines[i].match(/^\s*(?:[-*]|\d+\.) (.*)/);
        if (item) items.push(item[1]); else items[items.length - 1] += " " + lines[i].trim();
      }
      const tag = /\d/.test(list[1]) ? "ol" : "ul";
      out.push(`<${tag}>${items.map((t) => `<li>${inline(t)}</li>`).join("")}</${tag}>`);
      continue;
    }
    const text = [line];
    for (i++; i < lines.length && lines[i].trim() && !special.test(lines[i]); i++) text.push(lines[i]);
    out.push(`<p>${inline(text.join(" "))}</p>`);
  }
  return out.join("\n");
}

const TOKENS = /("""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|(#[^\n]*)|(^[ \t]*@[\w.]+)|\b(def|async|await|return|if|elif|else|for|in|while|class|import|from|with|as|try|except|finally|raise|not|and|or|is|None|True|False|lambda|yield|match|case)\b/gm;

export function python(source) {
  let html = "", last = 0;
  for (const m of source.matchAll(TOKENS)) {
    const kind = m[1] ? "str" : m[2] ? "com" : m[3] ? "dec" : "key";
    html += escape(source.slice(last, m.index));
    // A token over several lines is closed and opened on each line, because lines are elements.
    html += m[0].split("\n").map((part) => `<span class="c-${kind}">${escape(part)}</span>`).join("\n");
    last = m.index + m[0].length;
  }
  return html + escape(source.slice(last));
}

export function json(value) {
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

export const seconds = (ms) => (ms < 995 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);
