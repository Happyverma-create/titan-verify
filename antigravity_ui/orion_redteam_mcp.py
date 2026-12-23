#!/usr/bin/env python3
"""McCarthy V15 — based on Cathy Architecture shared panel transport and standalone stdio adapter."""

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from types import ModuleType
from typing import Any

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import orion_adaptive as adaptive
import orion_budget as budget
import orion_runtime as runtime
from orion_http import open_http
from orion_runtime import routing

Pair = routing.Pair
Health = dict[str, dict[str, float]]
Providers = dict[str, dict[str, str]]

try:
    import urllib3

    _HTTP: urllib3.PoolManager | None = urllib3.PoolManager(num_pools=16, maxsize=10)
except ImportError:
    _HTTP = None

og: ModuleType | None
try:
    import orion_web_gui

    og = orion_web_gui
except Exception:
    og = None

for _s in (sys.stdin, sys.stdout) if __name__ == "__main__" else ():
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

HOME = Path.home()
TITAN_DIR = getattr(og, "TITAN_DIR", HOME / ".titan-verify") if og else (HOME / ".titan-verify")
MODE_MODELS_FILE = TITAN_DIR / "mode_models.json"
DISCOVERED_FILE = TITAN_DIR / "discovered_models.json"
CUSTOM_PROV_FILE = TITAN_DIR / "custom_providers.json"
PROVIDERS_FILE = TITAN_DIR / "providers.json"
HEALTH_FILE = TITAN_DIR / "redteam_health.json"
_HEALTH_LOCK = threading.RLock()
_HEALTH_PATH = None
_HEALTH: Health = {"blocked_providers": {}, "blocked_models": {}, "cooldown_models": {}}


def _load_health() -> Health:
    global _HEALTH_PATH
    with _HEALTH_LOCK:
        if _HEALTH_PATH != HEALTH_FILE:
            _load_from_disk()
            _HEALTH_PATH = HEALTH_FILE
        now = time.time()
        return {k: {m: t for m, t in v.items() if t > now} for k, v in _HEALTH.items()}


def _load_from_disk() -> Health:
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


def _flush_health() -> None:
    with _HEALTH_LOCK:
        try:
            snap = _load_health()
            HEALTH_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = HEALTH_FILE.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, HEALTH_FILE)
        except OSError:
            pass


def _mark_health(prov: str, model: str, ok: bool, err: str = "") -> None:
    now = time.time()
    key = f"{prov}/{model}"
    low = (err or "").lower()
    with _HEALTH_LOCK:
        if ok:
            _HEALTH["cooldown_models"].pop(key, None)
            _HEALTH["blocked_models"].pop(key, None)
            return
        if any(t in low for t in ("http 413", "context length", "context_length", "truncated", "too large")):
            return
        if "http 402" in low or "billing_no_api_budget" in low or "need a subscription" in low:
            _HEALTH["blocked_providers"][prov] = now + 86400
        elif "http 404" in low or "no longer available" in low or "page not found" in low:
            _HEALTH["blocked_models"][key] = now + 604800
        elif any(x in low for x in ("http 429", "http 503", "timed out", "timeout", "truncated", "empty_")):
            _HEALTH["cooldown_models"][key] = now + 900


def _apply_health_order(ordered: list[Pair]) -> list[Pair]:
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
    return combined


MAX_HOPS_PER_SLOT = 6
PER_ATTEMPT_TIMEOUT = 24.0
OVERALL_DEADLINE = 75.0
QUORUM_AFTER = 35.0
_PANEL_WORKERS = ThreadPoolExecutor(max_workers=20, thread_name_prefix="orion-slot")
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


def _rjson(path: Path, default: Any) -> Any:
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


