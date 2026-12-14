#!/usr/bin/env python3
import concurrent.futures
import threading
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orion_web_gui as og
for _s in (sys.stdin, sys.stdout):
    hasattr(_s, 'reconfigure') and _s.reconfigure(encoding='utf-8', errors='replace')

_SWAP_LOCK = threading.Lock()

TOOLS = [
    {
        "name": "redteam_status",
        "description": "Show active $0/accessible Red-Team models, standby #11+ failover queue, and detected providers.",
        "inputSchema": {"type": "object", "properties": {}}
    },
    {
        "name": "run_redteam",
        "description": "Run parallel Red-Team review across up to 10 accessible ($0/owned) API-key models, auto-swapping to #11+ standby models on 402/429/errors.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Task, spec, code, or diff for the Red-Team panel to critique."},
                "mode": {"type": "string", "default": "intelligence"},
                "max_models": {"type": "integer", "default": 10}
            },
            "required": ["prompt"]
        }
    }
]


def resolve_endpoint(mid: str, store: dict, routes: dict = None):
    og.get_all_providers()
    pid = (routes or {}).get(mid)
    if not pid or pid not in store:
        for cand_pid, entry in store.items():
            if isinstance(entry, dict) and mid in (entry.get("models") or []):
                pid = cand_pid
                break
    if not pid or pid not in store:
        prefix = mid.split("/", 1)[0] if "/" in mid else ""
        alias = {"google": "google_gemini", "anthropic": "anthropic", "openai": "openai", "xai": "xai", "deepseek": "deepseek", "mistral": "mistral", "groq": "groq", "cerebras": "cerebras", "sambanova": "sambanova", "nvidia_nim": "nvidia_nim", "together": "together", "fireworks": "fireworks", "dashscope": "dashscope", "alibaba": "dashscope", "moonshot": "moonshot", "zhipu": "zhipu", "minimax": "minimax", "cohere": "cohere", "local": "ollama"}
        pid = "openrouter" if (":free" in mid and "openrouter" in store) else alias.get(prefix, prefix)
    if pid not in store and "openrouter" in store:
        pid = "openrouter"
    entry = store.get(pid)
    meta = og.PROVIDER_MAP.get(pid)
    if not entry or not meta:
        return None, None, None
    base = (entry.get("base_url") or meta["base"]).rstrip("/")
    api_model = mid if (pid in og.ROUTER_PROVIDERS or pid in ("nvidia_nim", "groq")) else (mid.split("/", 1)[1] if mid.startswith(f"{pid}/") or mid.startswith("google/") else mid)
    return pid, base, (entry.get("api_key", ""), api_model)

def call_model(mid: str, prompt: str, store: dict):
    pid, base, info = resolve_endpoint(mid, store)
    if not pid:
        return False, "No saved API key for model"
    key, api_model = info
    sys_msg = "You are a strict Red-Team reviewer. List concrete bugs, security flaws, edge cases, or say PASS concisely (max 120 words)."
    try:
        if og.PROVIDER_MAP[pid]["style"] == "anthropic":
            body = json.dumps({
                "model": api_model, "max_tokens": 1200, "system": sys_msg,
                "messages": [{"role": "user", "content": prompt}],
            }).encode()
            hdrs = {"x-api-key": key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"}
            u = f"{base}/messages"
        else:
            body = json.dumps({
                "model": api_model, "max_tokens": 1200, "temperature": 0.2,
                "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}],
            }).encode()
            hdrs = {"Content-Type": "application/json", "User-Agent": "Orion-V9-RedTeam/1.0"}
            if key:
                hdrs["Authorization"] = f"Bearer {key}"
            u = f"{base}/chat/completions"
        req = urllib.request.Request(u, data=body, headers=hdrs, method="POST")
        with urllib.request.urlopen(req, timeout=40) as r:
            res = json.loads(r.read().decode("utf-8", errors="ignore"))
        if og.PROVIDER_MAP[pid]["style"] == "anthropic":
            txt = "".join(b.get("text", "") for b in res.get("content", []) if isinstance(b, dict))
        else:
            msg = (res.get("choices") or [{}])[0].get("message") or {}; txt = (msg.get("content") or msg.get("reasoning_content") or "").strip()
        return (True, txt.strip()[:1500]) if txt.strip() else (False, "Empty response")
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', errors='ignore')[:120]}"
    except Exception as exc:
        return False, str(exc)[:120]


def run_redteam(args: dict) -> str:
    prompt = args["prompt"]
    mode = args.get("mode", "intelligence")
    max_m = max(1, min(10, int(args.get("max_models", 10))))
    store = og.read_providers_store(include_env=True)
    mm = og.read_mode_models().get(mode) or {}
    active = [m for m in (mm.get("active_10") or []) if m and m != "native/gemini-4-hydrogen"][:max_m]
    if not active:
        return "No accessible free/owned LLM models available. Add a free OpenRouter, Gemini, Groq, Cerebras, or Ollama key in http://127.0.0.1:50889."
    results, swaps = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(5, len(active))) as ex:
        futs = {ex.submit(call_model, m, prompt, store): m for m in active}
        for fut, mid in futs.items():
            ok, out = fut.result()
            if ok:
                results.append(f"### {mid}\n{out}")
            else:
                with _SWAP_LOCK:
                    sw = og.swap_failed_model(mode, mid, out)
                if sw.get("ok"):
                    nxt = None
                    for item in reversed(sw["entry"].get("failed", [])):
                        if item.get("model") == mid:
                            nxt = item.get("replaced_by")
                            break
                    if nxt:
                        ok2, out2 = call_model(nxt, prompt, store)
                        swaps.append(f"{mid} ({out}) -> {nxt} ({'OK' if ok2 else out2})")
                        if ok2:
                            results.append(f"### {nxt} (Failover from {mid})\n{out2}")
                else:
                    swaps.append(f"{mid} failed ({out}); no standby left")
    header = f"Red-Team completed: {len(results)}/{len(active)} models responded."
    if swaps:
        header += "\nAuto-Failovers (#11+):\n- " + "\n- ".join(swaps)
    return header + "\n\n" + ("\n\n".join(results) if results else "All models failed or hit rate limits.")


def status_text() -> str:
    store = og.read_providers_store(include_env=True)
    mm = og.read_mode_models()
    lines = [f"Detected providers: {sorted(store.keys())}", "Tier mode: Free ($0 / :free + free-tier providers) only"]
    for m in ("intelligence", "titan-max"):
        e = mm.get(m) or {}
        lines.append(f"{m}: active({len(e.get('active_10', []))})={e.get('active_10', [])} | standby({len(e.get('standby', []))})={e.get('standby', [])[:5]}")
    return "\n".join(lines)


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    rid, method = req.get("id"), req.get("method")
    if method == "initialize":
        res = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "orion-redteam", "version": "1.0.0"}}
    elif method == "tools/list":
        res = {"tools": TOOLS}
    elif method == "tools/call":
        p = req.get("params", {})
        txt = status_text() if p.get("name") == "redteam_status" else run_redteam(p.get("arguments", {}))
        res = {"content": [{"type": "text", "text": txt}]}
    elif rid is None:
        continue
    else:
        res = {}
    if rid is not None:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": rid, "result": res}) + "\n")
        sys.stdout.flush()
