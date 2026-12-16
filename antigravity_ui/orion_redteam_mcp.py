#!/usr/bin/env python3
"""Orion V9 Red-Team MCP Server (v2):
- Multi-hop cascading failover across #11+ standby queue (up to 6 hops/slot)
- 24s per-attempt timeout + 132s overall deadline so hangs fail fast
- 4096-token budget + reasoning-truncation detection (auto-failover if cut off mid-thought)
- Strict per-mode pool routing (intelligence uses intelligence slots, not titan-max)
- file_paths grounding so critics inspect real source code instead of summaries
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import urllib.error
import urllib.request

for _s in (sys.stdin, sys.stdout):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

try:
    import orion_web_gui as og
except Exception:
    og = None

HOME = Path.home()
TITAN_DIR = getattr(og, "TITAN_DIR", HOME / ".titan-verify") if og else (HOME / ".titan-verify")
MODE_MODELS_FILE = TITAN_DIR / "mode_models.json"
DISCOVERED_FILE = TITAN_DIR / "discovered_models.json"
CUSTOM_PROV_FILE = TITAN_DIR / "custom_providers.json"
PROVIDERS_FILE = TITAN_DIR / "providers.json"
HEALTH_FILE = TITAN_DIR / "redteam_health.json"
_HEALTH_LOCK = threading.Lock()
_HEALTH = {"blocked_providers": {}, "blocked_models": {}, "cooldown_models": {}}


def _load_health() -> dict:
    now = time.time()
    d = _rjson(HEALTH_FILE, {})
    if not isinstance(d, dict):
        d = {}
    cleaned = {
        "blocked_providers": {k: v for k, v in (d.get("blocked_providers") or {}).items() if float(v) > now},
        "blocked_models": {k: v for k, v in (d.get("blocked_models") or {}).items() if float(v) > now},
        "cooldown_models": {k: v for k, v in (d.get("cooldown_models") or {}).items() if float(v) > now},
    }
    with _HEALTH_LOCK:
        _HEALTH.clear()
        _HEALTH.update(cleaned)
    return cleaned


def _flush_health():
    with _HEALTH_LOCK:
        snap = {k: dict(v) for k, v in _HEALTH.items()}
    try:
        TITAN_DIR.mkdir(parents=True, exist_ok=True)
        HEALTH_FILE.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def _mark_health(prov: str, model: str, ok: bool, err: str = ""):
    now = time.time()
    key = f"{prov}/{model}"
    low = (err or "").lower()
    with _HEALTH_LOCK:
        if ok:
            _HEALTH["cooldown_models"].pop(key, None)
            _HEALTH["blocked_models"].pop(key, None)
            return
        if "http 402" in low or "billing_no_api_budget" in low or "need a subscription" in low:
            _HEALTH["blocked_providers"][prov] = now + 86400
        elif "http 404" in low or "no longer available" in low or "page not found" in low:
            _HEALTH["blocked_models"][key] = now + 604800
        elif any(x in low for x in ("http 429", "http 503", "timed out", "timeout", "truncated", "empty_")):
            _HEALTH["cooldown_models"][key] = now + 900


def _apply_health_order(ordered: list) -> list:
    h = _load_health()
    bp, bm, cm = h["blocked_providers"], h["blocked_models"], h["cooldown_models"]
    fresh, cooled = [], []
    for pair in ordered:
        p_id, m_id = pair
        k = f"{p_id}/{m_id}"
        if p_id in bp or k in bm:
            continue
        if k in cm:
            cooled.append(pair)
        else:
            fresh.append(pair)
    combined = fresh + cooled
    return combined if combined else ordered

MAX_HOPS_PER_SLOT = 6
PER_ATTEMPT_TIMEOUT = 24.0
OVERALL_DEADLINE = 132.0
DEFAULT_MAX_TOKENS = 4096
MAX_FILE_BYTES = 48000

CHAT_URLS = {
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
    "nvidia_nim": "https://integrate.api.nvidia.com/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "requesty": "https://router.requesty.ai/v1/chat/completions",
    "google_gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "cohere": "https://api.cohere.com/v2/chat",
    "mistral": "https://api.mistral.ai/v1/chat/completions",
    "deepseek": "https://api.deepseek.com/v1/chat/completions",
    "together": "https://api.together.xyz/v1/chat/completions",
    "fireworks": "https://api.fireworks.ai/inference/v1/chat/completions",
    "cerebras": "https://api.cerebras.ai/v1/chat/completions",
    "sambanova": "https://api.sambanova.ai/v1/chat/completions",
    "huggingface": "https://router.huggingface.co/v1/chat/completions",
    "deepinfra": "https://api.deepinfra.com/v1/openai/chat/completions",
    "xai": "https://api.x.ai/v1/chat/completions",
    "openai": "https://api.openai.com/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "perplexity": "https://api.perplexity.ai/chat/completions",
    "chutes": "https://llm.chutes.ai/v1/chat/completions",
    "novita": "https://api.novita.ai/v3/openai/chat/completions",
    "hyperbolic": "https://api.hyperbolic.xyz/v1/chat/completions",
    "siliconflow": "https://api.siliconflow.cn/v1/chat/completions",
    "ollama": "http://127.0.0.1:11434/v1/chat/completions",
    "github_models": "https://models.inference.ai.azure.com/chat/completions",
    "moonshot": "https://api.moonshot.cn/v1/chat/completions",
    "zhipu": "https://open.bigmodel.cn/api/paas/v4/chat/completions",
    "zai": "https://api.z.ai/api/paas/v4/chat/completions",
}

CRITIC_SYSTEM = (
    "You are an adversarial code/architecture critic. "
    "NEVER restate the prompt, spec, or architecture summary. "
    "Output ONLY concrete bugs, edge cases, race conditions, security flaws, or logic errors "
    "as tight bullets citing exact file:line or function names verifiable from the provided input. "
    "Do not invent bugs. If none exist, output exactly: NO_CRITICAL_BUGS"
)
CRITIC_SYSTEM = os.environ.get("ORION_SYSTEM_PROMPT") or CRITIC_SYSTEM


def _rjson(path: Path, default):
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return default


def _norm_url(url: str, style: str = "openai") -> str:
    u = (url or "").strip().rstrip("/")
    if not u:
        return ""
    if style == "anthropic":
        return u if u.endswith("/messages") else f"{u}/messages"
    if style == "cohere":
        return u if u.endswith("/chat") else f"{u}/chat"
    if u.endswith("/chat/completions") or u.endswith("/completions"):
        return u
    if re.search(r"/v\d+(beta)?$", u) or u.endswith("/openai"):
        return f"{u}/chat/completions"
    return f"{u}/v1/chat/completions"


def load_providers() -> dict:
    media_only = set(getattr(og, "MEDIA_ONLY_PROVIDERS", set()) or set())
    og_urls, og_styles = {}, {}
    if og is not None:
        for attr in ("PROVIDERS", "PROVIDER_CATALOG", "BUILTIN_PROVIDERS", "PROVIDER_SPECS"):
            val = getattr(og, attr, None)
            items = list(val.values()) if isinstance(val, dict) else (val if isinstance(val, list) else [])
            for it in items:
                if not isinstance(it, dict):
                    continue
                pid = it.get("id") or it.get("provider") or it.get("key")
                if not pid:
                    continue
                st = str(it.get("style") or it.get("api_style") or ("anthropic" if pid == "anthropic" else ("cohere" if pid == "cohere" else "openai"))).lower()
                u = it.get("chat_url") or it.get("base_url") or it.get("url") or it.get("endpoint") or ""
                if u:
                    og_urls[pid] = _norm_url(str(u), st)
                og_styles[pid] = st

    saved = {}
    if og is not None and hasattr(og, "read_providers_store"):
        try:
            saved = og.read_providers_store(include_env=True) or {}
        except TypeError:
            saved = og.read_providers_store() or {}
        except Exception:
            saved = {}
    if not saved:
        saved = _rjson(PROVIDERS_FILE, {})

    custom_raw = _rjson(CUSTOM_PROV_FILE, {})
    cmap = custom_raw if isinstance(custom_raw, dict) else {i["id"]: i for i in custom_raw if isinstance(i, dict) and i.get("id")}

    out = {}
    for pid in sorted(set(saved.keys()) | set(cmap.keys())):
        if pid in media_only:
            continue
        ent, ci = saved.get(pid), (cmap.get(pid) if isinstance(cmap.get(pid), dict) else {})
        style = str(ci.get("style") or ci.get("api_style") or og_styles.get(pid) or ("anthropic" if pid == "anthropic" else ("cohere" if pid == "cohere" else "openai"))).lower()
        key, base = "", ""
        if isinstance(ent, str):
            key = ent.strip()
        elif isinstance(ent, dict):
            key = str(ent.get("api_key") or ent.get("key") or ent.get("token") or "").strip()
            base = str(ent.get("chat_url") or ent.get("base_url") or "").strip()
            if ent.get("style") or ent.get("api_style"):
                style = str(ent.get("style") or ent.get("api_style")).lower()
        if not key and ci:
            key = str(ci.get("api_key") or ci.get("key") or "").strip()
        if not base and ci:
            base = str(ci.get("chat_url") or ci.get("base_url") or "").strip()
        url = _norm_url(base, style) if base else (og_urls.get(pid) or CHAT_URLS.get(pid, ""))
        if not url:
            continue
        if key or pid == "ollama":
            out[pid] = {"api_key": key, "chat_url": url, "style": style}
    return out


def _flatten_discovered(provs: dict) -> list:
    raw = _rjson(DISCOVERED_FILE, {})
    items = []
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict):
        if isinstance(raw.get("models"), list):
            items = raw["models"]
        else:
            for k, v in raw.items():
                if isinstance(v, list):
                    for m in v:
                        if isinstance(m, dict):
                            mm = dict(m)
                            mm.setdefault("provider", k)
                            items.append(mm)
                        elif isinstance(m, str):
                            items.append({"provider": k, "id": m})
    out, seen = [], set()
    for it in items:
        if isinstance(it, dict):
            p = str(it.get("provider") or it.get("provider_id") or "").strip()
            m = str(it.get("id") or it.get("model") or it.get("model_id") or "").strip()
            sc = float(it.get("score") or it.get("rank_score") or 0)
        else:
            continue
        if p in provs and m and (p, m) not in seen:
            seen.add((p, m))
            out.append((sc, p, m))
    out.sort(key=lambda x: x[0], reverse=True)
    return [(p, m) for _, p, m in out]


def _parse_ref(item, provs: dict, mid_to_prov: dict):
    if isinstance(item, dict):
        p = str(item.get("provider") or item.get("provider_id") or "").strip()
        m = str(item.get("id") or item.get("model") or item.get("model_id") or "").strip()
        if p and m.startswith(p + "::"):
            m = m.split("::", 1)[1]
        if p in provs and m:
            return (p, m)
        if m in mid_to_prov:
            return (mid_to_prov[m], m)
        return None
    s = str(item or "").strip()
    if not s:
        return None
    for sep in ("::", "|"):
        if sep in s:
            p, m = s.split(sep, 1)
            if p.strip() in provs and m.strip():
                return (p.strip(), m.strip())
    if ":" in s and s.split(":", 1)[0] in provs:
        p, m = s.split(":", 1)
        return (p, m)
    if "/" in s and s.split("/", 1)[0] in provs:
        p, m = s.split("/", 1)
        return (p, m)
    if s in mid_to_prov:
        return (mid_to_prov[s], s)
    if ":free" in s and "openrouter" in provs:
        return ("openrouter", s)
    return None


def get_mode_pools(mode: str, max_models: int = 10) -> tuple:
    provs = load_providers()
    disc = _flatten_discovered(provs)
    mid_to_prov = {}
    for p, m in disc:
        mid_to_prov.setdefault(m, p)

    mm = _rjson(MODE_MODELS_FILE, {})
    modes_map = mm.get("modes") if isinstance(mm, dict) and isinstance(mm.get("modes"), dict) else (mm if isinstance(mm, dict) else {})

    norm_mode = (mode or "intelligence").strip().lstrip("@").lower()
    raw_entry = modes_map.get(norm_mode)
    raw_list = []
    if isinstance(raw_entry, list):
        raw_list = raw_entry
    elif isinstance(raw_entry, dict):
        for k in ("models", "active", "primary", "selected", "standby"):
            v = raw_entry.get(k)
            if isinstance(v, list):
                raw_list.extend(v)

    ordered, seen = [], set()
    for it in raw_list:
        pair = _parse_ref(it, provs, mid_to_prov)
        if pair and pair not in seen:
            seen.add(pair)
            ordered.append(pair)
    for pair in disc:
        if pair not in seen:
            seen.add(pair)
            ordered.append(pair)

    ordered = _apply_health_order(ordered)
    limit = max(1, min(int(max_models or 10), 10))
    return provs, ordered[:limit], ordered[limit:]


def _load_files_context(file_paths) -> str:
    import re as _re
    if not file_paths: return ""
    if isinstance(file_paths, str): file_paths = [file_paths]
    chunks, used = [], 0
    for fp in file_paths:
        raw, start_line, end_line = str(fp).strip(), None, None
        p = Path(raw).expanduser()
        if not p.is_file():
            m = _re.match(r"^(.*):(\d+)-(\d+)$", raw)
            if m and Path(m.group(1)).expanduser().is_file():
                p, start_line = Path(m.group(1)).expanduser(), max(1, int(m.group(2)))
                end_line = max(start_line, int(m.group(3)))
        if not p.is_file():
            chunks.append(f"--- FILE NOT FOUND: {fp} ---"); continue
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        if start_line is not None:
            numbered = "\n".join(f"{start_line+i}: {l}" for i, l in enumerate(lines[start_line-1:end_line]))
            hdr = f"=== FILE: {p} (lines {start_line}-{min(end_line, len(lines))} of {len(lines)}) ==="
        else:
            numbered = "\n".join(f"{i+1}: {l}" for i, l in enumerate(lines))
            hdr = f"=== FILE: {p} ({len(lines)} lines) ==="
        rem = MAX_FILE_BYTES - used
        if rem <= 200: chunks.append(f"--- OMITTED: {p} ---"); break
        if len(numbered) > rem: numbered = numbered[:rem] + "\n... [truncated; use path:start-end]"
        used += len(numbered); chunks.append(f"{hdr}\n{numbered}")
    return "\n\n".join(chunks)

def call_model(prov: str, model: str, pcfg: dict, user_msg: str, timeout: float, max_tokens: int) -> str:
    style = pcfg["style"]
    url = pcfg["chat_url"]
    key = pcfg["api_key"]
    req_model = model
    if prov == "google_gemini":
        req_model = re.sub(r"^(?:models/|google/)", "", model)

    headers = {"Content-Type": "application/json", "User-Agent": "Orion-V9-RedTeam/2.0"}
    if style == "anthropic":
        headers["x-api-key"] = key
        headers["anthropic-version"] = "2023-06-01"
        payload = {"model": req_model, "system": CRITIC_SYSTEM, "messages": [{"role": "user", "content": user_msg}], "max_tokens": max_tokens}
    elif style == "cohere":
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload = {"model": req_model, "messages": [{"role": "system", "content": CRITIC_SYSTEM}, {"role": "user", "content": user_msg}], "max_tokens": max_tokens, "temperature": 0.2}
    else:
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if prov == "openrouter":
            headers["HTTP-Referer"] = "http://127.0.0.1:50889"
            headers["X-Title"] = "Orion V9 Red-Team"
        payload = {"model": req_model, "messages": [{"role": "system", "content": CRITIC_SYSTEM}, {"role": "user", "content": user_msg}], "max_tokens": max_tokens, "temperature": 0.2}

    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")[:140].replace("\n", " ")
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code} {detail}".strip())
    except Exception as exc:
        raise RuntimeError(str(exc))

    if style == "anthropic":
        blocks = [b.get("text", "") for b in (data.get("content") or []) if isinstance(b, dict) and b.get("type") == "text"]
        text = "\n".join(blocks).strip()
        if not text:
            raise RuntimeError("empty_response")
        return text
    if style == "cohere":
        msg = (data.get("message") or {}).get("content") or []
        blocks = [b.get("text", "") for b in msg if isinstance(b, dict) and b.get("text")]
        text = "\n".join(blocks).strip()
        if not text:
            raise RuntimeError("empty_response")
        return text

    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("empty_choices")
    c0 = choices[0] or {}
    msg = c0.get("message") or {}
    content = (msg.get("content") or "").strip()
    reasoning = (msg.get("reasoning_content") or msg.get("reasoning") or "").strip()
    finish = str(c0.get("finish_reason") or "").lower()

    if not content:
        raise RuntimeError("truncated_thinking" if reasoning else "empty_response")
    if finish == "length" and len(content) < 80:
        raise RuntimeError("truncated_output")
    return content


def run_redteam_panel(prompt: str, mode: str = "intelligence", max_models: int = 10, file_paths=None, max_tokens: int = DEFAULT_MAX_TOKENS) -> str:
    t0 = time.monotonic()
    deadline = t0 + OVERALL_DEADLINE
    provs, active, standby_list = get_mode_pools(mode, max_models=max_models)
    _slot_off = int(os.environ.get("ORION_SLOT_OFFSET", "0") or 0)
    if _slot_off > 0 and len(active) > 0 and (len(active) + len(standby_list)) > 1:
        _combined = list(active) + list(standby_list)
        _top_k = min(len(_combined), max(8, len(active) + _slot_off + 2))
        _rot = _slot_off % _top_k
        _combined = _combined[_rot:_top_k] + _combined[:_rot] + _combined[_top_k:]
        _n_act = len(active)
        active = _combined[:_n_act]
        standby_list = _combined[_n_act:]
    if not active:
        return f"No accessible models configured for mode '{mode}'. Add provider keys in Orion Studio (http://127.0.0.1:50889)."

    files_ctx = _load_files_context(file_paths)
    user_msg = prompt.strip()
    if files_ctx:
        user_msg = f"{user_msg}\n\nSOURCE FILES:\n{files_ctx}"

    standby_q = deque(standby_list)
    q_lock = threading.Lock()
    run_blocked_provs = set()
    mtok = max(512, min(int(max_tokens or DEFAULT_MAX_TOKENS), 8192))

    def run_slot(slot_idx: int, initial_pair: tuple):
        cur = initial_pair
        trail = []
        for hop in range(MAX_HOPS_PER_SLOT):
            rem = deadline - time.monotonic()
            if rem < 4.0:
                trail.append(f"{cur[0]}/{cur[1]} (deadline)")
                break
            p, m = cur
            try:
                txt = call_model(p, m, provs[p], user_msg, timeout=min(PER_ATTEMPT_TIMEOUT, rem), max_tokens=mtok)
                _mark_health(p, m, ok=True)
                return {"slot": slot_idx, "ok": True, "provider": p, "model": m, "text": txt, "hops": trail}
            except Exception as exc:
                err_s = str(exc)
                _mark_health(p, m, ok=False, err=err_s)
                trail.append(f"{p}/{m} ({err_s})")
                with q_lock:
                    if "http 402" in err_s.lower() or "billing_no_api_budget" in err_s.lower():
                        run_blocked_provs.add(p)
                    nxt = None
                    while standby_q:
                        cand = standby_q.popleft()
                        if cand[0] not in run_blocked_provs:
                            nxt = cand
                            break
                    if not nxt:
                        break
                    cur = nxt
        return {"slot": slot_idx, "ok": False, "hops": trail}

    results = []
    with ThreadPoolExecutor(max_workers=len(active)) as pool:
        futs = [pool.submit(run_slot, i + 1, pair) for i, pair in enumerate(active)]
        for f in as_completed(futs):
            results.append(f.result())

    _flush_health()
    results.sort(key=lambda r: r["slot"])
    elapsed = time.monotonic() - t0
    ok_res = [r for r in results if r["ok"]]
    fail_res = [r for r in results if not r["ok"]]

    lines = [
        f"Red-Team completed (mode={mode}, files={len(file_paths) if isinstance(file_paths, list) else (1 if file_paths else 0)}): "
        f"{len(ok_res)}/{len(active)} models responded in {elapsed:.1f}s (max {MAX_HOPS_PER_SLOT} failover hops/slot, {len(standby_q)} standbys left)."
    ]
    failover_log = [f"Slot {r['slot']}: {' -> '.join(r['hops'])} -> {r['provider']}/{r['model']} [OK]" for r in ok_res if r["hops"]]
    failover_log += [f"Slot {r['slot']}: {' -> '.join(r['hops'])} [FAILED]" for r in fail_res]
    if failover_log:
        lines.append("\n### Auto-Failover Cascade (#11+)")
        lines.extend(f"- {x}" for x in failover_log)

    for r in ok_res:
        tag = " (failover)" if r["hops"] else ""
        lines.append(f"\n### [{r['slot']}] {r['provider']}/{r['model']}{tag}\n{r['text']}")
    return "\n".join(lines)


def redteam_status_text() -> str:
    provs = load_providers()
    lines = [f"Orion Red-Team v2 — {len(provs)} accessible providers: {', '.join(sorted(provs.keys())) or 'none'}"]
    lines.append(f"Config: max_hops={MAX_HOPS_PER_SLOT}, per_attempt_timeout={int(PER_ATTEMPT_TIMEOUT)}s, deadline={int(OVERALL_DEADLINE)}s, max_tokens={DEFAULT_MAX_TOKENS}")
    h = _load_health()
    lines.append(f"Health cache: {len(h['blocked_providers'])} 402-blocked providers, {len(h['blocked_models'])} 404-skipped models, {len(h['cooldown_models'])} cooled-down models")
    for m in ("intelligence", "titan-max", "titan-gpu", "titan"):
        _, act, stb = get_mode_pools(m, max_models=10)
        act_str = ", ".join(f"{p}/{mid}" for p, mid in act) or "none"
        stb_str = ", ".join(f"{p}/{mid}" for p, mid in stb[:6]) + (f" ... (+{len(stb)-6} more)" if len(stb) > 6 else "")
        lines.append(f"\n[{m}] active({len(act)}): {act_str}\n[{m}] standby({len(stb)}): {stb_str or 'none'}")
    return "\n".join(lines)


TOOLS = [
    {
        "name": "redteam_status",
        "description": "Show configured accessible providers, active 10-model pool, and #11+ standby queue per mode.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "run_redteam",
        "description": "Run parallel multi-model adversarial critique with cascading multi-hop #11+ failover. Pass file_paths so critics inspect actual source files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "What to audit or critique."},
                "mode": {"type": "string", "default": "intelligence", "description": "Mode pool to use (intelligence, titan-max, titan-gpu, titan)."},
                "max_models": {"type": "integer", "default": 10, "description": "Parallel critic slots (1-10, default 10)."},
                "file_paths": {"type": "array", "items": {"type": "string"}, "description": "Source file paths to attach with line numbers."},
                "max_tokens": {"type": "integer", "default": 4096, "description": "Max output tokens per critic (default 4096)."},
            },
            "required": ["prompt"],
        },
    },
]


def handle_rpc(req: dict):
    mid = req.get("id")
    method = req.get("method")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "orion-redteam", "version": "2.0.0"}}}
    if method in ("notifications/initialized", "notifications/cancelled") or mid is None:
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = req.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "redteam_status":
                text = redteam_status_text()
            elif name == "run_redteam":
                text = run_redteam_panel(
                    prompt=str(args.get("prompt", "")),
                    mode=str(args.get("mode", "intelligence")),
                    max_models=int(args.get("max_models", 10)),
                    file_paths=args.get("file_paths"),
                    max_tokens=int(args.get("max_tokens", DEFAULT_MAX_TOKENS)),
                )
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown tool: {name}"}}
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}]}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown method: {method}"}}


def main():
    for raw in sys.stdin:
        line = raw.strip()
        if not line or line.lower().startswith("content-length:") or line.lower().startswith("content-type:"):
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        resp = handle_rpc(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