def load_providers() -> Providers:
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
                st = str(
                    it.get("style")
                    or it.get("api_style")
                    or ("anthropic" if pid == "anthropic" else ("cohere" if pid == "cohere" else "openai"))
                ).lower()
                u = it.get("chat_url") or it.get("base_url") or it.get("url") or it.get("endpoint") or ""
                if u:
                    og_urls[pid] = _norm_url(str(u), st)
                og_styles[pid] = st

    saved: dict[str, Any] = {}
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
    cmap = (
        custom_raw
        if isinstance(custom_raw, dict)
        else {i["id"]: i for i in custom_raw if isinstance(i, dict) and i.get("id")}
    )

    out = {}
    for pid in sorted(set(saved.keys()) | set(cmap.keys())):
        if pid in media_only:
            continue
        ent, ci = saved.get(pid), cmap.get(pid)
        if not isinstance(ci, dict):
            ci = {}
        style = str(
            ci.get("style")
            or ci.get("api_style")
            or og_styles.get(pid)
            or ("anthropic" if pid == "anthropic" else ("cohere" if pid == "cohere" else "openai"))
        ).lower()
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


def _flatten_discovered(provs: Providers) -> list[Pair]:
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


def get_mode_pools(
    mode: str,
    max_models: int = 10,
    *,
    domain: str = "general",
    payload_bytes: int = 0,
    offset: int = 0,
    output_tokens: int = DEFAULT_MAX_TOKENS,
    min_trials: int = 3,
) -> tuple[Providers, list[Pair], list[Pair]]:
    provs = load_providers()
    discovered: dict[str, str] = {}
    for provider, mid in _flatten_discovered(provs):
        discovered.setdefault(mid, provider)
    modes = routing.read_modes(MODE_MODELS_FILE)
    name = (mode or "intelligence").strip().lstrip("@").lower()
    entry = modes.get(name)
    active, reserve = routing.resolve_groups(entry, set(provs), discovered)
    if not modes and not MODE_MODELS_FILE.exists():
        active = [(pid, mid) for mid, pid in discovered.items()][:10]
    meta = entry.get("limits", {}) if isinstance(entry, dict) else {}
    bandit = _rjson(TITAN_DIR / "model_bandit.json", {})

    def order(pairs: list[Pair], primary: bool = False) -> list[Pair]:
        pairs = [
            (p, m)
            for p, m in pairs
            if routing.eligible(
                p, m, domain, payload_bytes, meta.get(m) if isinstance(meta, dict) else None, output_tokens
            )
        ]
        pinned = int(primary and bool(pairs) and isinstance(entry, dict) and entry.get("primary") == pairs[0][1])
        return pairs[:pinned] + routing.ranked(pairs[pinned:], bandit, domain, min_trials)

    n = min(max(1, int(max_models)), len(active) or routing.slot_count(entry))
    eligible_active = order(active, True)
    ordered = _apply_health_order(eligible_active + order(reserve))
    # Diversity only rotates eligible active slots. A one-model scout stays one-model.
    k = next((i for i, pair in enumerate(ordered) if pair not in eligible_active), len(ordered))
    if offset and k:
        shift = int(offset) % k
        ordered = ordered[shift:k] + ordered[:shift] + ordered[k:]
    return provs, ordered[:n], ordered[n:]


def _load_files_context(file_paths: list[str] | str | None) -> str:
    import re as _re

    if not file_paths:
        return ""
    if isinstance(file_paths, str):
        file_paths = [file_paths]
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
            chunks.append(f"--- FILE NOT FOUND: {fp} ---")
            continue
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        if start_line is not None and end_line is not None:
            numbered = "\n".join(f"{start_line + i}: {line}" for i, line in enumerate(lines[start_line - 1 : end_line]))
            hdr = f"=== FILE: {p} (lines {start_line}-{min(end_line, len(lines))} of {len(lines)}) ==="
        else:
            numbered = "\n".join(f"{i + 1}: {line}" for i, line in enumerate(lines))
            hdr = f"=== FILE: {p} ({len(lines)} lines) ==="
        rem = MAX_FILE_BYTES - used
        if rem <= 200:
            chunks.append(f"--- OMITTED: {p} ---")
            break
        if len(numbered) > rem:
            numbered = numbered[:rem] + "\n... [truncated; use path:start-end]"
        used += len(numbered)
        chunks.append(f"{hdr}\n{numbered}")
    return "\n\n".join(chunks)


