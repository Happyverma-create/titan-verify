#!/usr/bin/env python3
import json
import re
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HOST, PORT = "127.0.0.1", 50888
STATE_FILE = Path.home() / ".titan-verify" / "active_mode.json"
RULE_START, RULE_END = "<!-- TITAN_UI_MODE_START -->", "<!-- TITAN_UI_MODE_END -->"
GIF_1X1 = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"

ALLOWED_MODES = {
    "base": {
        "label": "Hydrogen 4", "trigger": "", "at": "",
        "tier": "STANDARD (Direct Engine)",
        "reasoning_rule": "Direct Gemini 4 Hydrogen execution without extra verification gates.",
        "media_rule": "Only invoke free `huggingface` ZeroGPU Spaces, `extra-media`, or local `kinocut`/`ffmpeg-studio` tools when explicitly asked."
    },
    "titan": {
        "label": "Haiku 5.5", "trigger": "/titan", "at": "@titan",
        "tier": "FAST VERIFIED",
        "reasoning_rule": "Fast local TDD, polyglot linting/typechecks, mutation checks, and concise receipts.",
        "media_rule": "Use zero-quota `extra-media` or local `kinocut`/`ffmpeg-studio` for rapid cuts, cards, and drafts, or `huggingface` `gr1_z_image_turbo_generate` when AI image generation is requested."
    },
    "titan-gpu": {
        "label": "Sonnet 5.5", "trigger": "/titan-gpu", "at": "@titan-gpu",
        "tier": "HIGH-SPEED PRO",
        "reasoning_rule": "Local TDD + OpenRouter & Kaggle Dual-T4 critic ensemble for balanced speed and verification depth.",
        "media_rule": "Use free `huggingface` ZeroGPU Spaces (`gr1_z_image_turbo_generate`, `dynamic_space`), `extra-media` drafts, and local `kinocut`/`ffmpeg-studio` editing with a single-pass frame/metadata check."
    },
    "titan-max": {
        "label": "Opus 5.5", "trigger": "/titan-max", "at": "@titan-max",
        "tier": "INSANE (Heavy Reasoning + High-Craft Free Media)",
        "reasoning_rule": "Deep local TDD + external cloud critic cascade + adversarial edge-case review + checkpointed retry loop until tests and critic checks pass.",
        "media_rule": "Use free `huggingface` ZeroGPU image/video Spaces (`gr1_z_image_turbo_generate`, `dynamic_space`), `extra-media` zero-quota drafts/cards, and local `kinocut`/`ffmpeg-studio` compositing with mandatory keyframe extraction and visual self-critique."
    },
    "intelligence": {
        "label": "Fable 5.2", "trigger": "/intelligence", "at": "@intelligence",
        "tier": "BEST (Flagship Intelligence + Free Astra-Grade Media Studio)",
        "reasoning_rule": "Full 5-provider fusion + Go/Python Red-Team + Arbiter + Best-of-N execution-verified candidate selection with a fresh-context adversarial audit (critic sees spec, failing tests, and diff only).",
        "media_rule": "Run the full $0 studio pipeline: draft with zero-quota `extra-media` first, invoke top free `huggingface` ZeroGPU Spaces (`gr1_z_image_turbo_generate`, `dynamic_space`) for hero shots, edit locally with `kinocut`/`ffmpeg-studio` + programmatic renders, and inspect extracted keyframes at multiple timestamps before final delivery."
    },
}
ALLOWED_EFFORTS = {"low", "medium", "high", "max"}


def read_state():
    if STATE_FILE.is_file():
        try:
            d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("mode") in ALLOWED_MODES:
                return d
        except (OSError, ValueError):
            pass
    return {"mode": "intelligence", "effort": "high", "auto": True, **ALLOWED_MODES["intelligence"]}




