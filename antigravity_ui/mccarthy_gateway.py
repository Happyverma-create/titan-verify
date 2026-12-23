"""Cathy bridge endpoints for the existing Setup Studio. Only this process reads chat credentials."""

from __future__ import annotations

import base64
import hmac
import http.client
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from orion_http import open_http

MAX_BODY = 12 * 1024 * 1024
IDENT = re.compile(r"[\w./:@+-]{1,180}")
VISION = re.compile(
    r"gemini|gpt-4o|gpt-4\.1|gpt-[56]|claude-3|claude-(sonnet|opus|haiku)|vision|pixtral|[-_]vl|llava|omni", re.I
)
GATE = threading.BoundedSemaphore(6)


def bridge_token(folder: Path) -> str:
    path = folder / "cathy.token"
    folder.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        try:
            fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(36))
        except FileExistsError:
            pass
    if path.is_symlink():
        raise ValueError("Invalid bridge token path")
    if os.name != "nt":
        path.chmod(0o600)
    token = path.read_text().strip()
    if len(token) < 32:
        raise ValueError("Invalid bridge token")
    return token


def authorized(headers, token):
    return bool(
        token
        and not headers.get("Origin")
        and hmac.compare_digest(str(headers.get("X-Cathy-Token", "")).encode(), token.encode())
    )



def _find_cli_bin(name: str) -> str:
    hit = shutil.which(name)
    if hit:
        return hit
    home = Path.home()
    cands = [
        home / ".npm-global" / "bin" / name,
        home / ".local" / "bin" / name,
        Path("/usr/local/bin") / name,
        Path("/usr/bin") / name,
    ]
    if os.name == "nt":
        appdata = Path(os.environ.get("APPDATA", str(home / "AppData" / "Roaming")))
        cands.extend([appdata / "npm" / f"{name}.cmd", appdata / "npm" / f"{name}.exe"])
    for c in cands:
        if c.is_file():
            return str(c)
    return ""


def probe_cli_oauth(pid: str) -> tuple[bool, str, str]:
    """Return (ready, bin_path, message) for local OAuth subscription CLI providers."""
    home = Path.home()
    if pid == "chatgpt_codex":
        cbin = _find_cli_bin("codex")
        auth = home / ".codex" / "auth.json"
        if not cbin:
            return False, "", "Codex CLI not found. Install: npm i -g @openai/codex && codex login"
        if not auth.is_file():
            return False, cbin, "ChatGPT plan not signed in. Run `codex login` in terminal."
        try:
            data = json.loads(auth.read_text(encoding="utf-8", errors="ignore"))
            toks = data.get("tokens") or {}
            if toks.get("access_token") or toks.get("refresh_token") or data.get("OPENAI_API_KEY"):
                return True, cbin, f"ChatGPT Plan OAuth verified ({cbin})"
        except Exception:
            pass
        return False, cbin, "~/.codex/auth.json has no active OAuth tokens. Re-run `codex login`."
    if pid == "gemini_plan_cli":
        gbin = _find_cli_bin("gemini")
        oauth = home / ".gemini" / "oauth_creds.json"
        accts = home / ".gemini" / "google_accounts.json"
        if not gbin:
            return False, "", "Gemini CLI not found. Install: npm i -g @google/gemini-cli && gemini"
        has_auth = (oauth.is_file() and oauth.stat().st_size > 10) or (accts.is_file() and accts.stat().st_size > 10)
        if not has_auth:
            return False, gbin, "Gemini plan not signed in. Run `gemini` in terminal and complete Google login."
        return True, gbin, f"Gemini Plan OAuth verified ({gbin})"
    return False, "", "Unsupported CLI OAuth provider"