def call_model(
    prov: str, model: str, pcfg: dict[str, str], user_msg: str, timeout: float, max_tokens: int, system_prompt: str = ""
) -> str:
    style = pcfg["style"]
    url = pcfg["chat_url"]
    key = pcfg["api_key"]
    req_model = routing.wire_model(prov, model)
    system_prompt = system_prompt or CRITIC_SYSTEM

    headers = {"Content-Type": "application/json", "User-Agent": "McCarthy-V15-RedTeam/3.0"}
    if style == "anthropic":
        headers["x-api-key"] = key
        headers["anthropic-version"] = "2023-06-01"
        payload = {
            "model": req_model,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_msg}],
            "max_tokens": max_tokens,
        }
    elif style == "cohere":
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload = {
            "model": req_model,
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_msg}],
            "max_tokens": max_tokens,
            "temperature": 0.2,
        }
    else:
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if prov == "openrouter":
            headers["HTTP-Referer"] = "http://127.0.0.1:50889"
            headers["X-Title"] = "McCarthy V15 Red-Team"
        payload = {
            "model": req_model,
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_msg}],
            "max_tokens": max_tokens,
            "temperature": 0.2,
        }

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if _HTTP is not None:
        res = _HTTP.request("POST", url, body=body, headers=headers, timeout=timeout, redirect=False, retries=False)
        if res.status >= 300:
            raise RuntimeError(f"HTTP {res.status}")
        data = json.loads(res.data)
    else:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with open_http(req, timeout=timeout) as response:
                data = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code}") from exc

    budget.observe(data.get("usage"))
    if style == "anthropic":
        if data.get("stop_reason") == "max_tokens":
            raise RuntimeError("truncated_output")
        blocks = [
            b.get("text", "") for b in (data.get("content") or []) if isinstance(b, dict) and b.get("type") == "text"
        ]
        text = "\n".join(blocks).strip()
        if not text:
            raise RuntimeError("empty_response")
        return text
    if style == "cohere":
        if str(data.get("finish_reason", "")).upper() in {"MAX_TOKENS", "LENGTH"}:
            raise RuntimeError("truncated_output")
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
    if finish == "length":
        raise RuntimeError("truncated_output")
    return content


