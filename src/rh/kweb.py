"""`rh learn serve` — a local web UI over the global knowledge DB.

The DB is the agents' record; this page is the user's. It lists, searches and
adds/edits/deletes entries in one HTML file served by the standard library — no
dependency, no build step, no network beyond this machine.

Safety is the loopback binding plus a per-run token: every mutating request must
carry `X-RH-Token` (a cross-site form or fetch cannot set a custom header
without a CORS preflight, which this server never allows), and a non-loopback
`Host` header is refused so a DNS-rebinding page cannot reach it either.

`shortcut: one page, no auth beyond the local token — do not bind to a public
interface; add user auth before that is ever wanted.`
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import knowledge

KINDS = knowledge.KINDS
MAX_BODY = 64 * 1024
_LOCAL_HOST = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|\[::1\])(:\d+)?$", re.I)

INDEX = """<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>rh knowledge</title>
<style>
 :root {
   --bg:#f6f5f1; --panel:#fffdf9; --ink:#1c1c1a; --muted:#6f6d65; --line:#e4e1d8;
   --soft:#f0eee7; --accent:#0b6b5b; --accent-ink:#fff; --accent-soft:#e4f1ed;
   --danger:#a12a2a; --danger-soft:#fbeaea; --warn:#8a5a00; --shadow:0 1px 2px #0000000d, 0 12px 32px #00000012;
   --radius:12px;
 }
 @media (prefers-color-scheme: dark) {
   :root { --bg:#141513; --panel:#1c1e1b; --ink:#eceae3; --muted:#9d9a90; --line:#30332e;
           --soft:#252822; --accent:#5cc4ac; --accent-ink:#06231d; --accent-soft:#1f3b34;
           --danger:#f08a8a; --danger-soft:#3a2020; --warn:#e0b25a; --shadow:0 1px 2px #0000004d, 0 12px 32px #00000066; }
 }
 * { box-sizing:border-box }
 html, body { height:100% }
 body { margin:0; font:16px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif; color:var(--ink); background:var(--bg) }
 header { position:sticky; top:0; z-index:10; display:flex; align-items:center; gap:14px; padding:14px 24px; background:color-mix(in srgb, var(--bg) 88%, transparent); backdrop-filter:blur(10px); border-bottom:1px solid var(--line) }
 .brand { display:flex; align-items:center; gap:12px; min-width:0 }
 .mark { display:grid; place-items:center; width:36px; height:36px; border-radius:10px; background:var(--accent); color:var(--accent-ink); font-weight:700; font-size:15px; letter-spacing:.02em; flex:none }
 h1 { font-size:18px; margin:0; font-weight:650; letter-spacing:-.01em }
 .dim { color:var(--muted); font-size:14px }
 #db { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; max-width:48vw; font:12.5px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace }
 .stats { margin-left:auto; display:flex; gap:8px; flex-wrap:wrap; justify-content:flex-end }
 .stat { background:var(--panel); border:1px solid var(--line); border-radius:999px; padding:4px 10px; font-size:13px; color:var(--muted); white-space:nowrap }
 .stat b { color:var(--ink); font-weight:650 }
 .shell { display:grid; grid-template-columns:220px minmax(0,1fr); gap:20px; max-width:1360px; margin:0 auto; padding:20px 24px 48px }
 aside { position:sticky; top:80px; align-self:start; max-height:calc(100vh - 100px); overflow:auto; padding:4px 4px 4px 0 }
 .sidehead { padding:6px 10px 8px; font-size:12px; font-weight:650; letter-spacing:.08em; text-transform:uppercase; color:var(--muted) }
 .topiclist { display:flex; flex-direction:column; gap:2px }
 .topic { display:flex; align-items:center; justify-content:space-between; gap:8px; width:100%; padding:7px 10px; border:0; border-radius:8px; background:transparent; color:var(--ink); text-align:left; cursor:pointer; font:14px/1.35 inherit }
 .topic:hover { background:var(--soft) }
 .topic[aria-pressed="true"] { background:var(--accent-soft); color:var(--accent); font-weight:600 }
 .topic span:last-child { color:var(--muted); font-size:12.5px; font-variant-numeric:tabular-nums }
 main { min-width:0 }
 .toolbar { display:flex; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:14px }
 .tabs { display:flex; gap:4px; padding:3px; background:var(--soft); border-radius:10px }
 .tabs button { border:0; background:transparent; color:var(--muted); padding:7px 11px; border-radius:8px; cursor:pointer; font:14px/1.2 inherit; font-weight:550; white-space:nowrap }
 .tabs button:hover { color:var(--ink) }
 .tabs button[aria-selected="true"] { background:var(--panel); color:var(--ink); box-shadow:0 1px 3px #0000001a }
 .tabs .count { color:var(--muted); font-weight:500; font-size:12px; margin-left:3px }
 .searchbox { position:relative; flex:1 1 220px; min-width:190px; max-width:420px }
 .searchbox input { width:100%; padding:9px 32px 9px 12px }
 .searchbox kbd { position:absolute; right:9px; top:50%; transform:translateY(-50%); font:11px/1 ui-monospace,monospace; color:var(--muted); border:1px solid var(--line); border-radius:5px; padding:3px 5px; background:var(--panel) }
 button, select, input, textarea { font:inherit; padding:9px 11px; border:1px solid var(--line); border-radius:8px; background:var(--panel); color:inherit }
 input:focus-visible, textarea:focus-visible, select:focus-visible, button:focus-visible { outline:2px solid color-mix(in srgb, var(--accent) 55%, transparent); outline-offset:1px }
 button { cursor:pointer }
 button.primary { background:var(--accent); border-color:var(--accent); color:var(--accent-ink); font-weight:600 }
 button.primary:hover { filter:brightness(1.05) }
 button.ghost { background:transparent }
 button.ghost:hover { background:var(--soft) }
 .switch { display:flex; align-items:center; gap:7px; color:var(--muted); font-size:14px; white-space:nowrap; cursor:pointer; user-select:none }
 .switch input { width:16px; height:16px; accent-color:var(--accent); padding:0 }
 .summaryline { display:flex; align-items:center; gap:8px; min-height:22px; margin:0 0 9px 2px; color:var(--muted); font-size:13.5px }
 .summaryline strong { color:var(--ink); font-weight:600 }
 .tablewrap { background:var(--panel); border:1px solid var(--line); border-radius:var(--radius); box-shadow:0 1px 2px #0000000a; overflow:hidden }
 table { border-collapse:collapse; width:100%; table-layout:fixed }
 th { text-align:left; padding:11px 14px; border-bottom:1px solid var(--line); background:color-mix(in srgb, var(--soft) 55%, var(--panel)); color:var(--muted); font-size:12px; font-weight:650; letter-spacing:.07em; text-transform:uppercase }
 th.idcol { width:60px } th.kindcol { width:90px } th.topiccol { width:160px } th.actionscol { width:210px }
 td { padding:13px 14px; border-bottom:1px solid var(--line); vertical-align:top }
 tr:last-child td { border-bottom:0 }
 tbody tr { transition:background .12s ease }
 tbody tr:hover { background:color-mix(in srgb, var(--soft) 42%, transparent) }
 tr.retired { opacity:.62 }
 .idchip { font:12.5px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace; color:var(--muted) }
 .kindtag, .tag { display:inline-flex; align-items:center; gap:4px; border:1px solid var(--line); border-radius:999px; padding:1px 8px; font-size:12px; line-height:1.6; color:var(--muted); background:var(--soft); white-space:nowrap }
 .kindtag { color:var(--accent); background:var(--accent-soft); border-color:transparent; font-weight:600; text-transform:capitalize }
 .titleline { font-weight:620; line-height:1.4; overflow-wrap:anywhere }
 .excerpt { margin-top:3px; color:var(--muted); font-size:14px; line-height:1.5; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; overflow-wrap:anywhere; white-space:pre-wrap }
 .tags { display:flex; gap:5px; flex-wrap:wrap; margin-top:7px }
 .retiredtag { color:var(--danger); background:var(--danger-soft); border-color:transparent }
 .actions { display:flex; gap:5px; justify-content:flex-end; flex-wrap:wrap }
 .actions button { padding:5px 8px; font-size:12.5px; background:transparent; border-color:transparent; color:var(--muted) }
 .actions button:hover { background:var(--soft); color:var(--ink); border-color:var(--line) }
 .actions button.danger { color:var(--danger) }
 .actions button.danger:hover { background:var(--danger-soft); border-color:transparent }
 .empty { padding:46px 24px; text-align:center; color:var(--muted) }
 .empty b { display:block; color:var(--ink); font-size:16px; margin-bottom:4px }
 .loading { opacity:.55 }
 dialog { width:min(760px,94vw); max-height:90vh; border:1px solid var(--line); border-radius:16px; padding:0; color:var(--ink); background:var(--panel); box-shadow:var(--shadow); overflow:auto }
 dialog::backdrop { background:#0006; backdrop-filter:blur(2px) }
 dialog[open] { animation:pop .14s ease-out }
 @keyframes pop { from { transform:translateY(5px) scale(.985); opacity:.7 } to { transform:none; opacity:1 } }
 .dialoghead { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:18px 22px 0 }
 .dialoghead h2 { margin:0; font-size:20px; letter-spacing:-.015em }
 .dialoghead .x { border:0; background:transparent; color:var(--muted); font-size:24px; line-height:1; padding:2px 4px; border-radius:6px }
 .dialoghead .x:hover { background:var(--soft); color:var(--ink) }
 .dialogbody { padding:16px 22px 22px }
 .formgrid { display:grid; grid-template-columns:110px minmax(0,1fr); gap:10px 14px; align-items:start }
 .formgrid label { padding-top:8px; color:var(--muted); font-size:14px }
 .formgrid input, .formgrid textarea { width:100% }
 .formgrid textarea { min-height:96px; resize:vertical; line-height:1.5 }
 .formgrid .hint { color:var(--muted); font-size:12.5px; margin-top:4px }
 .formfoot { display:flex; justify-content:flex-end; gap:8px; margin-top:20px; padding-top:14px; border-top:1px solid var(--line) }
 .peekbadges { display:flex; gap:6px; flex-wrap:wrap; align-items:center; margin:0 0 10px }
 .peekprose { white-space:pre-wrap; margin:8px 0 0; font-size:16px; line-height:1.65; overflow-wrap:anywhere }
 .peekh3 { font-size:12.5px; margin:20px 0 5px; text-transform:uppercase; letter-spacing:.07em; color:var(--muted); font-weight:650 }
 .peeklist { margin:5px 0 0; padding-left:22px; font-size:15.5px; line-height:1.6 }
 .peeklist li { margin:3px 0 }
 .meta { display:grid; grid-template-columns:110px minmax(0,1fr); gap:6px 14px; margin-top:20px; padding-top:14px; border-top:1px solid var(--line); font-size:14px }
 .meta .k { color:var(--muted) }
 .linkrow { display:flex; align-items:baseline; gap:8px; width:100%; text-align:left; border:0; background:transparent; padding:5px 6px; border-radius:7px; cursor:pointer; font-size:15px }
 .linkrow:hover { background:var(--soft) }
 #toasts { position:fixed; right:18px; bottom:18px; display:flex; flex-direction:column; gap:8px; z-index:99; max-width:min(360px,90vw) }
 .toast { padding:10px 12px; border-radius:10px; border:1px solid var(--line); background:var(--panel); box-shadow:var(--shadow); font-size:14px; animation:pop .14s ease-out }
 .toast.error { border-color:color-mix(in srgb, var(--danger) 35%, var(--line)); color:var(--danger) }
 .toast.ok { border-color:color-mix(in srgb, var(--accent) 35%, var(--line)); color:var(--accent) }
 @media (max-width:860px) {
   .shell { grid-template-columns:minmax(0,1fr); padding:14px }
   aside { position:static; max-height:none; padding:0 }
   .topiclist { flex-direction:row; overflow:auto; padding-bottom:4px }
   .topic { width:auto; white-space:nowrap }
   .sidehead { padding-left:2px }
   .topic span:last-child { display:none }
   header { padding:12px 14px }
   .stats { display:none }
   .idcol, .kindcol { display:none }
   td, th { padding:11px 10px }
   th.topiccol { width:110px }
   th.actionscol { width:auto }
   .formgrid { grid-template-columns:1fr; gap:4px }
   .formgrid label { padding-top:10px }
 }
 @media (max-width:620px) {
   .tablewrap { background:transparent; border:0; box-shadow:none }
   table, tbody, tr, td { display:block; width:100% }
   thead { display:none }
   tbody tr { background:var(--panel); border:1px solid var(--line); border-radius:var(--radius); margin-bottom:10px; padding:4px 0 }
   td { border:0; padding:6px 13px }
   td.topiccol, th.topiccol { width:auto }
   td.actions { justify-content:flex-start }
   .actions { justify-content:flex-start; padding-bottom:8px }
 }
</style>
<header>
 <div class="brand">
   <div class="mark">rh</div>
   <div style="min-width:0">
     <h1>Knowledge</h1>
     <div id="db" class="dim">:memory:</div>
   </div>
 </div>
 <div class="stats" id="stats"></div>
</header>
<div class="shell">
 <aside>
   <div class="sidehead">Topics</div>
   <div class="topiclist" id="topics"></div>
 </aside>
 <main>
   <div class="toolbar">
     <div class="tabs" id="tabs" role="tablist" aria-label="Entry kind"></div>
     <div class="searchbox">
       <input id="q" placeholder="Search title, detail, tags…" aria-label="Search entries">
       <kbd>/</kbd>
     </div>
     <label class="switch"><input type="checkbox" id="retired"> Show retired</label>
     <span style="flex:1"></span>
     <button class="primary" id="new">+ New entry</button>
   </div>
   <div class="summaryline" id="summary"></div>
   <div class="tablewrap">
     <table>
       <thead><tr><th class="idcol">id</th><th class="kindcol">kind</th><th class="topiccol">topic</th><th>problem / title</th><th class="actionscol"></th></tr></thead>
       <tbody id="rows"><tr><td colspan="5" class="empty">Loading…</td></tr></tbody>
     </table>
   </div>
 </main>
</div>
<dialog id="form">
 <div class="dialoghead"><h2 id="formtitle">New entry</h2><button type="button" class="x" id="formclose" aria-label="Close">×</button></div>
 <div class="dialogbody"><form id="fields"></form></div>
</dialog>
<dialog id="peek">
 <div class="dialoghead"><h2 id="peektitle">Entry</h2><button type="button" class="x" id="peekclose" aria-label="Close">×</button></div>
 <div class="dialogbody" id="peekBody"></div>
</dialog>
<div id="toasts" aria-live="polite"></div>
<script>
const TOKEN = "%%TOKEN%%";
const KINDS = ["mistake", "learning", "instruction", "map"];
const STATE = { kind: "mistake", editing: null, topic: "", rows: [], topics: [] };

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

function toast(message, kind = "error") {
  const node = document.createElement("div");
  node.className = `toast ${kind}`;
  node.textContent = message;
  $("toasts").appendChild(node);
  setTimeout(() => node.remove(), 4200);
}

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.headers["X-RH-Token"] = TOKEN;
    init.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, init);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText || "request failed");
  return data;
}

function kindCount(kind) {
  return STATE.topics.reduce((n, t) => n + (t[kind === "map" ? "map" : kind + "s"] || 0), 0);
}

function renderTabs() {
  $("tabs").innerHTML = KINDS.map((k) =>
    `<button role="tab" data-kind="${k}" aria-selected="${k === STATE.kind}">${k}s<span class="count">${kindCount(k)}</span></button>`).join("");
  for (const b of $("tabs").querySelectorAll("button"))
    b.onclick = () => { STATE.kind = b.dataset.kind; renderTabs(); load(); };
}

function renderTopics() {
  const total = STATE.topics.reduce((n, t) => n + t.mistakes + t.learnings + t.instructions + t.map, 0);
  const items = [
    `<button class="topic" data-topic="" aria-pressed="${STATE.topic === ""}"><span>All topics</span><span>${total}</span></button>`,
    ...STATE.topics.map((t) => {
      const n = t.mistakes + t.learnings + t.instructions + t.map;
      return `<button class="topic" data-topic="${esc(t.topic)}" aria-pressed="${STATE.topic === t.topic}"><span>${esc(t.topic)}</span><span>${n}</span></button>`;
    }),
  ];
  $("topics").innerHTML = items.join("");
  for (const b of $("topics").querySelectorAll("button"))
    b.onclick = () => { STATE.topic = b.dataset.topic; renderTopics(); load(); };
}

function renderStats() {
  const entries = STATE.topics.reduce((n, t) => n + t.mistakes + t.learnings + t.instructions + t.map, 0);
  const open = STATE.topics.reduce((n, t) => n + (t.open_map || 0), 0);
  $("stats").innerHTML = `
    <span class="stat"><b>${entries}</b> active entries</span>
    <span class="stat"><b>${STATE.topics.length}</b> topics</span>
    ${open ? `<span class="stat"><b>${open}</b> open maps</span>` : ""}`;
}

function tagsHtml(e) {
  const tags = [...(e.tags || [])];
  return tags.length ? `<div class="tags">${tags.map((t) => `<span class="tag">${esc(t)}</span>`).join("")}</div>` : "";
}

function excerpt(e) {
  if (e.kind === "map") {
    const bits = [];
    if (e.approach) bits.push(`approach: ${e.approach}`);
    if (e.steps?.length) bits.push(`${e.steps.length} step${e.steps.length === 1 ? "" : "s"}`);
    else bits.push("open — no steps yet");
    if (e.variations?.length) bits.push(`${e.variations.length} variation${e.variations.length === 1 ? "" : "s"}`);
    return bits.join(" · ");
  }
  return e.detail || "";
}

function renderRows() {
  const rows = STATE.rows;
  const query = $("q").value.trim();
  const filtered = STATE.topic || query;
  $("summary").innerHTML = query
    ? `<strong>${rows.length}</strong> match${rows.length === 1 ? "" : "es"} in ${STATE.kind}s for “${esc(query)}”${STATE.topic ? ` in <strong>${esc(STATE.topic)}</strong>` : ""}`
    : filtered
      ? `<strong>${rows.length}</strong> ${STATE.kind}${rows.length === 1 ? "" : "s"}${STATE.topic ? ` in <strong>${esc(STATE.topic)}</strong>` : ""}`
      : `<strong>${rows.length}</strong> ${STATE.kind}${rows.length === 1 ? "" : "s"}`;
  if (!rows.length) {
    $("rows").innerHTML = `<tr><td colspan="5" class="empty"><b>Nothing here yet</b>${query ? "Try a different search or topic." : `Add the first ${STATE.kind}.`}</td></tr>`;
    return;
  }
  $("rows").innerHTML = rows.map((e) => {
    const title = e.kind === "map" ? e.problem : e.title;
    const retired = e.state === "retired";
    return `<tr class="${retired ? "retired" : ""}">
      <td><span class="idchip">#${e.id}</span></td>
      <td><span class="kindtag">${esc(e.kind)}</span></td>
      <td>${esc(e.topic)}</td>
      <td>
        <div class="titleline">${esc(title)}</div>
        <div class="excerpt">${esc(excerpt(e))}</div>
        ${e.fix && e.kind !== "map" ? `<div class="tags"><span class="tag">fix: ${esc(e.fix)}</span></div>` : ""}
        ${tagsHtml(e)}
        ${retired ? `<div class="tags"><span class="tag retiredtag">retired: ${esc(e.retire_reason)}</span></div>` : ""}
      </td>
      <td class="actions">
        <div class="actions">
          <button type="button" data-act="view" data-id="${e.id}">view</button>
          <button type="button" data-act="edit" data-id="${e.id}">edit</button>
          ${retired ? "" : `<button type="button" data-act="retire" data-id="${e.id}">retire</button>`}
          <button type="button" class="danger" data-act="del" data-id="${e.id}">delete</button>
        </div>
      </td>
    </tr>`;
  }).join("");
  for (const b of $("rows").querySelectorAll("button[data-act]")) {
    const e = rows.find((r) => String(r.id) === b.dataset.id);
    if (!e) continue;
    if (b.dataset.act === "view") b.onclick = () => peek(e);
    if (b.dataset.act === "edit") b.onclick = () => edit(e);
    if (b.dataset.act === "retire") b.onclick = () => retire(e);
    if (b.dataset.act === "del") b.onclick = () => remove(e);
  }
}

async function load() {
  const params = new URLSearchParams({ kind: STATE.kind });
  const topic = STATE.topic.trim();
  if (topic) params.set("topic", topic);
  const q = $("q").value.trim();
  $("rows").classList.add("loading");
  try {
    let rows;
    if (q) {
      const sp = new URLSearchParams({ q, kind: STATE.kind });
      if (topic) sp.set("topic", topic);
      rows = (await api("/api/search?" + sp)).entries;
    } else {
      if ($("retired").checked) params.set("retired", "1");
      rows = (await api("/api/entries?" + params)).entries;
    }
    STATE.rows = rows;
    renderRows();
  } catch (err) {
    $("rows").innerHTML = `<tr><td colspan="5" class="empty"><b>Could not load entries</b>${esc(err.message)}</td></tr>`;
    toast(err.message);
  } finally {
    $("rows").classList.remove("loading");
  }
}

async function loadTopics() {
  try {
    const d = await api("/api/topics");
    STATE.topics = d.topics || [];
    $("db").textContent = d.db;
    renderTopics();
    renderTabs();
    renderStats();
  } catch (err) {
    toast(err.message);
  }
}

function line(k, v) {
  return v ? `<div class="k">${k}</div><div>${v}</div>` : "";
}

async function showEntry(kind, id) {
  const data = await api(`/api/entries/${kind}/${id}`);
  const x = data.entry, links = data.links || {};
  let html = `<div class="peekbadges">
      <span class="kindtag">${esc(x.kind)} #${x.id}</span>
      <span class="tag">${esc(x.topic)}</span>
      ${x.state === "retired" ? `<span class="tag retiredtag">retired</span>` : ""}
    </div>`;
  if (x.kind === "map") {
    if (x.approach) html += `<div class="peekprose">approach: ${esc(x.approach)}</div>`;
    html += x.steps.length
      ? `<div class="peekh3">Steps</div><ol class="peeklist">${x.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>`
      : `<div class="peekh3">Steps</div><div class="dim">open — no steps recorded yet</div>`;
    if (x.variations.length)
      html += `<div class="peekh3">Variations</div>` + x.variations.map((v) => `<div class="peekprose">if ${esc(v.when)} → ${esc(v.then)}</div>`).join("");
  } else {
    html += `<div class="peekprose">${esc(x.detail)}</div>`;
    if (x.fix) html += `<div class="peekh3">Fix</div><div class="peekprose">${esc(x.fix)}</div>`;
  }
  for (const [label, items] of Object.entries(links))
    if (items && items.length)
      html += `<div class="peekh3">${esc(label.replaceAll("_", " "))}</div>` + items.map((l) =>
        `<button type="button" class="linkrow" data-kind="${esc(l.kind)}" data-id="${l.id}">
           <span>${esc(l.kind === "map" ? l.problem : l.title)}</span>
           <span class="dim">· ${esc(l.topic)}</span>
         </button>`).join("");
  html += `<div class="meta">
    ${line("tags", (x.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join(" "))}
    ${line("from", esc(x.origin))}
    ${x.state === "retired" ? line("retired", esc(x.retire_reason)) : ""}
    ${x.superseded_by ? line("superseded by", esc(x.superseded_by)) : ""}
    ${line("recorded", esc(x.created_at))}
    ${line("updated", esc(x.updated_at))}
  </div>`;
  $("peektitle").textContent = x.kind === "map" ? x.problem : x.title;
  $("peekBody").innerHTML = html;
  for (const b of $("peekBody").querySelectorAll(".linkrow"))
    b.onclick = () => showEntry(b.dataset.kind, b.dataset.id).catch((err) => toast(err.message));
  if (!$("peek").open) $("peek").showModal();
}

function peek(e) {
  showEntry(e.kind || STATE.kind, e.id).catch((err) => toast(err.message));
}

async function retire(e) {
  const reason = prompt(`Retire ${STATE.kind} #${e.id} — why?`, "");
  if (!reason || !reason.trim()) return;
  try {
    await api(`/api/entries/${STATE.kind}/${e.id}/retire`, { method: "POST", body: { reason } });
    toast(`Retired #${e.id}`, "ok");
    await Promise.all([loadTopics(), load()]);
  } catch (err) { toast(err.message); }
}

async function remove(e) {
  if (!confirm(`Delete ${STATE.kind} #${e.id} for good? Retire keeps the record; delete does not.`)) return;
  try {
    await api(`/api/entries/${STATE.kind}/${e.id}`, { method: "DELETE" });
    toast(`Deleted #${e.id}`, "ok");
    await Promise.all([loadTopics(), load()]);
  } catch (err) { toast(err.message); }
}

function fields(e) {
  const isMap = STATE.kind === "map";
  const v = (k) => esc(e?.[k] ?? "");
  return `
    <div class="formgrid">
      <label for="f-topic">topic</label>
      <div><input id="f-topic" name="topic" required value="${v("topic")}" placeholder="photonics"></div>
      ${isMap
        ? `<label for="f-problem">problem</label>
           <div><input id="f-problem" name="problem" required value="${v("problem")}" placeholder="one clean statement"></div>
           <label for="f-approach">approach</label>
           <div><input id="f-approach" name="approach" value="${v("approach")}" placeholder="optional label for this way"></div>
           <label for="f-steps">steps</label>
           <div><textarea id="f-steps" name="steps" placeholder="one step per line">${esc((e?.steps || []).join("\\n"))}</textarea><div class="hint">One step per line, in order.</div></div>
           <label for="f-vars">variations</label>
           <div><textarea id="f-vars" name="variations" placeholder="when this happens => take this path">${esc((e?.variations || []).map((v) => `${v.when} => ${v.then}`).join("\\n"))}</textarea><div class="hint">One per line: condition =&gt; path.</div></div>`
        : `<label for="f-title">title</label>
           <div><input id="f-title" name="title" required value="${v("title")}" placeholder="one short line"></div>
           <label for="f-detail">detail</label>
           <div><textarea id="f-detail" name="detail" required>${v("detail")}</textarea></div>
           ${STATE.kind === "mistake" ? `<label for="f-fix">fix</label><div><input id="f-fix" name="fix" value="${v("fix")}" placeholder="what to do instead"></div>` : ""}`}
      <label for="f-tags">tags</label>
      <div><input id="f-tags" name="tags" value="${esc((e?.tags || []).join(", "))}" placeholder="comma separated"></div>
      <label for="f-origin">from</label>
      <div><input id="f-origin" name="origin" value="${v("origin")}" placeholder="agent or project"></div>
    </div>
    <div class="formfoot">
      <button type="button" class="ghost" id="cancel">cancel</button>
      <button type="button" class="primary" id="save">${e ? "Save changes" : "Add entry"}</button>
    </div>`;
}

function openForm(e) {
  STATE.editing = e || null;
  $("formtitle").textContent = e ? `Edit ${STATE.kind} #${e.id}` : `New ${STATE.kind}`;
  $("fields").innerHTML = fields(e);
  $("cancel").onclick = () => $("form").close();
  $("save").onclick = (ev) => { ev.preventDefault(); save(e); };
  $("fields").onsubmit = (ev) => { ev.preventDefault(); save(e); };
  $("form").showModal();
  $("f-topic").focus();
}

function edit(e) { openForm(e); }
function blank() { openForm(null); }

async function save(e) {
  const data = Object.fromEntries(new FormData($("fields")).entries());
  if (data.tags) data.tags = data.tags.split(",").map((t) => t.trim()).filter(Boolean);
  else data.tags = [];
  if (STATE.kind === "map") {
    data.steps = (data.steps || "").split("\\n").map((s) => s.trim()).filter(Boolean);
    data.variations = (data.variations || "").split("\\n").map((l) => l.trim()).filter(Boolean)
      .map((l) => { const [w, ...t] = l.split("=>"); return { when: (w || "").trim(), then: t.join("=>").trim() }; });
  }
  data.kind = STATE.kind;
  try {
    if (e) await api(`/api/entries/${STATE.kind}/${e.id}`, { method: "PUT", body: data });
    else await api("/api/entries", { method: "POST", body: data });
    $("form").close();
    toast(e ? `Saved #${e.id}` : "Entry added", "ok");
    await Promise.all([loadTopics(), load()]);
  } catch (err) {
    toast(err.message);
  }
}

$("new").onclick = blank;
$("formclose").onclick = () => $("form").close();
$("peekclose").onclick = () => $("peek").close();
for (const dlg of [$("form"), $("peek")])
  dlg.addEventListener("click", (ev) => { if (ev.target === dlg) dlg.close(); });
$("retired").onchange = load;
let timer;
$("q").oninput = () => { clearTimeout(timer); timer = setTimeout(load, 180); };
document.addEventListener("keydown", (ev) => {
  if (ev.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "")) {
    ev.preventDefault(); $("q").focus();
  }
});
renderTabs();
renderTopics();
renderStats();
loadTopics();
load();
</script>
"""


def _query(path: str) -> tuple[str, dict]:
    parts = urlparse(path)
    return parts.path.rstrip("/") or "/", parse_qs(parts.query)


def handle(
    store: knowledge.KnowledgeStore, method: str, path: str, body: dict
) -> tuple[int, dict]:
    """One request → (status, payload). Pure, so it is testable without sockets."""
    route, query = _query(path)
    try:
        if method == "GET" and route == "/api/topics":
            return 200, {"db": str(store.path), "topics": store.topics()}
        if method == "GET" and route == "/api/entries":
            kind = (query.get("kind") or ["mistake"])[0]
            return 200, {
                "entries": store.list_entries(
                    kind,
                    topic=(query.get("topic") or [""])[0],
                    include_retired=bool(query.get("retired")),
                )
            }
        if method == "GET" and route == "/api/search":
            return 200, {
                "entries": store.search(
                    (query.get("q") or [""])[0],
                    topic=(query.get("topic") or [""])[0],
                    kind=(query.get("kind") or [""])[0],
                )
            }
        if method == "POST" and route == "/api/entries":
            kind = str(body.get("kind") or "")
            if kind == "map":
                result = store.add_map(
                    str(body.get("topic") or ""),
                    str(body.get("problem") or ""),
                    approach=str(body.get("approach") or ""),
                    steps=[str(s) for s in body.get("steps") or []],
                    tags=list(body.get("tags") or []),
                    origin=str(body.get("origin") or ""),
                )
            else:
                result = store.add_entry(
                    kind,
                    str(body.get("topic") or ""),
                    str(body.get("title") or ""),
                    str(body.get("detail") or ""),
                    fix=str(body.get("fix") or ""),
                    tags=list(body.get("tags") or []),
                    origin=str(body.get("origin") or ""),
                )
            return 201, result
        match = re.fullmatch(r"/api/entries/([a-z]+)/(\d+)(/retire)?", route)
        if match:
            kind, ident, retire = (
                match.group(1),
                int(match.group(2)),
                bool(match.group(3)),
            )
            if kind not in KINDS:
                return 400, {"error": f"unknown kind {kind!r}"}
            if not retire and method == "GET":
                return 200, store.show(kind, ident)
            if retire and method == "POST":
                return 200, store.retire(kind, ident, str(body.get("reason") or ""))
            if method == "DELETE":
                # the user's own surface — the CLI and agents still have no delete
                return 200, store.delete(kind, ident)
            if method == "PUT":
                fields = {
                    "topic": body.get("topic") or None,
                    "tags": list(body["tags"])
                    if body.get("tags") is not None
                    else None,
                    "origin": body.get("origin") or None,
                }
                if kind == "map":
                    fields["problem"] = body.get("problem") or None
                    fields["approach"] = body.get("approach") or None
                else:
                    fields["title"] = body.get("title") or None
                    fields["detail"] = body.get("detail") or None
                    if kind == "mistake":
                        fields["fix"] = body.get("fix") or None
                result = store.edit(kind, ident, **fields)
                if kind == "map":
                    if body.get("steps") is not None:
                        store.set_steps(
                            ident, [str(s) for s in body.get("steps") or []]
                        )
                    if body.get("variations") is not None:
                        store.set_variations(ident, list(body.get("variations") or []))
                    result["entry"] = store.get(kind, ident)
                return 200, result
        return 404, {"error": "not found"}
    except KeyError as exc:
        return 404, {"error": str(exc.args[0] if exc.args else exc)}
    except ValueError as exc:
        return 400, {"error": str(exc)}


class _Handler(BaseHTTPRequestHandler):
    server_version = "rh-knowledge"
    store: knowledge.KnowledgeStore
    token = ""

    def log_message(
        self, format: str, *args: Any
    ) -> None:  # quiet: a UI, not a server log
        pass

    def _send(self, status: int, payload: dict | str, content_type="application/json"):
        raw = (
            json.dumps(payload).encode()
            if content_type == "application/json"
            else str(payload).encode()
        )
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _host_ok(self) -> bool:
        return bool(_LOCAL_HOST.match(self.headers.get("Host", "")))

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("request body too large")
        if not length:
            return {}
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        return data

    def _guarded(self, method: str):
        if not self._host_ok():
            return self._send(403, {"error": "non-local Host header"}), None
        if method != "GET" and self.headers.get("X-RH-Token") != self.token:
            return self._send(403, {"error": "missing or wrong X-RH-Token"}), None
        try:
            return None, self._body()
        except (ValueError, json.JSONDecodeError) as exc:
            return self._send(400, {"error": str(exc)}), None

    def do_GET(self):  # noqa: N802 (http.server API)
        route, _ = _query(self.path)
        if route == "/":
            return self._send(
                200, INDEX.replace("%%TOKEN%%", self.token), "text/html; charset=utf-8"
            )
        if not self._host_ok():
            return self._send(403, {"error": "non-local Host header"})
        status, payload = handle(self.store, "GET", self.path, {})
        self._send(status, payload)

    def _mutate(self, method: str):
        early, body = self._guarded(method)
        if early is not None or body is None:
            return
        status, payload = handle(self.store, method, self.path, body)
        self._send(status, payload)

    def do_POST(self):  # noqa: N802
        self._mutate("POST")

    def do_PUT(self):  # noqa: N802
        self._mutate("PUT")

    def do_DELETE(self):  # noqa: N802
        self._mutate("DELETE")


def serve(
    store: knowledge.KnowledgeStore | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> int:
    """Run the UI until Ctrl-C. Returns the port it bound (port 0 picks one)."""
    store = store or knowledge.KnowledgeStore()
    handler = type(
        "Handler",
        (_Handler,),
        {"store": store, "token": secrets.token_urlsafe(18)},
    )
    httpd = ThreadingHTTPServer((host, port), handler)
    url = f"http://{host}:{httpd.server_address[1]}/"
    print(f"rh knowledge UI — {store.path}")
    print(f"  {url}  (Ctrl-C to stop; local only, one-time token)")
    if open_browser:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return httpd.server_address[1]