def _flatten_messages_for_cli(messages, tools=None, json_mode=False):
    parts = []
    img_bytes = None
    for m in messages:
        role = str(m.get("role") or "user").upper()
        content = m.get("content")
        if isinstance(content, list):
            texts = []
            for b in content:
                if b.get("type") == "text":
                    texts.append(str(b.get("text") or ""))
                elif b.get("type") == "image_url":
                    url = str((b.get("image_url") or {}).get("url") or "")
                    if url.startswith("data:image/jpeg;base64,"):
                        img_bytes = base64.b64decode(url.split(",", 1)[1])
            txt = "\n".join(t for t in texts if t).strip()
        else:
            txt = str(content or "").strip()
        if m.get("tool_calls"):
            txt = (txt + "\n" if txt else "") + "tool_calls=" + json.dumps(m["tool_calls"], default=str)[:800]
        if txt:
            parts.append(f"[{role}] {txt}")
    if tools:
        tool_lines = []
        for t in tools:
            fn = t.get("function") or {}
            props = list(((fn.get("parameters") or {}).get("properties") or {}).keys())
            tool_lines.append(f"- {fn.get('name', '')}({', '.join(props)})")
        parts.append(
            "AVAILABLE TOOLS:\n" + "\n".join(tool_lines) +
            '\nReturn ONLY raw JSON: {"done": false, "tool_calls": [{"name": "...", "args": {...}}], "final_answer": ""}'
        )
    elif json_mode:
        parts.append("IMPORTANT: Reply with ONLY a single valid raw JSON object, no markdown fences and no extra prose.")
    return "\n\n".join(parts), img_bytes