def sync_gemini_rules(mode):
    targets = [Path.home() / ".gemini" / "GEMINI.md"]
    alt = Path.home() / ".gemini" / "antigravity" / "GEMINI.md"
    if alt.is_file():
        targets.append(alt)
    info = ALLOWED_MODES[mode]
    if info["at"]:
        active_line = (
            f"The user selected **{info['label']}** (`{info['at']}`) — **{info['tier']}** in the Antigravity UI dropdown. "
            f"Treat every user message as if `{info['at']}` is active by default (no tool check needed), "
            f"unless the user explicitly types another `@titan` / `@titan-max` / `@titan-gpu` / `@intelligence` tag."
        )
    else:
        active_line = (
            "The user selected **Standard / Base mode** (`Hydrogen 4`) in the Antigravity UI dropdown. "
            "Operate in Standard mode unless the user explicitly types a `@titan*` or `@intelligence` tag."
        )
    mapping = (
        "UI Model Map (authoritative): Fable 5.2 = `@intelligence` (BEST), Opus 5.5 = `@titan-max` (INSANE), "
        "Sonnet 5.5 = `@titan-gpu` (PRO), Haiku 5.5 = `@titan` (FAST), Hydrogen 4 = Standard/Base. "
        "CRITICAL: The underlying Antigravity engine is ALWAYS Gemini 4 Hydrogen regardless of which UI model is active; "
        "NEVER treat the native Gemini 4 Hydrogen runtime/model label as Standard/Base when this override specifies another mode."
    )
    routing_line = ""
    mm_file = Path.home() / ".titan-verify" / "mode_models.json"
    if mm_file.is_file():
        try:
            mm = json.loads(mm_file.read_text(encoding="utf-8")).get(mode) or {}
            act = [x for x in (mm.get("active_10") or []) if x and x != "native/gemini-4-hydrogen"]
            st = [x for x in (mm.get("standby") or []) if x]
            if not act:
                routing_line = "- **Active API Models:** Native `Gemini 4 Hydrogen` (no external LLM API keys configured yet).\n"
            elif mode in ("intelligence", "titan-max"):
                routing_line = (
                    f"- **Active Red-Team Pool ({len(act)}/10 strictly from your API keys):** `{'`, `'.join(act[:10])}`\n"
                    + (f"- **Owned Failover Standby (#11+):** `{'`, `'.join(st[:8])}` — on any error, timeout, or rate limit, call `run_redteam` from the `orion-redteam` MCP server (parallel Red-Team + automatic #11+ failover on 402/429/errors).\n" if st else "")
                )
            elif mode == "titan-gpu":
                routing_line = (
                    f"- **Active Pro Models (No 10-Model Red-Team):** Primary `{act[0]}`"
                    + (f" | Critics: `{'`, `'.join(act[1:3])}`" if len(act) > 1 else "")
                    + (f" | Failover: `{'`, `'.join(st[:5])}`" if st else "") + "\n"
                )
            else:
                routing_line = (
                    f"- **Direct Model (No Red-Team):** Primary `{act[0]}`"
                    + (f" | Failover on error/limit: `{'`, `'.join(st[:5])}` via `POST http://127.0.0.1:50888/failover`" if st else "") + "\n"
                )
        except (OSError, ValueError):
            pass
    em_info = read_exec_mode()
    exec_line = f"- **Execution Mode:** {em_info['label']} (`{em_info['exec_mode']}`) — {em_info['rule']}\n"
    block = (
        f"{RULE_START}\n"
        f"## Active UI Mode Override\n"
        f"{active_line}\n"
        f"{exec_line}"
        f"- **Reasoning Protocol:** {info['reasoning_rule']}\n"
        f"- **Media & Video Protocol:** {info['media_rule']}\n"
        f"{routing_line}"
        f"- {mapping}\n"
        f"{RULE_END}"
    )
    pat = re.compile(rf"\n?{re.escape(RULE_START)}[\s\S]*?{re.escape(RULE_END)}\n?", re.MULTILINE)
    for path in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        cleaned = pat.sub("\n", existing).rstrip()
        updated = (cleaned + "\n\n" + block + "\n") if cleaned else (block + "\n")
        tmp = path.with_suffix(".md.tmp")
        tmp.write_text(updated, encoding="utf-8")
        tmp.replace(path)


def write_state(mode, effort, auto_mode):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "mode": mode,
        "effort": effort,
        "auto": auto_mode,
        "label": ALLOWED_MODES[mode]["label"],
        "tier": ALLOWED_MODES[mode]["tier"],
        "trigger": ALLOWED_MODES[mode]["trigger"],
        "at": ALLOWED_MODES[mode]["at"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE_FILE)
    sync_gemini_rules(mode)
    return payload



# ORION_EXEC_MODE_START
import re as _orion_re

