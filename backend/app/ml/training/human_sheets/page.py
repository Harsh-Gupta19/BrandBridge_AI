"""The self-contained HTML page of a sheet (Rule H). No server, no internet, no external library: CSS and script are
inline, the sheet is embedded as JSON, every text from the data is set with textContent (never as HTML)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

PAGE_VERSION = "rule-h-4"  # rule-h-4: blocks revealed after a field is marked ("after"); any key scale

TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { --ink: #1d1d1f; --muted: #5f6368; --line: #d7d9dd; --accent: #1a5fb4; --ok: #1e7b34; --warn: #a15c00; --bg: #fafafa; }
  * { box-sizing: border-box; }
  body { margin: 0; font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; color: var(--ink); background: var(--bg); }
  header { position: sticky; top: 0; z-index: 2; background: #fff; border-bottom: 1px solid var(--line); padding: 10px 20px; }
  .bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .title { font-weight: 600; margin-right: auto; }
  .progress { flex: 1 1 220px; height: 10px; background: #eceef1; border-radius: 5px; overflow: hidden; min-width: 160px; }
  .progress > div { height: 100%; background: var(--ok); width: 0; }
  .count, .saved { color: var(--muted); font-size: 13px; white-space: nowrap; }
  .saved.bad { color: var(--warn); font-weight: 600; }
  button { font: inherit; padding: 5px 12px; border: 1px solid var(--line); border-radius: 6px; background: #fff; cursor: pointer; }
  button:hover { border-color: var(--accent); }
  input[type=text], input[type=search], textarea { font: inherit; padding: 5px 8px; border: 1px solid var(--line); border-radius: 6px; }
  main { max-width: 1100px; margin: 0 auto; padding: 16px 20px 60px; }
  details.howto { background: #fff; border: 1px solid var(--line); border-radius: 8px; padding: 10px 14px; margin-bottom: 14px; }
  details.howto summary, details.panel summary { cursor: pointer; font-weight: 600; }
  details.panel { background: #fff; border: 1px solid var(--line); border-radius: 8px; padding: 8px 14px; margin-bottom: 14px; }
  details.panel li { margin-bottom: 3px; }
  .limit { color: var(--muted); font-size: 12px; font-weight: 400; }
  .layout { display: grid; grid-template-columns: minmax(0, 3fr) minmax(280px, 2fr); gap: 16px; }
  @media (max-width: 900px) { .layout { grid-template-columns: 1fr; } }
  .layout.wide { grid-template-columns: 1fr; }
  .blockcols { display: grid; gap: 16px; }
  .blockcols > .block { border: 1px solid var(--line); border-radius: 6px; padding: 8px 10px; }
  @media (max-width: 900px) { .blockcols { grid-template-columns: 1fr !important; } }
  .card { background: #fff; border: 1px solid var(--line); border-radius: 8px; padding: 14px 16px; }
  .itemhead { display: flex; justify-content: space-between; color: var(--muted); font-size: 13px; margin-bottom: 8px; }
  .block { margin-bottom: 12px; }
  .block h3 { margin: 0 0 4px; font-size: 13px; text-transform: uppercase; letter-spacing: .03em; color: var(--muted); }
  .block p { margin: 0; white-space: pre-wrap; }
  .block.hidden p { color: var(--muted); font-style: italic; }
  .field { border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; margin-bottom: 12px; }
  .field.active { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(26, 95, 180, .15); }
  .field .label { font-weight: 600; }
  .field .req { color: var(--warn); }
  .field .help { color: var(--muted); font-size: 13px; margin: 2px 0 6px; }
  .scale { display: flex; gap: 6px; flex-wrap: wrap; }
  .scale button { min-width: 44px; }
  .scale button.on, .opt.on { background: var(--accent); color: #fff; border-color: var(--accent); }
  .opts { max-height: 260px; overflow: auto; border-top: 1px solid var(--line); margin-top: 6px; padding-top: 4px; }
  .group { font-size: 12px; color: var(--muted); margin: 6px 0 2px; text-transform: uppercase; }
  label.opt { display: block; padding: 2px 6px; border-radius: 4px; border: 1px solid transparent; cursor: pointer; }
  label.opt input { margin-right: 6px; }
  .chips { display: flex; flex-wrap: wrap; gap: 4px; margin: 4px 0; }
  .chip { background: #e8f0fb; border-radius: 10px; padding: 1px 8px; font-size: 13px; }
  .ns { margin-top: 6px; font-size: 13px; }
  textarea { width: 100%; min-height: 70px; }
  .nav { display: flex; gap: 8px; margin-top: 10px; }
  .done { color: var(--ok); font-weight: 600; }
  .todo { color: var(--warn); }
  kbd { border: 1px solid var(--line); border-bottom-width: 2px; border-radius: 4px; padding: 0 4px; font-size: 12px; }
</style>
</head>
<body>
<header>
  <div class="bar">
    <span class="title" id="title"></span>
    <label>Rater <input type="text" id="rater" size="12" placeholder="your name"></label>
    <div class="progress" title="done / total"><div id="progress"></div></div>
    <span class="count" id="count"></span>
    <span class="saved" id="saved">not saved yet</span>
  </div>
  <div class="bar" style="margin-top:8px">
    <button id="prev">&larr; Previous (P)</button>
    <button id="next">Next (N) &rarr;</button>
    <button id="first">First unfinished (U)</button>
    <span style="margin-left:auto"></span>
    <button id="export">Export</button>
    <button id="import">Import backup</button>
    <input type="file" id="importfile" accept=".json,application/json" hidden>
  </div>
</header>
<main>
  <details class="howto" open>
    <summary>How to use</summary>
    <ul id="howto"></ul>
    <ul>
      <li>Every mark is saved in this browser automatically (see "saved" at the top). Closing and reopening this file loses nothing, as long as you use the same browser and the same file.</li>
      <li>The number keys (the numbers on the rating buttons) set the highlighted rating, then move to the next rating; click a box to highlight it. <kbd>N</kbd> / <kbd>P</kbd> next / previous item, <kbd>U</kbd> first unfinished item (not while typing in a text box).</li>
      <li>Press <b>Export</b> now and then: it downloads a JSON backup of everything marked so far. <b>Import backup</b> loads such a file, e.g. to continue in another browser.</li>
    </ul>
  </details>
  <div id="panels"></div>
  <div class="layout" id="layout">
    <section class="card" id="item"></section>
    <section class="card" id="form"></section>
  </div>
</main>
<script type="application/json" id="sheet-data">__SHEET__</script>
<script>
"use strict";
const SHEET = JSON.parse(document.getElementById("sheet-data").textContent);
const SHEET_HASH = "__HASH__";
const PAGE_VERSION = "__VERSION__";
const NS = "not_stated";
const STORE_KEY = "humansheet:" + SHEET.sheet_id + ":" + SHEET_HASH;
const $ = (id) => document.getElementById(id);

function emptyState() { return { rater: "", index: 0, items: {} }; }
let storageOk = true;
let state = load();
let activeField = 0;

function load() {
  try {
    const raw = window.localStorage.getItem(STORE_KEY);
    return raw ? Object.assign(emptyState(), JSON.parse(raw)) : emptyState();
  } catch (e) { storageOk = false; return emptyState(); }
}
function save() {
  try {
    window.localStorage.setItem(STORE_KEY, JSON.stringify(state));
    storageOk = true;
    $("saved").textContent = "saved " + new Date().toLocaleTimeString();
    $("saved").className = "saved";
  } catch (e) {
    storageOk = false;
    $("saved").textContent = "NOT SAVED (browser storage unavailable) - use Export";
    $("saved").className = "saved bad";
  }
}
function marked(v) { return v !== undefined && v !== null && v !== "" && !(Array.isArray(v) && v.length === 0); }
function entry(key) { return state.items[key] || (state.items[key] = { marks: {}, first_at: null, last_at: null }); }
function isDone(key) {
  const e = state.items[key];
  return SHEET.fields.every((f) => !f.required || (e && marked(e.marks[f.name])));
}
function setMark(key, name, value) {
  const e = entry(key);
  const now = new Date().toISOString();
  if (!e.first_at) e.first_at = now;
  e.last_at = now;
  if (marked(value)) e.marks[name] = value; else delete e.marks[name];
  save();
  renderProgress();
}
function el(tag, attrs, text) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") n.className = v; else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v);
  }
  if (text !== undefined) n.textContent = text;
  return n;
}
function renderProgress() {
  const done = SHEET.items.filter((i) => isDone(i.key)).length;
  $("progress").style.width = (100 * done / SHEET.items.length) + "%";
  $("count").textContent = done + " / " + SHEET.items.length + " done";
}
function ratingFields() { return SHEET.fields.map((f, i) => [f, i]).filter(([f]) => f.kind === "rating").map(([, i]) => i); }

function renderItem() {
  const item = SHEET.items[state.index];
  const box = $("item");
  box.replaceChildren();
  const head = el("div", { class: "itemhead" });
  head.append(el("span", {}, "Item " + (state.index + 1) + " of " + SHEET.items.length),
              el("span", { class: isDone(item.key) ? "done" : "todo" }, isDone(item.key) ? "done" : "to do"));
  box.append(head);
  const cols = SHEET.block_columns || 1;
  let holder = box;
  if (cols > 1) {
    holder = el("div", { class: "blockcols" });
    holder.style.gridTemplateColumns = "repeat(" + cols + ", minmax(0, 1fr))";
    box.append(holder);
  }
  const marks = (state.items[item.key] || { marks: {} }).marks;
  for (const b of item.blocks) {
    const shown = !b.after || marked(marks[b.after]);
    const d = el("div", { class: "block" + (shown ? "" : " hidden") });
    if (b.label) d.append(el("h3", {}, b.label));
    if (shown) d.append(el("p", {}, b.text));
    else {
      const f = SHEET.fields.find((x) => x.name === b.after);
      d.append(el("p", {}, "Shown after you give \u201c" + (f ? f.label : b.after) + "\u201d."));
    }
    holder.append(d);
  }
  renderForm();
}

function renderForm() {
  const item = SHEET.items[state.index];
  const marks = (state.items[item.key] || { marks: {} }).marks;
  const form = $("form");
  form.replaceChildren();
  SHEET.fields.forEach((f, idx) => {
    const box = el("div", { class: "field" + (idx === activeField ? " active" : ""), onclick: () => { activeField = idx; markActive(); } });
    const lab = el("div", { class: "label" }, f.label);
    if (f.required) lab.append(el("span", { class: "req" }, " *"));
    box.append(lab);
    if (f.help) box.append(el("div", { class: "help" }, f.help));
    const value = marks[f.name];
    const ns = value === NS;
    if (f.kind === "rating") {
      const scale = el("div", { class: "scale" });
      for (const o of f.options) {
        const text = f.option_labels && f.option_labels[o] ? o + " " + f.option_labels[o] : String(o);
        scale.append(el("button", { class: value === o ? "on" : "", type: "button",
          onclick: (ev) => { ev.stopPropagation(); setMark(item.key, f.name, value === o ? null : o); activeField = idx; renderItem(); } }, text));
      }
      box.append(scale);
    } else if (f.kind === "single" || f.kind === "multi" || f.kind === "ranked") {
      const many = f.kind !== "single";
      const chosen = ns ? [] : (many ? (value || []) : (marked(value) ? [value] : []));
      if (many) lab.append(el("span", { class: "limit" }, "  (up to " + f.max + (f.kind === "ranked" ? ", in order of importance)" : ")")));
      const chips = el("div", { class: "chips" });
      chosen.forEach((v, n) => {
        const o = f.options.find((x) => x.value === v);
        chips.append(el("span", { class: "chip" }, (f.kind === "ranked" ? (n + 1) + ". " : "") + (o ? o.label : v)));
      });
      box.append(chips);
      if (f.options.length > 12) {
        const search = el("input", { type: "search", placeholder: "filter options", style: "width:100%" });
        search.addEventListener("input", () => {
          const q = search.value.toLowerCase();
          for (const row of list.querySelectorAll("label.opt")) row.hidden = q && !row.dataset.text.includes(q);
        });
        box.append(search);
      }
      const list = el("div", { class: "opts" });
      const first = (item.group_first && item.group_first[f.name]) || [];
      const rank = (o) => { const i = first.indexOf(o.group); return i === -1 ? first.length : i; };
      const options = f.options.map((o, i) => [o, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([o]) => o);
      const full = many && chosen.length >= f.max;
      let group = null;
      for (const o of options) {
        if (o.group && o.group !== group) { group = o.group; list.append(el("div", { class: "group" }, group)); }
        const input = el("input", { type: many ? "checkbox" : "radio", name: item.key + "-" + f.name });
        input.checked = chosen.includes(o.value);
        input.disabled = ns || (full && !input.checked);
        input.addEventListener("change", () => {
          let next;
          if (f.kind === "multi") {
            const set = new Set(chosen);
            if (input.checked) set.add(o.value); else set.delete(o.value);
            next = f.options.map((x) => x.value).filter((x) => set.has(x));
          } else if (f.kind === "ranked") {
            next = input.checked ? chosen.concat([o.value]) : chosen.filter((x) => x !== o.value);
          } else { next = o.value; }
          setMark(item.key, f.name, next);
          activeField = idx;
          renderItem();
        });
        const row = el("label", { class: "opt" + (input.checked ? " on" : "") });
        if (o.hint) row.title = o.hint;
        row.dataset.text = (o.label + " " + o.value + " " + o.group).toLowerCase();
        row.append(input, document.createTextNode(o.label));
        list.append(row);
      }
      box.append(list);
    } else {
      const area = el("textarea", { maxlength: String(f.max_len) });
      area.value = ns || !marked(value) ? "" : value;
      area.disabled = ns;
      area.addEventListener("input", () => setMark(item.key, f.name, area.value));
      box.append(area);
    }
    if (f.allow_not_stated) {
      const cb = el("input", { type: "checkbox" });
      cb.checked = ns;
      cb.addEventListener("change", () => { setMark(item.key, f.name, cb.checked ? NS : null); activeField = idx; renderItem(); });
      const row = el("label", { class: "ns" });
      row.append(cb, document.createTextNode(" not stated"));
      box.append(row);
    }
    form.append(box);
  });
  const nav = el("div", { class: "nav" });
  nav.append(el("button", { type: "button", onclick: () => go(state.index - 1) }, "\\u2190 Previous"),
             el("button", { type: "button", onclick: () => go(state.index + 1) }, "Next \\u2192"));
  form.append(nav);
}
function markActive() {
  const boxes = $("form").querySelectorAll(".field");
  boxes.forEach((b, i) => b.classList.toggle("active", i === activeField));
}
function go(index) {
  if (index < 0 || index >= SHEET.items.length) return;
  state.index = index;
  const ratings = ratingFields();
  activeField = ratings.length ? ratings[0] : 0;
  save();
  renderItem();
  window.scrollTo(0, 0);
}
function firstUnfinished() {
  const i = SHEET.items.findIndex((it) => !isDone(it.key));
  go(i === -1 ? state.index : i);
}
function stamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + "-" + p(d.getHours()) + p(d.getMinutes());
}
function exportJson() {
  const doc = { sheet_id: SHEET.sheet_id, sheet_hash: SHEET_HASH, page_version: PAGE_VERSION, rater: state.rater,
                exported_at: new Date().toISOString(), items: state.items };
  const blob = new Blob([JSON.stringify(doc, null, 2)], { type: "application/json" });
  const a = el("a", { href: URL.createObjectURL(blob), download: SHEET.sheet_id + "_" + stamp() + ".json" });
  document.body.append(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}
function importJson(file) {
  const reader = new FileReader();
  reader.onload = () => {
    let doc;
    try { doc = JSON.parse(reader.result); } catch (e) { alert("This file is not valid JSON."); return; }
    if (doc.sheet_id !== SHEET.sheet_id || doc.sheet_hash !== SHEET_HASH) {
      alert("This backup belongs to another sheet (or another version of it). Nothing was loaded.");
      return;
    }
    if (!confirm("Replace the marks in this browser with the backup from " + (doc.exported_at || "?") + "?")) return;
    state = Object.assign(emptyState(), { rater: doc.rater || "", items: doc.items || {} });
    $("rater").value = state.rater;
    save();
    renderProgress();
    firstUnfinished();
  };
  reader.readAsText(file);
}
function typing(ev) { const t = ev.target; return t && (t.tagName === "TEXTAREA" || (t.tagName === "INPUT" && t.type !== "checkbox" && t.type !== "radio")); }
document.addEventListener("keydown", (ev) => {
  if (typing(ev) || ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = ev.key.toLowerCase();
  if (k === "n") { go(state.index + 1); ev.preventDefault(); }
  else if (k === "p") { go(state.index - 1); ev.preventDefault(); }
  else if (k === "u") { firstUnfinished(); ev.preventDefault(); }
  else if (/^[0-9]$/.test(k)) {
    const f = SHEET.fields[activeField];
    if (!f || f.kind !== "rating" || !f.options.includes(Number(k))) return;
    setMark(SHEET.items[state.index].key, f.name, Number(k));
    const ratings = ratingFields();
    const pos = ratings.indexOf(activeField);
    if (pos >= 0 && pos < ratings.length - 1) activeField = ratings[pos + 1];
    renderItem();
    ev.preventDefault();
  }
});
$("title").textContent = SHEET.title;
for (const line of SHEET.how_to) $("howto").append(el("li", {}, line));
if ((SHEET.block_columns || 1) > 1) $("layout").classList.add("wide");  // blocks side by side, inputs below
for (const panel of SHEET.panels || []) {
  const d = el("details", { class: "panel" });
  d.append(el("summary", {}, panel.title));
  const ul = el("ul");
  for (const line of panel.lines) ul.append(el("li", {}, line));
  d.append(ul);
  $("panels").append(d);
}
$("rater").value = state.rater;
$("rater").addEventListener("input", () => { state.rater = $("rater").value; save(); });
$("prev").addEventListener("click", () => go(state.index - 1));
$("next").addEventListener("click", () => go(state.index + 1));
$("first").addEventListener("click", firstUnfinished);
$("export").addEventListener("click", exportJson);
$("import").addEventListener("click", () => $("importfile").click());
$("importfile").addEventListener("change", (ev) => { if (ev.target.files[0]) importJson(ev.target.files[0]); ev.target.value = ""; });
if (!storageOk) { $("saved").textContent = "NOT SAVED (browser storage unavailable) - use Export"; $("saved").className = "saved bad"; }
else if (Object.keys(state.items).length) { $("saved").textContent = "restored from this browser"; }
state.index = Math.min(state.index || 0, SHEET.items.length - 1);
activeField = ratingFields().length ? ratingFields()[0] : 0;
renderProgress();
renderItem();
</script>
</body>
</html>
"""


def embed_json(doc: Any) -> str:
    """JSON safe inside a <script> element (no closing tag, no HTML comment opener)."""
    text = json.dumps(doc, ensure_ascii=False, sort_keys=True)
    return text.replace("</", "<\\/").replace("<!--", "<\\u0021--")


def html_escape(text: str) -> str:
    """Escape text for the <title> element."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render(sheet: Mapping[str, Any], sheet_hash: str) -> str:
    """The page of a built sheet."""
    return (TEMPLATE.replace("__TITLE__", html_escape(str(sheet["title"])))
            .replace("__HASH__", sheet_hash).replace("__VERSION__", PAGE_VERSION)
            .replace("__SHEET__", embed_json(sheet)))
