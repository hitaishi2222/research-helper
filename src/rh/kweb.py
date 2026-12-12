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
from urllib.parse import parse_qs, urlparse

from . import knowledge

KINDS = knowledge.KINDS
MAX_BODY = 64 * 1024
_LOCAL_HOST = re.compile(r"^(localhost|127\.\d+\.\d+\.\d+|\[::1\])(:\d+)?$", re.I)

INDEX = """<!doctype html>
<meta charset="utf-8">
<title>rh knowledge</title>
<style>
 :root { --ink:#1b1b1b; --dim:#6b6b6b; --line:#d9d9d9; --bg:#fbfbf8; --accent:#0b6b5b; }
 * { box-sizing:border-box }
 body { margin:0 auto; max-width:1240px; font:17px/1.55 ui-sans-serif,system-ui,sans-serif; color:var(--ink); background:var(--bg) }
 header { padding:18px 24px; border-bottom:1px solid var(--line); display:flex; gap:12px; align-items:baseline; flex-wrap:wrap }
 h1 { font-size:21px; margin:0; font-weight:650 }
 .dim { color:var(--dim); font-size:15px }
 main { padding:20px 24px }
 .bar { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin-bottom:14px }
 button, select, input, textarea { font:inherit; padding:8px 11px; border:1px solid var(--line); border-radius:6px; background:#fff; color:inherit }
 button { cursor:pointer }
 button.primary { background:var(--accent); border-color:var(--accent); color:#fff }
 button.danger { color:#9b1c1c }
 .tabs button[aria-selected="true"] { background:var(--ink); border-color:var(--ink); color:#fff }
 table { border-collapse:collapse; width:100% }
 th, td { text-align:left; padding:11px 8px; border-bottom:1px solid var(--line); vertical-align:top }
 th { font-size:13.5px; text-transform:uppercase; letter-spacing:.05em; color:var(--dim); font-weight:600 }
 td.actions { white-space:nowrap; text-align:right }
 td.actions .grid { display:inline-grid; grid-template-columns:1fr 1fr; gap:6px }
 td.actions .grid button { text-align:center }
 code { font-size:15px; background:#f0f0ec; padding:1px 5px; border-radius:4px }
 .row { display:grid; grid-template-columns:130px 1fr; gap:8px; align-items:start; margin-bottom:8px }
 .row label { padding-top:7px; color:var(--dim); font-size:15px }
 .row input, .row textarea { width:100% }
 textarea { min-height:84px; resize:vertical }
 dialog { border:1px solid var(--line); border-radius:10px; padding:22px; width:min(760px,94vw) }
 dialog::backdrop { background:#0003 }
 .tag { font-size:13px; color:var(--dim); border:1px solid var(--line); border-radius:10px; padding:0 7px; margin-left:5px }
 .retired { opacity:.55 }
 pre { white-space:pre-wrap; margin:0; font:15px/1.5 ui-monospace,monospace }
 ol { margin:3px 0; padding-left:20px; font-size:15px }
 #peek { width:min(820px,94vw) }
 #peek h2 { font-size:21px; margin:0 0 6px }
 #peek h3 { font-size:14px; margin:18px 0 4px; text-transform:uppercase; letter-spacing:.05em; color:var(--dim); font-weight:600 }
 #peek .prose { white-space:pre-wrap; margin:8px 0; font-size:16.5px; line-height:1.6 }
 #peek .meta { display:grid; grid-template-columns:120px 1fr; gap:5px 14px; margin-top:18px; padding-top:12px; border-top:1px solid var(--line); font-size:14.5px }
 #peek .meta .k { color:var(--dim) }
</style>
<header>
 <h1>rh knowledge</h1>
 <span class="dim" id="db">:memory:</span>
</header>
<main>
 <div class="bar">
  <div class="tabs" id="tabs"></div>
  <input id="topic" placeholder="topic (blank = all)">
  <input id="q" placeholder="search…">
  <label class="dim"><input type="checkbox" id="retired"> retired</label>
  <span style="flex:1"></span>
  <button class="primary" id="new">+ New</button>
 </div>
 <table>
  <thead><tr><th style="width:52px">id</th><th style="width:130px">topic</th><th>problem / title</th><th style="width:180px"></th></tr></thead>
  <tbody id="rows"><tr><td colspan="4" class="dim">loading…</td></tr></tbody>
 </table>
</main>

<dialog id="form">
 <form method="dialog" id="fields"></form>
</dialog>

<dialog id="peek">
 <div id="peekBody"></div>
 <div style="margin-top:18px; text-align:right"><button onclick="this.closest('dialog').close()">close</button></div>
</dialog>

<script>
const TOKEN = "%%TOKEN%%";
const STATE = { kind: "mistake", editing: null };

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.headers["X-RH-Token"] = TOKEN;
    init.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, init);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function tabs() {
  $("tabs").innerHTML = ["mistake", "learning", "instruction", "map"].map((k) =>
    `<button data-kind="${k}" aria-selected="${k === STATE.kind}">${k}s</button>`).join(" ");
  for (const b of $("tabs").querySelectorAll("button"))
    b.onclick = () => { STATE.kind = b.dataset.kind; tabs(); load(); };
}

function body(e) {
  if (e.kind === "map") {
    const steps = e.steps.length ? `<ol>${e.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>` : `<span class="dim">open — no steps yet</span>`;
    const vars = e.variations.length ? e.variations.map((v) => `<div class="dim">if ${esc(v.when)} → ${esc(v.then)}</div>`).join("") : "";
    return `<b>${esc(e.problem)}</b>${e.approach ? ` <span class="tag">${esc(e.approach)}</span>` : ""}${steps}${vars}`;
  }
  return `<b>${esc(e.title)}</b>${e.fix ? ` <span class="tag">fix: ${esc(e.fix)}</span>` : ""}<div class="dim">${esc(e.detail)}</div>`;
}

async function load() {
  const params = new URLSearchParams({ kind: STATE.kind });
  const topic = $("topic").value.trim(); if (topic) params.set("topic", topic);
  const q = $("q").value.trim();
  const rows = q
    ? (await api("/api/search?" + new URLSearchParams({ q, kind: STATE.kind, topic }))).entries
    : (await api("/api/entries?" + params + ($("retired").checked ? "&retired=1" : ""))).entries;
  $("rows").innerHTML = rows.length ? rows.map((e) => `
    <tr class="${e.state === "retired" ? "retired" : ""}">
      <td><code>${e.id}</code></td>
      <td>${esc(e.topic)}</td>
      <td>${body(e)}${e.state === "retired" ? ` <span class="tag">retired: ${esc(e.retire_reason)}</span>` : ""}</td>
      <td class="actions"><div class="grid">
        <button data-view="${e.id}">view</button>
        <button data-edit="${e.id}">edit</button>
        <button data-retire="${e.id}">retire</button>
        <button class="danger" data-del="${e.id}">delete</button>
      </div></td>
    </tr>`).join("") : `<tr><td colspan="4" class="dim">nothing here yet</td></tr>`;
  for (const b of $("rows").querySelectorAll("button")) {
    const rowId = b.dataset.view || b.dataset.edit || b.dataset.retire || b.dataset.del;
    const e = rows.find((r) => String(r.id) === rowId);
    if (b.dataset.view) b.onclick = () => peek(e);
    if (b.dataset.edit) b.onclick = () => edit(e);
    if (b.dataset.retire) b.onclick = () => retire(e);
    if (b.dataset.del) b.onclick = () => remove(e);
  }
}

function line(k, v) {
  return v ? `<div class="k">${k}</div><div>${v}</div>` : "";
}

async function peek(e) {
  const data = await api(`/api/entries/${STATE.kind}/${e.id}`);
  const x = data.entry, links = data.links || {};
  let html = `<h2>${esc(x.kind === "map" ? x.problem : x.title)}</h2>
    <div><span class="tag">${x.kind} #${x.id}</span> <span class="tag">${esc(x.topic)}</span>${x.state === "retired" ? ' <span class="tag">retired</span>' : ""}</div>`;
  if (x.kind === "map") {
    if (x.approach) html += `<div class="prose">approach: ${esc(x.approach)}</div>`;
    html += x.steps.length
      ? `<h3>Steps</h3><ol>${x.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>`
      : '<p class="dim">open — no steps recorded yet</p>';
    if (x.variations.length)
      html += `<h3>Variations</h3>` + x.variations.map((v) => `<div class="prose">if ${esc(v.when)} → ${esc(v.then)}</div>`).join("");
  } else {
    html += `<div class="prose">${esc(x.detail)}</div>`;
    if (x.fix) html += `<h3>Fix</h3><div class="prose">${esc(x.fix)}</div>`;
  }
  for (const [label, items] of Object.entries(links))
    if (items && items.length)
      html += `<h3>${esc(label.replace("_", " "))}</h3>` + items.map((l) =>
        `<div class="prose">${esc(l.kind === "map" ? l.problem : l.title)} <span class="dim">· ${esc(l.topic)}</span></div>`).join("");
  html += `<div class="meta">
    ${line("tags", (x.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join(" "))}
    ${line("from", esc(x.origin))}
    ${x.state === "retired" ? line("retired", esc(x.retire_reason)) : ""}
    ${x.superseded_by ? line("superseded by", esc(x.superseded_by)) : ""}
    ${line("recorded", esc(x.created_at))}
    ${line("updated", esc(x.updated_at))}
  </div>`;
  $("peekBody").innerHTML = html;
  $("peek").showModal();
}

async function retire(e) {
  const reason = prompt(`Retire ${STATE.kind} #${e.id} — why?`, "");
  if (!reason) return;
  await api(`/api/entries/${STATE.kind}/${e.id}/retire`, { method: "POST", body: { reason } });
  load();
}

async function remove(e) {
  if (!confirm(`Delete ${STATE.kind} #${e.id} for good? Retire keeps the record; delete does not.`)) return;
  await api(`/api/entries/${STATE.kind}/${e.id}`, { method: "DELETE" });
  load();
}

function fields(e) {
  const isMap = STATE.kind === "map";
  const v = (k) => esc(e?.[k] ?? "");
  return `
    <div class="row"><label>topic</label><input name="topic" required value="${v("topic")}" placeholder="photonics"></div>
    ${isMap
      ? `<div class="row"><label>problem</label><input name="problem" required value="${v("problem")}" placeholder="one clean statement"></div>
         <div class="row"><label>approach</label><input name="approach" value="${v("approach")}" placeholder="optional label for this way"></div>
         <div class="row"><label>steps</label><textarea name="steps" placeholder="one step per line">${esc((e?.steps || []).join("\\n"))}</textarea></div>
         <div class="row"><label>variations</label><textarea name="variations" placeholder="if this happens => take this path (one per line)">${esc((e?.variations || []).map((v) => `${v.when} => ${v.then}`).join("\\n"))}</textarea></div>`
      : `<div class="row"><label>title</label><input name="title" required value="${v("title")}" placeholder="one short line"></div>
         <div class="row"><label>detail</label><textarea name="detail" required>${v("detail")}</textarea></div>
         ${STATE.kind === "mistake" ? `<div class="row"><label>fix</label><input name="fix" value="${v("fix")}" placeholder="what to do instead"></div>` : ""}`}
    <div class="row"><label>tags</label><input name="tags" value="${esc((e?.tags || []).join(", "))}" placeholder="comma separated"></div>
    <div class="row"><label>from</label><input name="origin" value="${v("origin")}" placeholder="agent or project"></div>
    <div class="row"><label></label><div><button value="cancel">cancel</button> <button class="primary" id="save">save</button></div></div>`;
}

function edit(e) {
  STATE.editing = STATE.kind === "map" ? null : e;
  $("fields").innerHTML = fields(e);
  $("fields").onsubmit = (ev) => { ev.preventDefault(); save(e); };
  $("save").onclick = (ev) => { ev.preventDefault(); save(e); };
  $("form").showModal();
}

function blank() {
  $("fields").innerHTML = fields(null);
  $("fields").onsubmit = (ev) => { ev.preventDefault(); save(null); };
  $("save").onclick = (ev) => { ev.preventDefault(); save(null); };
  $("form").showModal();
}

async function save(e) {
  const data = Object.fromEntries(new FormData($("fields")).entries());
  if (data.tags) data.tags = data.tags.split(",").map((t) => t.trim()).filter(Boolean);
  if (STATE.kind === "map") {
    data.steps = (data.steps || "").split("\\n").map((s) => s.trim()).filter(Boolean);
    data.variations = (data.variations || "").split("\\n").map((line) => line.trim()).filter(Boolean)
      .map((line) => { const [w, ...t] = line.split("=>"); return { when: (w || "").trim(), then: t.join("=>").trim() }; });
  }
  data.kind = STATE.kind;
  if (e) await api(`/api/entries/${STATE.kind}/${e.id}`, { method: "PUT", body: data });
  else await api("/api/entries", { method: "POST", body: data });
  $("form").close();
  load();
}

$("new").onclick = blank;
$("topic").onchange = load;
$("retired").onchange = load;
let timer;
$("q").oninput = () => { clearTimeout(timer); timer = setTimeout(load, 180); };
tabs();
load();
api("/api/topics").then((d) => { $("db").textContent = d.db; }).catch(() => {});
</script>
"""