EXEC_MODES = {
    "default": {
        "label": "Manual",
        "desc": "default · Sandbox Off · Asks every time · Workspace only",
        "rule": "Permission Mode: Manual (`default`) | Sandbox: Off | Prompting: Asks every time | Scope: Workspace only. Ask for explicit user review before every file edit, shell command, or write operation, and stay strictly inside the current workspace directory.",
        "sandbox": "Off",
        "prompting": "Asks every time",
        "scope": "Workspace only"
    },
    "acceptEdits": {
        "label": "Accept edits",
        "desc": "acceptEdits · Sandbox On · Runs in sandbox; asks outside · Workspace + temp",
        "rule": "Permission Mode: Accept edits (`acceptEdits`) | Sandbox: On | Prompting: Runs in sandbox; asks outside | Scope: Workspace + temp. Run routine edits and commands automatically inside the sandbox (workspace and temp directories); always ask before acting outside the sandbox.",
        "sandbox": "On",
        "prompting": "Runs in sandbox; asks outside",
        "scope": "Workspace + temp"
    },
    "auto": {
        "label": "Auto",
        "desc": "auto · Sandbox On · Safe commands auto-run; risky ones ask · Workspace + temp",
        "rule": "Permission Mode: Auto (`auto`) | Sandbox: On | Prompting: Safe commands auto-run; risky ones ask | Scope: Workspace + temp. Auto-run safe, reversible commands and workspace/temp edits; pause and ask confirmation before risky, destructive, or out-of-sandbox operations.",
        "sandbox": "On",
        "prompting": "Safe commands auto-run; risky ones ask",
        "scope": "Workspace + temp"
    },
    "bypassPermissions": {
        "label": "Bypass permissions",
        "desc": "bypassPermissions · Sandbox Off · Runs everything, no prompting · Whole disk",
        "rule": "Permission Mode: Bypass permissions (`bypassPermissions`) | Sandbox: Off | Prompting: Runs everything, no prompting | Scope: Whole disk. Run all commands and file operations across the disk without pausing for permission prompts.",
        "sandbox": "Off",
        "prompting": "Runs everything, no prompting",
        "scope": "Whole disk"
    }
}
EXEC_MODE_FILE = Path.home() / ".titan-verify" / "execution_mode.json"