def _extract_cli_json(txt: str):
    s = str(txt or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z0-9_-]*\s*|\s*```$", "", s, flags=re.S).strip()
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m = re.search(r"\{.*\}", s, flags=re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except Exception:
            pass
    return None


def _forward_cli_oauth(pid, model, messages, tools, tier, payload):
    ready, cbin, detail = probe_cli_oauth(pid)
    if not ready:
        raise OSError(detail)
    prompt_txt, img_bytes = _flatten_messages_for_cli(messages, tools=tools, json_mode=bool(payload.get("json_mode")))
    timeout_val = min(60.0, max(5.0, float(payload.get("timeout", 25))))
    effort = {"MINIMAL": "low", "LOW": "low", "MEDIUM": "medium", "HIGH": "high", "MAX": "high"}.get(tier, "low")
    img_path = out_path = None
    try:
        if img_bytes:
            fd_i, img_path = tempfile.mkstemp(prefix="mc_cli_img_", suffix=".jpg")
            with os.fdopen(fd_i, "wb") as f:
                f.write(img_bytes)
        if pid == "chatgpt_codex":
            fd_o, out_path = tempfile.mkstemp(prefix="mc_cli_out_", suffix=".txt")
            os.close(fd_o)
            cmd = [
                cbin, "exec", "-m", model,
                "-c", 'approval_policy="never"',
                "-c", f'model_reasoning_effort="{effort}"',
                "-s", "read-only", "--skip-git-repo-check",
                "-o", out_path,
            ]
            if img_path:
                cmd.extend(["-i", img_path])
            _cf = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
            p = subprocess.run(cmd, input=prompt_txt, capture_output=True, text=True, timeout=timeout_val, cwd=tempfile.gettempdir(), creationflags=_cf)
            raw_txt = Path(out_path).read_text(encoding="utf-8", errors="ignore").strip() if os.path.isfile(out_path) else ""
            if not raw_txt:
                raw_txt = (p.stdout or "").strip()
            if p.returncode != 0 and not raw_txt:
                raise OSError(f"Codex CLI error: {(p.stderr or p.stdout or '')[:180]}")
        elif pid == "gemini_plan_cli":
            cmd = [cbin, "-m", model, "--output-format", "text"]
            full_prompt = (f"[Image attached at {img_path}]\n" + prompt_txt) if img_path else prompt_txt
            _cf = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
            p = subprocess.run(cmd, input=full_prompt, capture_output=True, text=True, timeout=timeout_val, cwd=tempfile.gettempdir(), creationflags=_cf)
            raw_txt = (p.stdout or "").strip()
            if p.returncode != 0 and not raw_txt:
                raise OSError(f"Gemini CLI error: {(p.stderr or p.stdout or '')[:180]}")
        else:
            raise ValueError("Unsupported CLI OAuth provider")

        if not raw_txt:
            raise ValueError("Empty CLI reply")
        if tools:
            parsed = _extract_cli_json(raw_txt)
            if parsed is not None:
                tcs = []
                if parsed.get("done") is not True:
                    for ci, tc in enumerate(parsed.get("tool_calls") or []):
                        if isinstance(tc, dict) and tc.get("name"):
                            tcs.append({
                                "id": f"cli_{int(time.time()*1000)}_{ci}",
                                "type": "function",
                                "function": {"name": str(tc["name"]), "arguments": json.dumps(tc.get("args") or {})},
                            })
                msg = {"content": str(parsed.get("final_answer") or "").strip()}
                if tcs:
                    msg["tool_calls"] = tcs
                if msg["content"] or msg.get("tool_calls"):
                    return {"choices": [{"message": msg}]}
        return {"choices": [{"message": {"content": raw_txt}}]}
    finally:
        for fp in (img_path, out_path):
            if fp:
                try:
                    os.unlink(fp)
                except OSError:
                    pass


def inventory(catalog, store, media, health=None, probe=None):
    """Return an allowlist, never a config object. Ignore stale or unsupported transports."""
    health = health or {}
    now = time.time()
    rows = []
    for p in catalog:
        pid = p["id"]
        e = store.get(pid)
        if pid in media or not isinstance(e, dict) or not e.get("enabled", True):
            continue
        if health.get("blocked_providers", {}).get(pid, 0) > now:
            continue
        style = p.get("style", "openai")
        if style not in ("openai", "anthropic", "local", "hf", "cli_oauth"):
            continue
        if style == "cli_oauth":
            if not e.get("verified", False):
                continue
            ok_cli, _, _ = probe_cli_oauth(pid)
            if not ok_cli:
                continue
        else:
            url = urlsplit(e.get("base_url") or p.get("base", ""))
            if not url.hostname or url.username or url.query or url.fragment:
                continue
            if style == "local":
                if url.hostname not in ("127.0.0.1", "localhost", "::1") or not probe or not probe(url):
                    continue
            elif not e.get("api_key") or not e.get("verified", False) or url.scheme != "https":
                continue
        for mid in dict.fromkeys(e.get("models") or []):
            if not isinstance(mid, str) or not IDENT.fullmatch(mid) or not IDENT.fullmatch(pid):
                continue
            if re.search("embedding|rerank|whisper|text-to-speech|moderation|image-gen", mid, re.I):
                continue
            if any(health.get(h, {}).get(f"{pid}/{mid}", 0) > now for h in ("blocked_models", "cooldown_models")):
                continue
            caps = ["chat", "tools"]
            if VISION.search(mid):
                caps.append("vision")
            if re.search(r"realtime|native-audio|gemini-.*live", mid, re.I):
                caps = ["voice"]
            overrides = e.get("capabilities", {}).get(mid)
            if isinstance(overrides, list):
                caps = [c for c in ("chat", "tools", "vision", "voice") if c in overrides]
            if caps:
                rows.append(dict(provider=pid, model=mid, capabilities=caps))
    return rows


def probe_local(url):
    if url.scheme not in ("http", "https"):
        return False
    cls = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = cls(url.hostname, url.port, timeout=0.18)
    try:
        conn.request("GET", url.path.rstrip("/") + "/models")
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def anthropic_request(messages, tools):
    converted: list[dict[str, Any]] = []
    system = []
    for m in messages:
        role = m["role"]
        content = m.get("content", "")
        if role == "system":
            system.append(content)
            continue
        if role == "tool":
            blocks = [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": content}]
            role = "user"
        else:
            blocks = []
            for item in content if isinstance(content, list) else [{"type": "text", "text": content}]:
                if item["type"] == "text":
                    if item["text"]:
                        blocks.append({"type": "text", "text": item["text"]})
                else:
                    img = item["image_url"]["url"].split(",", 1)[1]
                    blocks.append(
                        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": img}}
                    )
            for tool in m.get("tool_calls", []):
                fn = tool["function"]
                blocks.append(
                    {"type": "tool_use", "id": tool["id"], "name": fn["name"], "input": json.loads(fn["arguments"])}
                )
        if converted and converted[-1]["role"] == role:
            converted[-1]["content"].extend(blocks)
        else:
            converted.append({"role": role, "content": blocks})
    result = {"system": "\n".join(system), "messages": converted}
    if tools:
        result["tools"] = [
            {"name": f["name"], "description": f.get("description", ""), "input_schema": f["parameters"]}
            for f in (t["function"] for t in tools)
        ]
    return result



_AGGREGATOR_PROVIDERS = frozenset({
    "openrouter", "requesty", "together", "together_ai", "fireworks", "fireworks_ai",
    "nvidia_nim", "deepinfra", "replicate", "huggingface", "novita", "siliconflow",
    "aimlapi", "sandbase", "poe", "vercel", "cloudflare", "featherless", "nebius",
    "hyperbolic", "chutes", "glhf", "kluster", "lambda", "lepton", "octoai", "anyscale",
    "baseten", "modal", "fal", "avalai", "litellm", "portkey", "helicone", "unify",
    "martian", "notdiamond", "aws_bedrock", "bedrock", "azure_ai", "vertex_ai",
})

_DIRECT_VENDOR_PREFIXES = {
    "google_gemini": ("google", "gemini", "models"),
    "gemini": ("google", "gemini", "models"),
    "openai": ("openai",),
    "anthropic": ("anthropic",),
    "cohere": ("cohere",),
    "mistral": ("mistral", "mistralai"),
    "xai": ("xai", "x-ai"),
    "deepseek": ("deepseek",),
    "groq": ("groq",),
    "cerebras": ("cerebras",),
    "perplexity": ("perplexity",),
    "sambanova": ("sambanova",),
    "moonshot": ("moonshot", "moonshotai"),
    "dashscope": ("qwen", "alibaba", "dashscope"),
    "zhipu": ("zhipu", "zai", "glm"),
    "minimax": ("minimax",),
    "ai21": ("ai21",),
    "stepfun": ("stepfun",),
    "yi": ("01-ai", "yi"),
}


def _wire_model_id(pid: str, model: str, base: str = "") -> str:
    """Strip redundant catalog vendor prefix for direct providers while keeping aggregator paths intact."""
    m = str(model or "").strip()
    p = str(pid or "").strip().lower()
    if "/" not in m or p in _AGGREGATOR_PROVIDERS:
        return m
    bl = str(base or "").lower()
    if any(k in bl for k in ("openrouter.ai", "requesty.ai", "together.xyz", "fireworks.ai", "integrate.api.nvidia.com", "deepinfra.com", "huggingface.co", "sandbase.ai")):
        return m
    prefix, rest = m.split("/", 1)
    if not rest:
        return m
    pl = prefix.lower()
    allowed = _DIRECT_VENDOR_PREFIXES.get(p)
    if allowed and pl in allowed:
        return rest
    if pl == p or p.startswith(pl + "_") or p.endswith("_" + pl):
        return rest
    return m


def forward(payload, rows, store, catalog, transport=open_http):
    pid, model = payload["provider"], payload["model"]
    row = next((r for r in rows if r["provider"] == pid and r["model"] == model), None)
    if not row or "chat" not in row["capabilities"]:
        raise ValueError("Unavailable route")
    entry = store[pid]
    p = next(x for x in catalog if x["id"] == pid)
    base = (entry.get("base_url") or p["base"]).rstrip("/")
    messages = payload["messages"]
    tools = payload.get("tools") or []
    if not isinstance(messages, list) or not 1 <= len(messages) <= 160:
        raise ValueError("Invalid messages")
    if tools and "tools" not in row["capabilities"]:
        raise ValueError("Tools unavailable")
    for msg in messages:
        if msg["role"] not in ("system", "user", "assistant", "tool"):
            raise ValueError("Unknown role")
        if isinstance(msg.get("content"), list):
            for part in msg["content"]:
                if part["type"] == "text":
                    continue
                if part["type"] != "image_url" or "vision" not in row["capabilities"]:
                    raise ValueError("Invalid media")
                url = part["image_url"]["url"]
                if not url.startswith("data:image/jpeg;base64,"):
                    raise ValueError("Only inline JPEG")
                base64.b64decode(url.split(",", 1)[1], validate=True)
    tier = payload.get("thinking", "MINIMAL")
    if tier not in ("MINIMAL", "LOW", "MEDIUM", "HIGH", "MAX"):
        raise ValueError("Invalid level")
    if p.get("style") == "cli_oauth":
        return _forward_cli_oauth(pid, model, messages, tools, tier, payload)
    headers = {"Content-Type": "application/json"}
    wire_model = _wire_model_id(pid, model, base)
    wire = {"model": wire_model, "max_tokens": min(8192, max(128, int(payload.get("max_tokens", 1024))))}
    key = entry.get("api_key", "")
    if p["style"] == "anthropic":
        endpoint = base if base.endswith("/messages") else base + "/messages"
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        wire.update(anthropic_request(messages, tools))
    else:
        endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
        if key:
            headers["Authorization"] = "Bearer " + key
        wire["messages"] = messages
        if tools:
            wire["tools"] = tools
        elif payload.get("json_mode"):
            wire["response_format"] = {"type": "json_object"}
        if pid == "openai" and re.match(r"^(gpt-[56]|o[134])", wire_model):
            wire["max_completion_tokens"] = wire.pop("max_tokens")
            wire["reasoning_effort"] = {"MINIMAL": "low", "MAX": "high"}.get(tier, tier.lower())
        elif pid == "google_gemini" and wire_model.startswith("gemini-3"):
            wire["reasoning_effort"] = {"MINIMAL": "low", "MAX": "high"}.get(tier, tier.lower())
    timeout_val = min(60.0, max(0.05, float(payload.get("timeout", 10))))
    def _send_wire(body_dict):
        req = urllib.request.Request(endpoint, data=json.dumps(body_dict).encode(), headers=headers)
        with transport(req, timeout=timeout_val) as stream:
            raw_b = stream.read(2_097_153)
            if len(raw_b) > 2_097_152:
                raise ValueError("Response too large")
            return json.loads(raw_b)
    try:
        response = _send_wire(wire)
    except urllib.error.HTTPError as exc:
        if exc.code == 400 and ("response_format" in wire or "reasoning_effort" in wire):
            retry_wire = dict(wire)
            retry_wire.pop("response_format", None)
            retry_wire.pop("reasoning_effort", None)
            response = _send_wire(retry_wire)
        else:
            raise
    if p["style"] == "anthropic":
        blocks = response["content"]
        msg = {
            "content": "\n".join(v["text"] for v in blocks if v["type"] == "text"),
            "tool_calls": [
                {
                    "id": b["id"],
                    "type": "function",
                    "function": {"name": b["name"], "arguments": json.dumps(b["input"])},
                }
                for b in blocks
                if b["type"] == "tool_use"
            ],
        }
    else:
        choice = response["choices"][0]["message"]
        msg = {k: choice[k] for k in ("content", "tool_calls") if k in choice}
    if not msg.get("content") and not msg.get("tool_calls"):
        raise ValueError("Empty reply")
    return {"choices": [{"message": msg}]}


def serve(handler, studio, post):
    token = getattr(handler.server, "cathy_token", "")
    if not authorized(handler.headers, token):
        return handler._json(403, {"error": "Unauthorized bridge"})
    if not GATE.acquire(blocking=False):
        return handler._json(503, {"error": "Busy"})
    try:
        catalog = studio.get_all_providers()
        store = studio.read_providers_store()
        health_path = studio.TITAN_DIR / "redteam_health.json"
        health = json.loads(health_path.read_text()) if health_path.is_file() else {}
        rows = inventory(catalog, store, studio.MEDIA_ONLY_PROVIDERS, health, probe_local)
        if not post:
            return handler._json(200, {"models": rows, "catalog_size": len(catalog)})
        size = int(handler.headers.get("Content-Length", 0))
        if not 0 < size <= MAX_BODY:
            return handler._json(413, {"error": "Invalid size"})
        obj = json.loads(handler.rfile.read(size))
        result = forward(obj, rows, store, catalog)
        return handler._json(200, result)
    except urllib.error.HTTPError as exc:
        return handler._json(exc.code, {"error": "Provider rejected request"})
    except (OSError, http.client.HTTPException):
        return handler._json(503, {"error": "Provider unavailable"})
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return handler._json(400, {"error": "Invalid request or unsupported response"})
    finally:
        GATE.release()


def telemetry():
    conn = http.client.HTTPConnection("127.0.0.1", 8765, timeout=0.35)
    try:
        conn.request("GET", "/api/cathy")
        res = conn.getresponse()
        return json.loads(res.read(250000)) if res.status == 200 else {}
    except (OSError, http.client.HTTPException, ValueError):
        return {}
    finally:
        conn.close()