def run_redteam_panel(
    prompt: str,
    mode: str = "intelligence",
    max_models: int = 10,
    file_paths: list[str] | str | None = None,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    *,
    system_prompt: str = "",
    slot_offset: int | None = None,
    timeout: float = OVERALL_DEADLINE,
) -> str:
    t0 = time.monotonic()
    deadline = t0 + min(OVERALL_DEADLINE, max(0.01, float(timeout)))
    ledger = budget.CURRENT.get()
    if ledger and file_paths:
        from orion_context import files, pack

        paths = [file_paths] if isinstance(file_paths, str) else file_paths
        files_ctx, _ = pack(prompt, files(paths), ledger.limits["max_context_bytes"])
    else:
        files_ctx = _load_files_context(file_paths)
    user_msg = prompt.strip() + ("\n\nSOURCE FILES:\n" + files_ctx if files_ctx else "")
    domain = routing.usage_domain(user_msg)
    payload_bytes = len(((system_prompt or CRITIC_SYSTEM) + user_msg).encode())
    mtok = max(512, min(int(max_tokens or DEFAULT_MAX_TOKENS), 8192))
    if ledger is not None:
        mtok = min(mtok, ledger.sizes["analysis"]) if ledger.stage == "panel" else ledger.sizes[ledger.stage]
    offset = int(os.environ.get("ORION_SLOT_OFFSET", "0") or 0) if slot_offset is None else slot_offset
    provs, active, standby_list = get_mode_pools(
        mode, max_models, domain=domain, payload_bytes=payload_bytes, offset=offset, output_tokens=mtok
    )
    if not active:
        return f"No accessible eligible models configured for mode {mode!r}."
    stop = threading.Event()
    standby_q = deque(standby_list)
    q_lock = threading.Lock()
    run_blocked_provs = set()

    def run_slot(slot_idx: int, initial_pair: Pair) -> dict[str, Any]:
        cur = initial_pair
        trail = []
        for _ in range(MAX_HOPS_PER_SLOT):
            rem = deadline - time.monotonic()
            if rem <= 0 or stop.is_set():
                trail.append(f"{cur[0]}/{cur[1]} (deadline)")
                break
            p, m = cur
            try:
                tokens = mtok
                while True:
                    try:
                        with budget.attempt(f"{p}/{m}", payload_bytes, tokens) as cap:
                            txt = call_model(
                                p,
                                m,
                                provs[p],
                                user_msg,
                                timeout=min(PER_ATTEMPT_TIMEOUT, rem),
                                max_tokens=cap,
                                system_prompt=system_prompt,
                            )
                        break
                    except RuntimeError as exc:
                        rem = deadline - time.monotonic()
                        if (
                            str(exc)
                            not in ({"truncated_thinking", "truncated_output"} if ledger else {"truncated_thinking"})
                            or tokens != mtok
                            or tokens >= 8192
                            or rem <= 0
                            or stop.is_set()
                        ):
                            raise
                        tokens = min(8192, 2 * tokens)
                if stop.is_set():
                    break
                _mark_health(p, m, ok=True)
                return {"slot": slot_idx, "ok": True, "provider": p, "model": m, "text": txt, "hops": trail}
            except budget.Denied as exc:
                trail.append(f"request limit ({exc})")
                break
            except Exception as exc:
                if stop.is_set():
                    break
                err_s = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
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

    results: list[dict[str, Any]] = []
    slots=ledger.slots(len(active)) if ledger else len(active)
    pending = {budget.submit(_PANEL_WORKERS, run_slot, i + 1, pair) for i, pair in enumerate(active[:slots])}
    quorum = (slots * 3 + 4) // 5
    try:
        while pending:
            now = time.monotonic()
            enough = sum(bool(r["ok"]) for r in results) >= quorum
            limit = min(deadline, t0 + QUORUM_AFTER) if enough else deadline
            if now >= limit:
                break
            done, pending = wait(pending, timeout=limit - now, return_when=FIRST_COMPLETED)
            results.extend(f.result() for f in done)
    finally:
        stop.set()
        for f in pending:
            f.cancel()

    _flush_health()
    results.sort(key=lambda r: r["slot"])
    elapsed = time.monotonic() - t0
    ok_res = [r for r in results if r["ok"]]
    fail_res = [r for r in results if not r["ok"]]

    lines = [
        f"Red-Team completed (mode={mode}, files={len(file_paths) if isinstance(file_paths, list) else (1 if file_paths else 0)}): "
        f"{len(ok_res)}/{len(active)} models responded in {elapsed:.1f}s (max {MAX_HOPS_PER_SLOT} failover hops/slot, {len(standby_q)} standbys left)."
    ]
    if pending:
        lines.append(f"Stopped at quorum or deadline with {len(pending)} outstanding slots.")
    failover_log = [
        f"Slot {r['slot']}: {' -> '.join(r['hops'])} -> {r['provider']}/{r['model']} [OK]" for r in ok_res if r["hops"]
    ]
    failover_log += [f"Slot {r['slot']}: {' -> '.join(r['hops'])} [FAILED]" for r in fail_res]
    if failover_log:
        lines.append("\n### Auto-Failover Cascade (#11+)")
        lines.extend(f"- {x}" for x in failover_log)

    for r in ok_res:
        tag = " (failover)" if r["hops"] else ""
        content = re.sub(r"(?m)^### (?=\[\d+\])", "#### ", r["text"])
        lines.append(f"\n### [{r['slot']}] {r['provider']}/{r['model']}{tag}\n{content}")
    return "\n".join(lines)