def _query(path: str) -> tuple[str, dict]:
    parts = urlparse(path)
    return parts.path.rstrip("/") or "/", parse_qs(parts.query)


def handle(store: knowledge.KnowledgeStore, method: str, path: str, body: dict) -> tuple[int, dict]:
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
                    str(body.get("topic") or ""), str(body.get("problem") or ""),
                    approach=str(body.get("approach") or ""),
                    steps=[str(s) for s in body.get("steps") or []],
                    tags=list(body.get("tags") or []),
                    origin=str(body.get("origin") or ""),
                )
            else:
                result = store.add_entry(
                    kind, str(body.get("topic") or ""), str(body.get("title") or ""),
                    str(body.get("detail") or ""),
                    fix=str(body.get("fix") or ""),
                    tags=list(body.get("tags") or []),
                    origin=str(body.get("origin") or ""),
                )
            return 201, result
        match = re.fullmatch(r"/api/entries/([a-z]+)/(\d+)(/retire)?", route)
        if match:
            kind, ident, retire = match.group(1), int(match.group(2)), bool(match.group(3))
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
                    "tags": list(body["tags"]) if body.get("tags") is not None else None,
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
                        store.set_steps(ident, [str(s) for s in body.get("steps") or []])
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
    store: knowledge.KnowledgeStore = None  # type: ignore[assignment]
    token = ""

    def log_message(self, fmt, *args):  # quiet: a UI, not a server log
        pass

    def _send(self, status: int, payload: dict, content_type="application/json"):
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