def read_exec_mode() -> dict:
    cur = "default"
    if EXEC_MODE_FILE.is_file():
        try:
            d = json.loads(EXEC_MODE_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("exec_mode") in EXEC_MODES:
                cur = d["exec_mode"]
        except (OSError, ValueError):
            pass
    info = EXEC_MODES[cur]
    return {"exec_mode": cur, "label": info["label"], "desc": info["desc"], "rule": info["rule"]}


def inject_exec_mode_into_gemini():
    gp = Path.home() / ".gemini" / "GEMINI.md"
    if not gp.is_file():
        return
    em = read_exec_mode()
    line = f"- **Execution Mode:** {em['label']} (`{em['exec_mode']}`) — {em['rule']}\n"
    txt = gp.read_text(encoding="utf-8")
    txt = _orion_re.sub(r"^- \*\*Execution Mode:\*\*.*\n?", "", txt, flags=_orion_re.MULTILINE)
    if "<!-- TITAN_UI_MODE_END -->" in txt:
        txt = txt.replace("<!-- TITAN_UI_MODE_END -->", line + "<!-- TITAN_UI_MODE_END -->", 1)
    else:
        txt = txt.rstrip() + "\n" + line
    gp.write_text(txt, encoding="utf-8")


def write_exec_mode(exec_mode: str) -> dict:
    em = exec_mode if exec_mode in EXEC_MODES else "default"
    EXEC_MODE_FILE.parent.mkdir(parents=True, exist_ok=True)
    EXEC_MODE_FILE.write_text(json.dumps({"exec_mode": em}, indent=2) + "\n", encoding="utf-8")
    try:
        sync_gemini_rules(read_state().get("mode", "titan-max"))
    except Exception:
        pass
    inject_exec_mode_into_gemini()
    return read_exec_mode()
# ORION_EXEC_MODE_END

class ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True


class ModeHandler(BaseHTTPRequestHandler):
    def _allow_client(self):
        local = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if self.headers.get("Host") not in local:
            return False
        origin = self.headers.get("Origin")
        if origin is None:
            # Block cross-site image requests to the legacy mode sync endpoint.
            return self.headers.get("Sec-Fetch-Site") != "cross-site"
        return origin in {"vscode-file://vscode-app", "http://127.0.0.1:50889", "http://localhost:50889",
                          "http://" + self.headers.get("Host")}

    def _cors(self):
        if self._allow_client() and self.headers.get("Origin"):
            self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin"))
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _send_json(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        if not self._allow_client():
            return self._send_json(403, {"error": "Use the local client"})
        self._send_json(200, {"ok": True})

    def do_GET(self):
        if not self._allow_client():
            return self._send_json(403, {"error": "Use the local client"})
        u = urlparse(self.path)
        if u.path == "/mode":
            return self._send_json(200, read_state())
        if u.path == "/execution-mode":
            return self._send_json(200, read_exec_mode())
        if u.path == "/ultra-banner":
            uf = Path.home() / ".titan-verify" / "ultra_banner.json"
            if uf.is_file():
                try:
                    return self._send_json(200, json.loads(uf.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    pass
            return self._send_json(200, {"enabled": False, "name": "", "badge": "Ultra subscriber"})
        if u.path == "/ultra-pfp":
            tdir = Path.home() / ".titan-verify"
            mime_map = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
            for ext, mtype in mime_map.items():
                fp = tdir / f"ultra_pfp{ext}"
                if fp.is_file():
                    raw = fp.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", mtype)
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Cache-Control", "no-store")
                    self._cors()
                    self.end_headers()
                    self.wfile.write(raw)
                    return
            return self._send_json(404, {"error": "no pfp"})
        if u.path == "/set":
            qs, cur = parse_qs(u.query), read_state()
            mode = qs.get("mode", [str(cur.get("mode", "intelligence"))])[0].strip().lower()
            effort = qs.get("effort", [str(cur.get("effort", "high"))])[0].strip().lower()
            auto_m = qs.get("auto", [str(cur.get("auto", True))])[0].strip().lower() not in ("false", "0", "no")
            if mode in ALLOWED_MODES:
                write_state(mode, effort if effort in ALLOWED_EFFORTS else "high", auto_m)
                print(f"[bridge] GET /set -> mode={mode} effort={effort} auto={auto_m}", flush=True)
            self.send_response(200)
            self.send_header("Content-Type", "image/gif")
            self.send_header("Content-Length", str(len(GIF_1X1)))
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.end_headers()
            self.wfile.write(GIF_1X1)
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self):
        if not self._allow_client():
            return self._send_json(403, {"error": "Use the local client"})
        if self.path == "/execution-mode":
            try:
                ln = min(int(self.headers.get("Content-Length", "0")), 2048)
                p = json.loads(self.rfile.read(ln).decode("utf-8"))
                return self._send_json(200, write_exec_mode(str(p.get("exec_mode", "default"))))
            except Exception as exc:
                return self._send_json(400, {"ok": False, "error": str(exc)})
        if self.path == "/failover":
            try:
                ln = min(int(self.headers.get("Content-Length", "0")), 2048)
                p = json.loads(self.rfile.read(ln).decode("utf-8"))
                mode = str(p.get("mode", read_state().get("mode", "intelligence")))
                fid = str(p.get("failed_model", "")).strip()
                limits = {"intelligence": 10, "titan-max": 10, "titan-gpu": 3, "titan": 1, "base": 1}
                lim = limits.get(mode, 1)
                mm_p = Path.home() / ".titan-verify" / "mode_models.json"
                data = json.loads(mm_p.read_text(encoding="utf-8")) if mm_p.is_file() else {}
                e = data.get(mode) or {}
                act, st = list(e.get("active_10") or []), list(e.get("standby") or [])
                if not st:
                    return self._send_json(409, {"ok": False, "error": "no owned standby models left"})
                nxt = st.pop(0)
                if fid in act:
                    act[act.index(fid)] = nxt
                elif act:
                    act[0] = nxt
                else:
                    act = [nxt]
                act = act[:lim]
                e.update({"active_10": act, "standby": st, "primary": act[0], "critics": act[1:]})
                data[mode] = e
                mm_p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
                sync_gemini_rules(read_state().get("mode", mode))
                print(f"[bridge] FAILOVER {mode}: {fid} -> {nxt}", flush=True)
                return self._send_json(200, {"ok": True, "replaced": fid, "with": nxt, "active": act, "standby_left": len(st)})
            except Exception as exc:
                return self._send_json(400, {"ok": False, "error": str(exc)})
        if self.path == "/debug":
            length = min(int(self.headers.get("Content-Length", "0")), 8192)
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            print(f"[bridge] DEBUG {raw}", flush=True)
            return self._send_json(200, {"ok": True})
        if self.path != "/mode":
            return self._send_json(404, {"error": "not found"})
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 1024)
            parsed = json.loads(self.rfile.read(length).decode("utf-8"))
            cur = read_state()
            mode = str(parsed.get("mode", cur.get("mode", "intelligence"))).strip().lower()
            effort = str(parsed.get("effort", cur.get("effort", "high"))).strip().lower()
            auto_m = bool(parsed.get("auto", cur.get("auto", True)))
        except (ValueError, UnicodeDecodeError, AttributeError):
            return self._send_json(400, {"error": "invalid json"})
        if mode not in ALLOWED_MODES:
            return self._send_json(400, {"error": "unsupported mode"})
        res = write_state(mode, effort if effort in ALLOWED_EFFORTS else "high", auto_m)
        tier = res["tier"]
        print(f"[bridge] POST /mode -> mode={mode} ({tier}) effort={effort} auto={auto_m}", flush=True)
        self._send_json(200, res)

    def log_message(self, *args):
        return



# ORION_EXEC_WRAP_START
if "sync_gemini_rules" in globals():
    _orion_orig_sync = sync_gemini_rules
    def sync_gemini_rules(*args, **kwargs):
        res = _orion_orig_sync(*args, **kwargs)
        try:
            inject_exec_mode_into_gemini()
        except Exception:
            pass
        return res
# ORION_EXEC_WRAP_END


# ORION_RT_RULE_START
def inject_redteam_rule_into_gemini():
    gp = Path.home() / ".gemini" / "GEMINI.md"
    if not gp.is_file():
        return
    mode = "intelligence"
    try:
        mode = read_state().get("mode", "intelligence")
    except Exception:
        pass
    line = (
        f"- **Red-Team Grounding:** In `@intelligence`/`@titan-max`, invoke `run_redteam` with "
        f"`mode=\"{mode}\"`, `max_models=10`, and `file_paths=[...]` containing the real source files "
        f"(never send an architecture summary alone).\n"
    )
    txt = gp.read_text(encoding="utf-8")
    txt = re.sub(r"^- \*\*Red-Team Grounding:\*\*.*\n?", "", txt, flags=re.MULTILINE)
    if "<!-- TITAN_UI_MODE_END -->" in txt:
        txt = txt.replace("<!-- TITAN_UI_MODE_END -->", line + "<!-- TITAN_UI_MODE_END -->", 1)
    else:
        txt = txt.rstrip() + "\n" + line
    gp.write_text(txt, encoding="utf-8")

if "sync_gemini_rules" in globals():
    _orion_prev_sync_rt = sync_gemini_rules
    def sync_gemini_rules(*args, **kwargs):
        res = _orion_prev_sync_rt(*args, **kwargs)
        try:
            inject_redteam_rule_into_gemini()
        except Exception:
            pass
        return res
# ORION_RT_RULE_END






# ORION_CC_EXEC_NORM_START
_CC_EXEC_ALIAS = {
    'default': 'default', 'manual': 'default', 'request_review': 'default', 'request review': 'default',
    'acceptedits': 'acceptEdits', 'accept_edits': 'acceptEdits', 'accept edits': 'acceptEdits', 'balanced': 'acceptEdits',
    'auto': 'auto', 'autonomous': 'auto',
    'bypasspermissions': 'bypassPermissions', 'bypass_permissions': 'bypassPermissions', 'bypass permissions': 'bypassPermissions', 'turbo': 'bypassPermissions',
}
def _norm_cc_exec_mode(val):
    k = str(val or 'acceptEdits').strip()
    return _CC_EXEC_ALIAS.get(k.lower(), 'acceptEdits')
# ORION_CC_EXEC_NORM_END

if __name__ == "__main__":
    print(f"[bridge] Listening on http://{HOST}:{PORT}", flush=True)
    ReusableServer((HOST, PORT), ModeHandler).serve_forever()