def redteam_status_text() -> str:
    provs = load_providers()
    lines = [f"McCarthy V15 Red-Team — {len(provs)} accessible providers: {', '.join(sorted(provs.keys())) or 'none'}"]
    lines.append(
        f"Config: max_hops={MAX_HOPS_PER_SLOT}, per_attempt_timeout={int(PER_ATTEMPT_TIMEOUT)}s, deadline={int(OVERALL_DEADLINE)}s, max_tokens={DEFAULT_MAX_TOKENS}"
    )
    h = _load_health()
    lines.append(
        f"Health cache: {len(h['blocked_providers'])} 402-blocked providers, {len(h['blocked_models'])} 404-skipped models, {len(h['cooldown_models'])} cooled-down models"
    )
    for m in ("intelligence", "titan-max", "titan-gpu", "titan"):
        _, act, stb = get_mode_pools(m, max_models=10)
        act_str = ", ".join(f"{p}/{mid}" for p, mid in act) or "none"
        stb_str = ", ".join(f"{p}/{mid}" for p, mid in stb[:6]) + (
            f" ... (+{len(stb) - 6} more)" if len(stb) > 6 else ""
        )
        lines.append(f"\n[{m}] active({len(act)}): {act_str}\n[{m}] standby({len(stb)}): {stb_str or 'none'}")
    return "\n".join(lines)


TOOLS: list[dict[str, Any]] = [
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
                "mode": {
                    "type": "string",
                    "default": "intelligence",
                    "description": "Mode pool to use (intelligence, titan-max, titan-gpu, titan).",
                },
                "max_models": {
                    "type": "integer",
                    "default": 10,
                    "description": "Parallel critic slots (1-10, default 10).",
                },
                "file_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Source file paths to attach with line numbers.",
                },
                "max_tokens": {
                    "type": "integer",
                    "default": 4096,
                    "description": "Max output tokens per critic (default 4096).",
                },
            },
            "required": ["prompt"],
        },
    },
]


TOOLS.append(runtime.STATUS_TOOL)
TOOLS[1]["inputSchema"]["properties"].update(
    {
        "limits": adaptive.OPTIONS["limits"],
        "efficiency": {
            "type": "string",
            "enum": list(budget.PROFILES),
            "description": "Enable per-panel limits and return JSON containing report and usage. Omit both limits and efficiency for legacy text.",
        },
    }
)
TOOLS[1]["inputSchema"]["properties"]["background"] = {
    **runtime.BACKGROUND,
    "description": "Poll by job_id. Defaults to true for panels of 6+ slots. Set false for synchronous text.",
}


def handle_rpc(req: dict[str, Any]) -> dict[str, Any] | None:
    mid = req.get("id")
    method = req.get("method")
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "orion-redteam", "version": "15.0.0"},
            },
        }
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
            elif name == "orion_job_status":
                text = runtime.status(args)
            elif name == "run_redteam":

                def run() -> str:
                    return run_redteam_panel(
                        prompt=str(args.get("prompt", "")),
                        mode=str(args.get("mode", "intelligence")),
                        max_models=int(args.get("max_models", 10)),
                        file_paths=args.get("file_paths"),
                        max_tokens=int(args.get("max_tokens", DEFAULT_MAX_TOKENS)),
                    )

                def invoke() -> str:
                    if "efficiency" not in args and "limits" not in args:
                        return run()
                    ledger = budget.Ledger(args.get("efficiency", "balanced"), args.get("limits"))
                    ledger.stage = "panel"
                    with budget.scope(ledger):
                        report = run()
                    return json.dumps({"report": report, "usage": ledger.snapshot(final=True)}, ensure_ascii=False)

                text = (
                    json.dumps(runtime.JOBS.start(invoke))
                    if args.get("background", int(args.get("max_models", 10)) >= 6)
                    else invoke()
                )
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown tool: {name}"}}
            return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}]}}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
            }
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown method: {method}"}}


def main() -> None:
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
