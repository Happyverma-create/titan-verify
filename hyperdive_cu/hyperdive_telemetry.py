#!/usr/bin/env python3
"""HyperDive V19 Local Telemetry & 1-Click Debug Copy Server (127.0.0.1:8765).
Zero external dependencies (stdlib http.server). Captures every voice transcript,
tool call, grounding tier/coords, model latency, 1s watcher snapshot, and verifier gate
so the user can inspect live performance or copy a clean debug report in one click.
"""
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time
from mccarthy_cathy_ranker import CATHY
from typing import Any, Dict, List, Optional
import urllib.parse

_SENSITIVE_KEYS = frozenset({"api_key", "authorization", "password", "token", "secret"})


def _sanitize(obj: Any, depth: int = 0) -> Any:
    if depth > 4:
        return "[omitted]"
    if isinstance(obj, dict):
        out = {}
        for k, v in list(obj.items())[:24]:
            ks = str(k)
            if any(s in ks.lower() for s in _SENSITIVE_KEYS):
                out[ks] = "***"
            elif ks in ("jpeg", "jpeg_bytes", "frame", "image"):
                continue
            else:
                out[ks] = _sanitize(v, depth + 1)
        return out
    if isinstance(obj, (list, tuple)):
        return [_sanitize(x, depth + 1) for x in list(obj)[:16]]
    if isinstance(obj, bytes):
        return f"<{len(obj)} bytes>"
    if isinstance(obj, str):
        return obj[:260]
    return obj


_DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>McCarthy V15 · Cathy Architecture · HyperDive V36.5 STRATOS Apex — Live Telemetry</title>
<style>
  :root { --bg:#0a0d14; --card:#121826; --border:#1f2a40; --txt:#e2e8f0; --mut:#94a3b8;
          --ok:#34d399; --err:#f87171; --warn:#fbbf24; --acc:#38bdf8; --pur:#a78bfa; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
         background:var(--bg); color:var(--txt); padding:18px 22px; }
  .top { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:12px; margin-bottom:16px; }
  h1 { margin:0; font-size:20px; display:flex; align-items:center; gap:10px; }
  .pill { font-size:12px; padding:3px 10px; border-radius:999px; background:#16243a; color:var(--acc); border:1px solid #264268; }
  .btns { display:flex; gap:8px; flex-wrap:wrap; }
  button { cursor:pointer; border-radius:10px; border:1px solid var(--border); padding:8px 14px;
           font-weight:600; font-size:13px; background:#182236; color:var(--txt); transition:.15s; }
  button:hover { border-color:var(--acc); background:#1d2b44; }
  button.primary { background:#0284c7; border-color:#38bdf8; color:#fff; }
  button.primary:hover { background:#0369a1; }
  button.copied { background:#059669; border-color:#34d399; color:#fff; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:12px; margin-bottom:16px; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:14px; padding:13px 15px; }
  .card h3 { margin:0 0 6px; font-size:11.5px; text-transform:uppercase; letter-spacing:.06em; color:var(--mut); }
  .val { font-size:15px; font-weight:700; word-break:break-word; }
  .sub { font-size:12px; color:var(--mut); margin-top:4px; line-height:1.4; }
  table { width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--border);
          border-radius:14px; overflow:hidden; font-size:12.5px; }
  th, td { text-align:left; padding:8px 10px; border-bottom:1px solid #1b2436; vertical-align:top; }
  th { background:#0f1522; color:var(--mut); font-size:11px; text-transform:uppercase; letter-spacing:.05em; }
  .tag { display:inline-block; padding:2px 7px; border-radius:6px; font-weight:700; font-size:11px; }
  .t-tool { background:#0f2942; color:#38bdf8; }
  .t-model { background:#271b45; color:#c4b5fd; }
  .t-user { background:#0d332a; color:#34d399; }
  .t-ai { background:#2b1f3b; color:#e9d5ff; }
  .t-watcher { background:#1e293b; color:#cbd5e1; }
  .t-verify { background:#3b260b; color:#fbbf24; }
  .ok { color:var(--ok); font-weight:700; }
  .err { color:var(--err); font-weight:700; }
  .slow { color:var(--warn); font-weight:700; }
  pre { background:#070a10; border:1px solid var(--border); border-radius:12px; padding:12px;
        font-size:12px; overflow:auto; max-height:360px; white-space:pre-wrap; color:#cbd5e1; }
  details { margin-top:16px; }
  summary { cursor:pointer; color:var(--acc); font-weight:600; font-size:13px; margin-bottom:8px; }
</style>
</head>
<body>
  <div class="top">
    <h1>McCarthy V15 · Cathy Architecture · HyperDive V36.5 STRATOS Apex <span class="pill" id="statusPill">LIVE</span></h1>
    <div class="btns">
      <button class="primary" id="copyBtn" onclick="copyReport()">Copy Full Debug Report for Gemini</button>
      <button onclick="togglePause()" id="pauseBtn">Pause Auto-Refresh</button>
      <button onclick="toggleStream()" id="streamBtn">Show 30Hz Live Screen</button>
      <button onclick="clearEvents()">Clear Log</button>
    </div>
  </div>

  <div id="streamWrap" style="display:none;margin-bottom:14px;background:#121826;border:1px solid #1f2a40;border-radius:14px;padding:10px">
    <img id="streamImg" alt="30Hz Live Screen Stream" style="width:100%;max-height:360px;object-fit:contain;border-radius:10px;background:#05070b" />
  </div>
  <div class="grid">
    <div class="card">
      <h3>30Hz (33ms) OmniGuide Watcher</h3>
      <div class="val" id="wWin">—</div>
      <div class="sub" id="wMeta">Waiting for watcher tick...</div>
    </div>
    <div class="card">
      <h3>Live AI Screen Observer</h3>
      <div class="val" id="wAiPage">—</div>
      <div class="sub" id="wAiMeta">No landmarks yet</div>
    </div>
    <div class="card">
      <h3>Router Health &amp; Latency</h3>
      <div class="val" id="rLast">—</div>
      <div class="sub" id="rMeta">—</div>
    </div>
    <div class="card">
      <h3>Session Stats</h3>
      <div class="val" id="sStats">0 events</div>
      <div class="sub" id="sSub">—</div>
    </div>
  </div>

  <table>
    <thead><tr><th style="width:92px">Time</th><th style="width:86px">Type</th><th style="width:74px">Status</th><th style="width:76px">Latency</th><th>Details</th></tr></thead>
    <tbody id="rows"><tr><td colspan="5" style="color:#94a3b8">Waiting for events...</td></tr></tbody>
  </table>

  <details>
    <summary>Raw Copy-Paste Report Preview (/report)</summary>
    <pre id="rawReport">Loading...</pre>
  </details>

<script>
let paused = false;
function esc(s){return String(s??'').replace(/[&<>]/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[m]));}
function fmtRow(e){
  const kind = e.kind || 'event';
  const cls = kind.startsWith('tool') ? 't-tool' : kind.startsWith('model') ? 't-model' :
              kind.startsWith('user') ? 't-user' : kind.startsWith('ai') ? 't-ai' :
              kind.startsWith('verify') ? 't-verify' : 't-watcher';
  const ok = e.ok;
  const st = ok === true ? '<span class="ok">OK</span>' : ok === false ? '<span class="err">FAIL</span>' : '<span style="color:#94a3b8">INFO</span>';
  const ms = e.ms != null ? Number(e.ms) : null;
  const msHtml = ms == null ? '—' : `<span class="${ms>2500?'slow':''}">${ms.toFixed(0)}ms</span>`;
  let det = '';
  if (e.tool) det += `<b>${esc(e.tool)}</b> `;
  if (e.model) det += `<b>${esc(e.model)}</b> `;
  if (e.tier) det += `[${esc(e.tier)}] `;
  if (e.pos) det += `@${esc(e.pos)} `;
  if (e.text) det += esc(e.text) + ' ';
  if (e.summary) det += esc(e.summary) + ' ';
  if (e.reason) det += esc(e.reason) + ' ';
  if (e.error) det += `<span class="err">${esc(e.error)}</span> `;
  if (e.window) det += `<span style="color:#94a3b8">(${esc(e.window)})</span>`;
  return `<tr><td>${esc(e.clock||'')}</td><td><span class="tag ${cls}">${esc(kind)}</span></td><td>${st}</td><td>${msHtml}</td><td>${det||'—'}</td></tr>`;
}
async function refresh(){
  if (paused) return;
  try {
    const [stRes, rpRes] = await Promise.all([fetch('/api/state'), fetch('/report?n=90')]);
    const st = await stRes.json();
    const rp = await rpRes.text();
    const c=st.cathy;
    let board=document.getElementById('cathyBoard');
    if(!board){
      board=document.createElement('pre');board.id='cathyBoard';
      board.style.cssText='white-space:pre-wrap;overflow-wrap:anywhere;margin:12px;padding:14px;border:1px solid #374151;border-radius:12px;color:#99f6e4';
      document.body.prepend(board);
    }
    board.textContent=['McCarthy V15 · Cathy Architecture   '+c.lane+' / '+c.thinking+'   '+c.provider+' / '+c.model+'   '+c.failures+' recent failures',
      ...c.ranking.filter(x=>x.slot).map(x=>x.slot+'   '+x.score.toFixed(3)+' CAS   '+x.provider+' / '+x.model+'   p95 '+(x.p95_ms??'—')+' ms')].join('\n');
    const w = st.watcher || {};
    document.getElementById('wWin').textContent = w.window || 'Idle';
    document.getElementById('wMeta').textContent = `Stream: ${w.stream_fps??0}Hz (33ms) | AT-SPI2: ${w.controls_count??0} | OCR: ${w.ocr_words_count??0} (${w.tick_ms??0}ms) | Frames: ${w.ticks??0}`;
    document.getElementById('wAiPage').textContent = w.ai_page || 'Local-only (idle)';
    const lms = (w.ai_landmarks||[]).slice(0,5).map(l=>`${l.label}@(${l.x},${l.y})`).join(', ');
    document.getElementById('wAiMeta').textContent = lms ? `${w.ai_model||''} (${w.ai_ms||0}ms): ${lms}` : 'Activates automatically on screen change during Live/Autopilot';
    const r = st.router || {};
    document.getElementById('rLast').textContent = r.last_model || 'Ready';
    document.getElementById('rMeta').textContent = `Last: ${r.last_ms||0}ms | Cooling: ${(r.cooling||[]).join(', ')||'none'}`;
    document.getElementById('sStats').textContent = `${st.event_count||0} events (${st.error_count||0} fails)`;
    document.getElementById('sSub').textContent = `Uptime: ${st.uptime_s||0}s | Endpoint: ${location.origin}/report`;
    const evs = (st.events||[]).slice().reverse().slice(0, 120);
    document.getElementById('rows').innerHTML = evs.length ? evs.map(fmtRow).join('') : '<tr><td colspan="5" style="color:#94a3b8">No events yet.</td></tr>';
    document.getElementById('rawReport').textContent = rp;
    document.getElementById('statusPill').textContent = 'LIVE · ' + (st.server_url || location.origin);
  } catch(e) {
    document.getElementById('statusPill').textContent = 'DISCONNECTED';
  }
}
async function copyReport(){
  const txt = await (await fetch('/report?n=100')).text();
  try { await navigator.clipboard.writeText(txt); }
  catch {
    const ta = document.createElement('textarea'); ta.value = txt; document.body.appendChild(ta);
    ta.select(); document.execCommand('copy'); ta.remove();
  }
  const b = document.getElementById('copyBtn');
  b.classList.add('copied'); b.textContent = 'Copied Report! Paste in Gemini';
  setTimeout(()=>{ b.classList.remove('copied'); b.textContent = 'Copy Full Debug Report for Gemini'; }, 2200);
}
function togglePause(){
  paused = !paused;
  document.getElementById('pauseBtn').textContent = paused ? 'Resume Auto-Refresh' : 'Pause Auto-Refresh';
}
let streaming = false;
function toggleStream(){
  streaming = !streaming;
  const w = document.getElementById("streamWrap");
  const img = document.getElementById("streamImg");
  w.style.display = streaming ? "block" : "none";
  img.src = streaming ? ("/stream.mjpg?t=" + Date.now()) : "";
  document.getElementById("streamBtn").textContent = streaming ? "Hide 30Hz Live Screen" : "Show 30Hz Live Screen";
}
async function clearEvents(){
  await fetch('/api/clear', {method:'POST'});
  refresh();
}
refresh();
setInterval(refresh, 1500);
</script>
</body>
</html>
"""


class TelemetryHub:
    def __init__(self, maxlen: int = 400):
        self._lock = threading.RLock()
        self._events: deque = deque(maxlen=maxlen)
        self._seq: int = 0
        self._started_at: float = time.monotonic()
        self._watcher: Dict[str, Any] = {}
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.url: str = ""
        self._last_dump_ts: float = 0.0

    def record(self, kind: str, **fields: Any) -> Dict[str, Any]:
        with self._lock:
            self._seq += 1
            entry = {
                "seq": self._seq,
                "ts": round(time.time(), 3),
                "clock": time.strftime("%H:%M:%S"),
                "kind": str(kind),
            }
            clean_fields = _sanitize({k: v for k, v in fields.items() if v is not None and v != ""})
            entry.update(clean_fields)
            self._events.append(entry)
            now = time.monotonic()
            if self.url and (now - self._last_dump_ts) > 1.5:
                self._last_dump_ts = now
                try:
                    (Path.home() / ".hyperdive" / "hyperdive_report.txt").write_text(self.format_report(limit=100), encoding="utf-8")
                except OSError:
                    pass
            return entry

    def set_watcher_snapshot(self, snap: Dict[str, Any]) -> None:
        with self._lock:
            self._watcher = _sanitize(snap)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()

    def _router_summary(self) -> Dict[str, Any]:
        try:
            import hyperdive_router as hr
            r = hr.ROUTER
            now = time.monotonic()
            with r._lock:
                cooling = [f"{k}({int(v - now)}s)" for k, v in r._cooldown_until.items() if v > now]
                last_m = r.last_model_used
                last_ms = r.last_latency_ms
            return {
                "last_model": last_m,
                "last_ms": last_ms,
                "fast_cascade": [f"{p}:{m}" for p, m in r.get_cascade("LOW")],
                "deep_cascade": [f"{p}:{m}" for p, m in r.get_cascade("HIGH")],
                "cooling": cooling,
            }
        except Exception:
            return {}

    def snapshot(self, limit: int = 120) -> Dict[str, Any]:
        with self._lock:
            evs = list(self._events)[-max(1, min(400, limit)):]
            err_cnt = sum(1 for e in self._events if e.get("ok") is False)
            total = len(self._events)
            watcher = dict(self._watcher)
        return {
            "version": "V36.5 STRATOS Apex (Concurrent Pipeline + Native C/Rust + Silent Cloud HUD)",
            "server_url": self.url,
            "uptime_s": round(time.monotonic() - self._started_at, 1),
            "event_count": total,
            "error_count": err_cnt,
            "watcher": watcher,
            "router": self._router_summary(),
            "cathy": CATHY.snapshot(),
            "events": evs,
        }

    def format_report(self, limit: int = 80) -> str:
        st = self.snapshot(limit=limit)
        w = st.get("watcher") or {}
        r = st.get("router") or {}
        lines = [
            f"=== HyperDive {st['version']} Telemetry Report ({time.strftime('%Y-%m-%d %H:%M:%S')}) ===",
            f"Server: {st['server_url'] or 'not-started'} | Uptime: {st['uptime_s']}s | Events: {st['event_count']} (fails: {st['error_count']})",
            f"McCarthy V15 · Cathy Architecture | {st['cathy']['lane']} / {st['cathy']['thinking']} | {st['cathy']['provider']} | recent failures {st['cathy']['failures']}",
            CATHY.export("markdown"),
            "Recent routes " + json.dumps(st["cathy"]["history"][-5:]),
            f"Router Last: {r.get('last_model') or 'none'} ({r.get('last_ms', 0)}ms) | Cooling: {', '.join(r.get('cooling') or []) or 'none'}",
            f"FAST Cascade: {r.get('fast_cascade', [])}",
            f"DEEP Cascade: {r.get('deep_cascade', [])}",
            f"30Hz Watcher ({w.get('stream_fps', 0)}fps): win={w.get('window', '?')!r} | AT-SPI2={w.get('controls_count', 0)} | OCR={w.get('ocr_words_count', 0)} | tick={w.get('tick_ms', 0)}ms | ai_page={w.get('ai_page', '')!r} ({w.get('ai_model', '')} {w.get('ai_ms', 0)}ms)",
        ]
        lms = w.get("ai_landmarks") or []
        if lms:
            lines.append("Watcher AI Landmarks: " + ", ".join(f"{x.get('label')}@({x.get('x')},{x.get('y')})" for x in lms[:10]))
        lines.append("\n--- Event Trace (oldest -> newest) ---")
        for e in st["events"]:
            bits = [f"[{e.get('clock', '')}]", str(e.get("kind", "")).upper()]
            if e.get("tool"):
                bits.append(str(e["tool"]))
            if e.get("model"):
                bits.append(str(e["model"]))
            if "ok" in e:
                bits.append("OK" if e["ok"] else "FAIL")
            if e.get("ms") is not None:
                bits.append(f"{float(e['ms']):.0f}ms")
            if e.get("tier"):
                bits.append(f"tier={e['tier']}")
            if e.get("pos"):
                bits.append(f"pos={e['pos']}")
            if e.get("text"):
                bits.append(f"text={e['text']!r}")
            if e.get("summary"):
                bits.append(f"summary={e['summary']!r}")
            if e.get("reason"):
                bits.append(f"reason={e['reason']!r}")
            if e.get("error"):
                bits.append(f"ERR={e['error']!r}")
            if e.get("window"):
                bits.append(f"win={e['window']!r}")
            lines.append(" ".join(bits))
        return "\n".join(lines) + "\n"

    def start_server(self, host: str = "127.0.0.1", port: int = 8765) -> str:
        if host != "127.0.0.1":
            raise ValueError("HyperDive telemetry requires IPv4 loopback")
        if host not in ("localhost","127.0.0.1"):
            raise ValueError("Telemetry must use loopback")
        with self._lock:
            if self._server is not None and self.url:
                return self.url
            hub = self

            class _Handler(BaseHTTPRequestHandler):
                def log_message(self, format, *args):
                    return

                def _send(self, code: int, body: bytes, ctype: str):
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)

                def _allowed(self):
                    host=self.headers.get("Host","")
                    origin=self.headers.get("Origin")
                    return host in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"} and (
                        origin is None or origin=="http://"+host) and self.headers.get("Sec-Fetch-Site")!="cross-site"

                def do_GET(self):
                    if not self._allowed(): return self._send(403,b"Forbidden","text/plain")
                    parsed = urllib.parse.urlsplit(self.path)
                    qs = urllib.parse.parse_qs(parsed.query)
                    n = 80
                    if "n" in qs:
                        try:
                            n = max(1, min(400, int(qs["n"][0])))
                        except ValueError:
                            pass
                    if parsed.path in ("/", "/index.html"):
                        self._send(200, _DASHBOARD_HTML.encode("utf-8"), "text/html; charset=utf-8")
                    elif parsed.path in ("/report", "/copy", "/txt"):
                        self._send(200, hub.format_report(limit=n).encode("utf-8"), "text/plain; charset=utf-8")
                    elif parsed.path == "/api/cathy":
                        self._send(200,CATHY.export().encode(),"application/json")
                    elif parsed.path == "/api/state":
                        self._send(200, json.dumps(hub.snapshot(limit=n), default=str).encode("utf-8"), "application/json")
                    elif parsed.path == "/frame.jpg":
                        jpg = b""
                        try:
                            import hyperdive_watcher as hw
                            jpg = hw.LIVE_WATCHER.latest_jpeg()
                        except Exception:
                            jpg = b""
                        if jpg:
                            self._send(200, jpg, "image/jpeg")
                        else:
                            self._send(204, b"", "image/jpeg")
                    elif parsed.path == "/stream.mjpg":
                        try:
                            import hyperdive_watcher as hw
                            self.send_response(200)
                            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                            self.send_header("Cache-Control", "no-store")
                            self.end_headers()
                            while True:
                                jpg = hw.LIVE_WATCHER.wait_next_frame(timeout_s=0.06)
                                if not jpg:
                                    jpg = hw.LIVE_WATCHER.latest_jpeg()
                                if jpg:
                                    hdr = (
                                        b"--frame\r\nContent-Type: image/jpeg\r\n"
                                        + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                                    )
                                    self.wfile.write(hdr + jpg + b"\r\n")
                                    self.wfile.flush()
                                time.sleep(0.033)
                        except (BrokenPipeError, ConnectionResetError, OSError):
                            return
                        except Exception:
                            return
                    else:
                        self._send(404, b"Not Found", "text/plain; charset=utf-8")

                def do_POST(self):
                    if not self._allowed(): return self._send(403,b"Forbidden","text/plain")
                    parsed = urllib.parse.urlsplit(self.path)
                    if parsed.path == "/api/clear":
                        hub.clear()
                        self._send(200, b'{"ok":true}', "application/json")
                    else:
                        self._send(404, b'{"ok":false}', "application/json")

            class _ReusableServer(ThreadingHTTPServer):
                allow_reuse_address = True
                daemon_threads = True

            last_err = None
            for p in range(port, port + 12):
                try:
                    srv = _ReusableServer((host, p), _Handler)
                    self._server = srv
                    self.url = f"http://{host}:{p}"
                    self._thread = threading.Thread(target=srv.serve_forever, name="hyperdive-telemetry", daemon=True)
                    self._thread.start()
                    return self.url
                except OSError as exc:
                    last_err = exc
                    continue
            raise RuntimeError(f"Could not bind telemetry server on {host}:{port}..{port+11}: {last_err}")

    def stop_server(self) -> None:
        with self._lock:
            srv, self._server = self._server, None
            self.url = ""
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass


TELEMETRY = TelemetryHub()
