#!/usr/bin/env python3
"""HyperDive V35.5 and McCarthy V15. Adaptive routing with per-model budgets and fallback."""
import base64, json, os, re, shutil, subprocess, tempfile, threading, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import httpx
except ImportError:
    httpx = None

from hyperdive_telemetry import TELEMETRY
from mccarthy_cathy_ranker import CATHY, CathyRanker, thinking
from mccarthy_provider_bridge import ProviderBridge
from hyperdive_speed import SPEED_CTRL, CURSOR_CTRL, CDP_CTRL

SANDBASE_BASE_URL = "https://api.sandbase.ai/v1"


def load_hyperdive_env() -> None:
    for ef in (
        Path.home() / ".hyperdive" / "hyperdive.env",
        Path.home() / ".titan-verify" / "hyperdive.env",
        Path(__file__).resolve().parent / "hyperdive.env",
    ):
        if ef.is_file():
            for ln in ef.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
                ln = ln.strip()
                if ln and not ln.startswith("#") and "=" in ln:
                    k, v = ln.split("=", 1)
                    k, v = k.strip(), v.strip().strip('"').strip("'")
                    if k and v:
                        os.environ.setdefault(k, v)


load_hyperdive_env()

import socket as _hd_sock
if not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("HYPERDIVE_PREFER_IPV4", "1") != "0":
    _hd_orig_gai = _hd_sock.getaddrinfo
    def _hd_ipv4_first_gai(host, port, family=0, type=0, proto=0, flags=0):
        if family == _hd_sock.AF_UNSPEC:
            try:
                res = _hd_orig_gai(host, port, _hd_sock.AF_INET, type, proto, flags)
                if res:
                    return res
            except OSError:
                pass
        return _hd_orig_gai(host, port, family, type, proto, flags)
    _hd_sock.getaddrinfo = _hd_ipv4_first_gai


def _extract_json_obj(txt: str) -> Optional[Dict[str, Any]]:
    dec = json.JSONDecoder()
    # Start from the rightmost object, then widen out of nested tool arguments.
    best = None
    right = -1
    for pos in reversed([m.start() for m in re.finditer(r"\{", txt or "")]):
        try:
            obj, end = dec.raw_decode(txt, pos)
        except (ValueError, RecursionError):
            continue
        if isinstance(obj, dict) and end > right:
            best, right = obj, end
    if best is not None:
        return best
    # Recover clean coordinate/boolean JSON truncated right before closing brace
    # (e.g. `{"found":true,"x":453,"y":108` from thinking models hitting output token limit).
    s = str(txt or "").strip()
    m_xy = re.search(r'"found"\s*:\s*(true|false)(?:[^}]*?"x"\s*:\s*(\d+(?:\.\d+)?))?(?:[^}]*?"y"\s*:\s*(\d+(?:\.\d+)?))?', s, re.I)
    if m_xy:
        found = m_xy.group(1).lower() == "true"
        if not found:
            return {"found": False}
        if m_xy.group(2) is not None and m_xy.group(3) is not None:
            return {"found": True, "x": float(m_xy.group(2)), "y": float(m_xy.group(3))}
    return None


def gemini_http_options(**kw):
    from google.genai import types
    return types.HttpOptions(timeout=15000, retry_options=types.HttpRetryOptions(attempts=1), **kw)


def _codex_bin() -> Optional[str]:
    for cand in (shutil.which("codex"), str(Path.home() / ".npm-global/bin/codex"), "/usr/local/bin/codex"):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _codex_logged_in() -> bool:
    auth = Path.home() / ".codex" / "auth.json"
    if not auth.is_file() or not _codex_bin():
        return False
    try:
        data = json.loads(auth.read_text(encoding="utf-8", errors="ignore"))
        toks = data.get("tokens") or {}
        return bool(toks.get("access_token") or toks.get("refresh_token") or data.get("OPENAI_API_KEY"))
    except Exception:
        return False


class SmartModelRouter:
    def __init__(self, bridge=None, ranker=None):
        self._explicit_bridge = bridge is not None
        self._init_pytest = os.environ.get("PYTEST_CURRENT_TEST", "")
        self.bridge = bridge or ProviderBridge()
        self.cathy = ranker or CathyRanker()
        self.turn = threading.local()
        self._lock = threading.Lock()
        self._cooldown_until: Dict[str, float] = {}
        self._max_cooldown_s: float = 45.0
        self._gemini_client = None
        self._http = httpx.Client(timeout=15.0, limits=httpx.Limits(max_connections=10, max_keepalive_connections=6)) if httpx else None
        self.last_model_used: str = ""
        self.last_latency_ms: float = 0.0
        self.telemetry = ("", "", 0.0)


    def _bridge_inventory(self):
        pt = os.environ.get("PYTEST_CURRENT_TEST", "") or getattr(self, "_init_pytest", "")
        if pt and not getattr(self, "_explicit_bridge", False) and "cathy" not in pt.lower():
            return []
        return self.bridge.inventory()

    def _bridge_online(self) -> bool:
        pt = os.environ.get("PYTEST_CURRENT_TEST", "") or getattr(self, "_init_pytest", "")
        if pt and not getattr(self, "_explicit_bridge", False) and "cathy" not in pt.lower():
            return False
        return bool(self.bridge.online)

    def _route(self, level, purpose, image=False, prompt="", history=None):
        self.turn.jpeg_size=None
        low_bw=os.getenv("HYPERDIVE_LOW_BANDWIDTH","0")=="1"
        vision=purpose=="vision"
        lane=SPEED_CTRL.mode
        if not vision:
            pref=os.getenv("HYPERDIVE_THINK_MODE","auto").lower()
            lane="brain_"+(pref if pref in ("fast","deep") else "auto")
        elif re.search(r"verified|verification|popup|delivered|reached_required|focused",prompt,re.I):
            lane="verify"
        elif CDP_CTRL.is_cdp(): lane="cdp"
        elif CURSOR_CTRL.is_purecursor() and lane=="fast": lane="purecursor"
        if low_bw and lane not in ("brain_deep","verify"): lane="low_bandwidth"
        caps=["chat"]
        if image: caps.append("vision")
        if purpose=="tools": caps.append("tools")
        r=0
        for event in reversed(history or ()):
            if event.get("role")=="tool":
                result=event.get("result") or {}
                if not isinstance(result,dict) or (result.get("ok") and result.get("reached_required",True)): break
                r+=1
        signals=dict(requested=level if level in ("MINIMAL","LOW","MEDIUM","HIGH","MAX") else "LOW",
                     rung=r,steps=sum(1 for e in (history or []) if e.get("role")=="tool")+1,
                     compound="anchor" in prompt.lower(),ambiguous="ambiguous" in prompt.lower(),
                     contradiction="contradictory" in prompt.lower(),destructive=level=="MAX")
        try: jitter=float(os.getenv("HYPERDIVE_JITTER_MS","0"))
        except ValueError: jitter=0.
        rows=self._bridge_inventory()
        self.turn.gateway=bool(rows) or self._bridge_online()
        if self.turn.gateway:
            # Provider names are namespaced to avoid accidental direct-SDK dispatch.
            active=self.cathy.rank(lane,rows,capabilities=caps,low_bandwidth=low_bw,jitter=jitter,**signals)
            if vision and not active:
                self.cathy.rank(lane,[],degraded=True)
            self.turn.level=self.cathy.last.effort
            return [("studio/"+pid,m) for pid,m in active]
        legacy=list(self.get_cascade(thinking_level=level))
        # Legacy environment chains have no capability directory. Preserve their documented
        # intra-provider model order when Studio is unreachable.
        self.cathy.rank(lane,[{"provider":pid,"model":m} for pid,m in legacy],**signals)
        self.turn.level=level
        return legacy

    def _chat(self, provider, model, messages, **options):
        if provider.startswith("studio/"):
            options.pop("fast_no_think",None)
            return self.bridge.complete(provider[7:],model,messages,thinking=self.turn.level,**options)
        return self._call_sandbase(model,messages,**options)

    def _record(self, level, provider, model_id, ms):
        size=getattr(self.turn,"jpeg_size",None)
        scores={"bw":100/(1+size/65536)} if size else {}
        self.cathy.observe(provider.removeprefix("studio/"),model_id,ms=ms,**scores)
        model = f"{provider}:{model_id}"
        lane = "Fast" if level in ("LOW", "MINIMAL") else "Deep"
        with self._lock:
            self.last_model_used, self.last_latency_ms = model, ms
            self.telemetry = (lane, model_id, ms)
        TELEMETRY.record("model", ok=True, model=model, tier=lane, ms=ms)
        return model

    def warm_connections(self) -> None:
        """Background DNS/TLS pre-warm so the first live request skips cold handshake lag."""
        def _warm():
            if self._bridge_inventory() or self._bridge_online(): return
            if self._http is not None and self._sandbase_key():
                try:
                    self._http.head(SANDBASE_BASE_URL, timeout=3.0)
                except Exception:
                    pass
            try:
                if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
                    self._get_gemini_client()
            except Exception:
                pass
        threading.Thread(target=_warm, name="hyperdive-tls-warm", daemon=True).start()

    def _get_gemini_client(self):
        with self._lock:
            if self._gemini_client is None:
                from google import genai
                key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
                if not key:
                    raise RuntimeError("GEMINI_API_KEY missing")
                self._gemini_client = genai.Client(api_key=key, http_options=gemini_http_options())
            return self._gemini_client

    def _sandbase_key(self) -> str:
        return (os.environ.get("SANDBASE_API_KEY") or "").strip()

    def _raw_chain(self, thinking_level: str = "LOW") -> List[Tuple[str, str]]:
        lvl = str(thinking_level or "LOW").upper()
        gemini = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        helium = [("gemini", "gemini-helium")] if gemini else []
        sb = [("sandbase", "deepseek/deepseek-v4.1-flash-1214")] if self._sandbase_key() else []
        if lvl in ("MINIMAL", "LOW"):
            flash = [("gemini", m) for m in ("gemini-3.5-flash-lite", "gemini-3.8-flash")] if gemini else []
            return flash + sb + helium
        models = ("gpt-6.1-terra", "gpt-6.3-astra", "gpt-6.2-sol")
        return ([("codex", m) for m in models] if _codex_logged_in() else []) + helium + sb

    def get_cascade(self, thinking_level: str = "LOW") -> List[Tuple[str, str]]:
        chain = self._raw_chain(thinking_level)
        now = time.monotonic()
        with self._lock:
            return [(p, m) for p, m in chain if self._cooldown_until.get(f"{p}:{m}", 0.0) <= now]

    def _rescue_candidates(self, thinking_level: str, already_tried: set) -> List[Tuple[str, str]]:
        """Last-resort candidates if primary cascade is empty or exhausted (never die silently!)."""
        lvl = str(thinking_level or "LOW").upper()
        gemini = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        if getattr(self.turn,"gateway",False): return []
        extras: List[Tuple[str, str]] = []
        if lvl not in ("MINIMAL", "LOW"):
            # Deep lane rescue: fall back to fast Gemini Flash models before giving up
            if gemini:
                extras.extend([("gemini", "gemini-3.8-flash"), ("gemini", "gemini-3.5-flash-lite")])
        else:
            # Fast lane rescue: try fastest Codex model only if all HTTP models failed
            if _codex_logged_in():
                extras.append(("codex", "gpt-6-luna"))
        now = time.monotonic()
        out: List[Tuple[str, str]] = []
        with self._lock:
            for pair in extras:
                if pair not in already_tried and self._cooldown_until.get(f"{pair[0]}:{pair[1]}", 0.0) <= now:
                    out.append(pair)
            if not out:
                # Pick the single soonest-expiring model from primary chain if ALL breakers tripped
                pool = [m for m in self._raw_chain(lvl) if m not in already_tried]
                if pool:
                    pool.sort(key=lambda m: self._cooldown_until.get(f"{m[0]}:{m[1]}", 0.0))
                    out.append(pool[0])
        return out

    def _trip_breaker(self, provider: str, model_id: str, err_msg: str) -> None:
        key = f"{provider}:{model_id}"
        TELEMETRY.record("model", ok=False, model=key, error="Route failed")
        msg = err_msg.lower()
        _in_test = bool(os.environ.get("PYTEST_CURRENT_TEST"))
        secs = (
            300.0 if any(k in msg for k in ("400", "404", "not found", "invalid model", "401", "402", "unsupported", "access"))
            else (65.0 if any(k in msg for k in ("429", "rate", "quota", "limit"))
            else (4.0 if (not _in_test and any(k in msg for k in ("name resolution", "dns", "timeout", "temporary failure", "timed out", "connection reset")))
            else (6.0 if (not _in_test and any(k in msg for k in ("503", "unavailable")))
            else 30.0)))
        )
        self.cathy.observe(provider.removeprefix("studio/"),model_id,ok=False,cooldown=secs)
        with self._lock:
            self._cooldown_until[key] = time.monotonic() + secs

    def _call_codex(self, model_id: str, prompt: str, jpeg_bytes: Optional[bytes] = None, effort: str = "low", timeout_s: float = 25.0) -> str:
        cbin = _codex_bin()
        if not cbin:
            raise RuntimeError("codex CLI not installed")
        img_path = out_path = None
        try:
            fd_out, out_path = tempfile.mkstemp(prefix="hd_cdx_", suffix=".txt")
            os.close(fd_out)
            # Pipe prompt via stdin (input=prompt) so variadic `-i <FILE>...` NEVER eats the prompt!
            cmd = [cbin, "exec", "-m", model_id, "-c", 'approval_policy="never"', "-c", f'model_reasoning_effort="{effort}"', "-s", "read-only", "--skip-git-repo-check", "-o", out_path]
            if jpeg_bytes:
                fd_img, img_path = tempfile.mkstemp(prefix="hd_img_", suffix=".jpg")
                with os.fdopen(fd_img, "wb") as image:
                    image.write(jpeg_bytes)
                cmd.extend(["-i", img_path])
            p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout_s, cwd="/tmp")
            txt = Path(out_path).read_text(encoding="utf-8", errors="ignore").strip() if os.path.isfile(out_path) else ""
            if not txt:
                txt = (p.stdout or "").strip()
            if p.returncode != 0:
                raise RuntimeError(f"Codex({model_id}): {(p.stderr or p.stdout or '')[:200]}")
            if not txt:
                raise RuntimeError(f"Codex({model_id}) empty")
            return txt
        finally:
            for fp in (img_path, out_path):
                if fp:
                    try: os.unlink(fp)
                    except Exception: pass

    def _call_sandbase(self, model_id: str, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, json_mode: bool = False, fast_no_think: bool = False, max_tokens: int = 1024, timeout_s: float = 9.0) -> Dict[str, Any]:
        api_key = self._sandbase_key()
        if not api_key:
            raise RuntimeError("SANDBASE_API_KEY missing")
        payload: Dict[str, Any] = {"model": model_id, "messages": messages, "temperature": 0.0, "max_tokens": max(1024, max_tokens)}
        if fast_no_think:
            payload["reasoning"] = False
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if json_mode and not tools:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        url = f"{SANDBASE_BASE_URL}/chat/completions"
        if self._http is not None:
            r = self._http.post(url, headers=headers, json=payload, timeout=timeout_s)
            if r.status_code >= 400:
                raise RuntimeError(f"SandBase HTTP {r.status_code}: {r.text[:200]}")
            return r.json()
        import urllib.request
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))


    def stream_gemini_actions(self, model_id: str, contents: Any, cfg_kw: Dict[str, Any], thinking_level: str = "MINIMAL"):
        """Yield incremental Gemini chunks as soon as tokens arrive for concurrent execution."""
        from google.genai import types
        kw = dict(cfg_kw)
        kw.pop("thinking_config", None)
        kw.pop("thinkingConfig", None)
        if str(thinking_level or "").upper() in ("NONE", "MINIMAL", "LOW") and "flash" in str(model_id).lower():
            try:
                kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
            except Exception:
                pass
        client = self._get_gemini_client()
        for chunk in client.models.generate_content_stream(
            model=model_id, contents=contents, config=types.GenerateContentConfig(**kw)
        ):
            yield chunk

    def _call_gemini_safe(self, model_id: str, contents: Any, cfg_kw: Dict[str, Any], thinking_level: str):
        from google.genai import types
        kw = dict(cfg_kw)
        kw.pop("thinking_config", None)
        kw.pop("thinkingConfig", None)
        if model_id == "gemini-helium":
            kw["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
        elif str(thinking_level or "").upper() in ("NONE", "MINIMAL", "LOW") and "flash" in str(model_id).lower():
            try:
                kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
            except Exception:
                pass
        try:
            return self._get_gemini_client().models.generate_content(
                model=model_id, contents=contents, config=types.GenerateContentConfig(**kw))
        except Exception as exc:
            if "400" in str(exc) and ("response_mime_type" in kw or "thinking_config" in kw):
                kw.pop("thinking_config", None)
                kw.pop("response_mime_type", None)
                return self._get_gemini_client().models.generate_content(
                    model=model_id, contents=contents, config=types.GenerateContentConfig(**kw))
            raise

    def vision_json(self, prompt: str, jpeg_bytes: Optional[bytes] = None, thinking_level: str = "MINIMAL", timeout_s: float = 7.5, max_tokens: int = 200, *, strict: bool = False) -> Tuple[Dict[str, Any], str, float]:
        last_err = None
        tight = timeout_s < 1.5
        deadline = time.monotonic() + (timeout_s if (tight or strict) else max(timeout_s * 2.2, 16.0))
        lvl = str(thinking_level or "MINIMAL").upper()
        is_fast = lvl in ("MINIMAL", "LOW")

        tried = set()
        candidates = self._route(lvl,"vision",bool(jpeg_bytes),prompt)
        self.turn.jpeg_size=len(jpeg_bytes or b"")
        lvl=self.turn.level
        first=None
        if not candidates and not strict and not tight:
            candidates = self._rescue_candidates(lvl, tried)

        idx = 0
        while idx < len(candidates):
            provider, model_id = candidates[idx]
            idx += 1
            tried.add((provider, model_id))
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Vision deadline elapsed")
                per_call_s = remaining if (tight or strict) else min(remaining, max(timeout_s, 20.0 if provider == "codex" else 12.5))
                t_m = time.perf_counter()
                if provider == "codex":
                    # Use medium effort for vision JSON even on HIGH so Astra finishes reliably within budget
                    eff = "low" if is_fast else "medium"
                    txt = self._call_codex(model_id, prompt + "\nIMPORTANT: Reply with ONLY the single raw JSON object, no prose and no tools.", jpeg_bytes=jpeg_bytes, effort=eff, timeout_s=per_call_s)
                elif provider == "gemini":
                    from google.genai import types
                    parts = [types.Part.from_text(text=prompt)]
                    if jpeg_bytes:
                        parts.append(types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"))
                    r = self._call_gemini_safe(model_id, [types.Content(role="user", parts=parts)], {"temperature": 0.0, "response_mime_type": "application/json", "max_output_tokens": max(1024 if model_id == "gemini-helium" else 512, max_tokens)}, thinking_level=lvl)
                    txt = (r.text or "").strip()
                else:
                    img_b64 = base64.b64encode(jpeg_bytes).decode("ascii") if jpeg_bytes else None
                    content: Any = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}", "detail": "high"}}] if img_b64 else prompt
                    data = self._chat(provider,model_id, [{"role": "user", "content": content}], json_mode=True, fast_no_think=is_fast, max_tokens=max(1024, max_tokens * 4), timeout_s=per_call_s)
                    msg = (data.get("choices") or [{}])[0].get("message") or {}
                    txt = msg.get("content") or msg.get("reasoning_content") or ""

                if (tight or strict) and time.monotonic() > deadline:
                    raise TimeoutError("Late vision response")
                parsed = _extract_json_obj(txt)
                if parsed is None:
                    raise ValueError("Non-JSON vision output")
                if parsed.get("found") is True and any(type(parsed.get(a)) not in (int,float)
                       or not 0<=parsed[a]<=1000 for a in ("x","y")):
                    raise ValueError("Coordinate outside ruler")
                if self.turn.gateway and lvl=="MAX":
                    if first is None:
                        first=parsed
                        continue
                    if any(first.get(k)!=parsed.get(k) for k in ("found","ok","verified","focused","reached_required","submitted")) or (
                        parsed.get("found") and any(abs(first[a]-parsed[a])>12 for a in ("x","y"))):
                        raise ValueError("Independent checks disagree")
                ms = round((time.perf_counter() - t_m) * 1000.0, 1)
                used = self._record(lvl, provider, model_id, ms)
                return parsed, used, ms
            except Exception as exc:
                last_err = exc
                if not (isinstance(exc, TimeoutError) and tight):
                    self._trip_breaker(provider, model_id, str(exc))
                if strict:
                    raise
                if tight and (isinstance(exc, TimeoutError) or time.monotonic() >= deadline):
                    raise TimeoutError("Vision timed out") from exc
                # Append rescue candidates ONLY once primary cascade is completely exhausted and budget remains
                if idx == len(candidates) and not tight and time.monotonic() < deadline - 1.5:
                    candidates.extend(self._rescue_candidates(lvl, tried))
        raise RuntimeError(f"All vision models failed: {last_err}")

    def plan_strategy(self, goal: str, context_summary: str = "", jpeg_bytes: Optional[bytes] = None, timeout_s: float = 6.0) -> Tuple[Optional[Dict[str, Any]], str, float]:
        """Dual-Brain Upfront Strategist: uses a fast high-reasoning HTTPS model (Gemini 3.8 Flash /
        3.5 Flash-Lite / Helium / DeepSeek, NEVER slow 20s CLI) ONCE before multi-step execution
        to produce a crisp sub-goal checklist & direct web/URL queries in ~1.5-2.5s.
        """
        prompt = (
            "You are HyperDive's fast Reasoning Strategist. Given the user's multi-step goal and current screen, "
            "produce a minimal, decisive execution blueprint with ZERO redundant steps.\n"
            "Rules:\n"
            "- If the goal needs external facts (recipe ingredients, prices, docs, specs), list 1 crisp `web_queries` string so the executor fetches real text in <1s via hyperdive_web_search instead of opening search tabs.\n"
            "- Break the work into 2-10 concrete, verifiable `steps` (each step is a clear milestone, e.g. 'Fetch recipe ingredients', 'Add cocoa powder to cart').\n"
            "- Infer locale/domain from the live screen context if visible; never assume a hardcoded region.\n"
            f"GOAL: {goal}\n"
            f"CONTEXT: {context_summary[:900]}\n"
            'Return JSON ONLY: {"steps": ["..."], "web_queries": ["..."], "notes": "1-sentence execution tip"}'
        )
        candidates: List[Tuple[str, str]] = []
        if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
            candidates.extend([("gemini", "gemini-3.8-flash"), ("gemini", "gemini-3.5-flash-lite"), ("gemini", "gemini-helium")])
        if self._sandbase_key():
            candidates.append(("sandbase", "deepseek/deepseek-v4.1-flash-1214"))

        preferred=self._route("LOW","plan",bool(jpeg_bytes),goal)
        if self.turn.gateway: candidates=preferred
        now_m = time.monotonic()
        for provider, model_id in candidates:
            if self._cooldown_until.get(f"{provider}:{model_id}", 0.0) > now_m:
                continue
            try:
                t0 = time.perf_counter()
                if provider == "gemini":
                    from google.genai import types
                    parts = [types.Part.from_text(text=prompt)]
                    if jpeg_bytes:
                        parts.append(types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"))
                    r = self._call_gemini_safe(
                        model_id,
                        [types.Content(role="user", parts=parts)],
                        {"temperature": 0.0, "response_mime_type": "application/json", "max_output_tokens": 512},
                        thinking_level="LOW",
                    )
                    txt = (r.text or "").strip()
                else:
                    content = prompt
                    if jpeg_bytes and provider.startswith("studio/"):
                        content = [{"type":"text","text":prompt},{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+base64.b64encode(jpeg_bytes).decode("ascii")}}]
                    data = self._chat(
                        provider, model_id,
                        [{"role": "user", "content": content}],
                        json_mode=True,
                        fast_no_think=True,
                        max_tokens=1024,
                        timeout_s=timeout_s,
                    )
                    msg = (data.get("choices") or [{}])[0].get("message") or {}
                    txt = msg.get("content") or msg.get("reasoning_content") or ""
                parsed = _extract_json_obj(txt)
                if isinstance(parsed, dict) and (parsed.get("steps") or parsed.get("web_queries")):
                    ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    used = self._record("MEDIUM", provider, model_id, ms)
                    return parsed, used, ms
            except Exception as exc:
                self._trip_breaker(provider, model_id, str(exc))
                continue
        return None, "", 0.0

    def autopilot_step(self, history: List[Dict[str, Any]], openai_tools: List[Dict[str, Any]], gemini_tools: Any, thinking_level: str = "LOW") -> Tuple[str, List[Dict[str, Any]], str, float]:
        last_err = None
        lvl = str(thinking_level or "LOW").upper()
        is_fast = lvl in ("MINIMAL", "LOW")

        tried = set()
        candidates = self._route(lvl,"tools",any(h.get("jpeg") for h in history),history=history)
        lvl=self.turn.level
        if not candidates:
            candidates = self._rescue_candidates(lvl, tried)

        idx = 0
        while idx < len(candidates):
            provider, model_id = candidates[idx]
            idx += 1
            tried.add((provider, model_id))
            try:
                t0 = time.perf_counter()
                if provider == "codex":
                    tool_summaries = [f"- {t['function']['name']}({', '.join((t['function'].get('parameters') or {}).get('properties', {}).keys())})" for t in openai_tools]
                    conv_lines, latest_jpg = [], None
                    for h in history[:2] + history[max(2, len(history) - 8):]:
                        if h.get("jpeg"):
                            latest_jpg = h["jpeg"]
                        r = h["role"]
                        if r in ("system", "user"):
                            conv_lines.append(f"[{r.upper()}] {h.get('text', '')}")
                        elif r == "assistant":
                            clean_tcs = [{"name": tc["name"], "args": tc.get("args", {})} for tc in (h.get("tool_calls") or [])]
                            conv_lines.append(f"[ASSISTANT] {h.get('text', '')[:160]} calls={json.dumps(clean_tcs)[:300]}")
                        elif r == "tool":
                            conv_lines.append(f"[TOOL:{h.get('tool_name')}] {json.dumps(h.get('result'), default=str)[:450]}")
                    cdx_prompt = (
                        "Pick the next HyperDive tool call(s). Do NOT run shell commands yourself.\nTOOLS:\n" + "\n".join(tool_summaries) +
                        "\nSTATE:\n" + "\n".join(conv_lines) +
                        '\nReturn JSON ONLY: {"done": false, "tool_calls": [{"name": "...", "args": {...}}], "final_answer": ""}'
                    )
                    raw = self._call_codex(model_id, cdx_prompt, jpeg_bytes=latest_jpg, effort=("low" if is_fast else ("high" if lvl == "HIGH" else "medium")), timeout_s=35.0)
                    parsed = _extract_json_obj(raw)
                    if parsed is None or (parsed.get("done") is not True and not parsed.get("tool_calls")):
                        raise ValueError(f"Codex non-JSON: {raw[:90]}")
                    fcs = [] if parsed.get("done") is True else [{"id": f"cdx_{int(time.time()*1000)}_{ci}", "name": str(tc["name"]), "args": dict(tc.get("args") or {})} for ci, tc in enumerate(parsed.get("tool_calls") or []) if isinstance(tc, dict) and tc.get("name")]
                    ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    used = self._record(lvl, provider, model_id, ms)
                    return str(parsed.get("final_answer") or "").strip(), fcs, used, ms

                elif provider == "gemini":
                    from google.genai import types
                    contents, sys_txt = [], ""
                    keep_imgs = set([i for i, h in enumerate(history) if h.get("jpeg")][-2:])
                    unsigned_tool_turn = False
                    for h_idx, h in enumerate(history):
                        role = h["role"]
                        if role == "system":
                            sys_txt = h.get("text", "")
                        elif role == "user":
                            unsigned_tool_turn = False
                            parts = ([types.Part.from_text(text=h["text"])] if h.get("text") else []) + ([types.Part.from_bytes(data=h["jpeg"], mime_type="image/jpeg")] if h.get("jpeg") and h_idx in keep_imgs else [])
                            if parts:
                                contents.append(types.Content(role="user", parts=parts))
                        elif role == "assistant":
                            tcs = h.get("tool_calls") or []
                            has_sigs = bool(tcs) and all(tc.get("_thought_sig") is not None for tc in tcs)
                            if tcs and not has_sigs:
                                unsigned_tool_turn = True
                                summary = "; ".join(f"{tc['name']}({json.dumps(tc.get('args', {}), default=str)[:140]})" for tc in tcs)
                                parts = [types.Part.from_text(text=f"[Executed prior tool calls: {summary}]")]
                                contents.append(types.Content(role="model", parts=parts))
                            else:
                                unsigned_tool_turn = False
                                parts = [types.Part.from_text(text=h["text"])] if h.get("text") else []
                                for tc in tcs:
                                    p_kw: Dict[str, Any] = {"function_call": types.FunctionCall(name=tc["name"], args=tc["args"])}
                                    if tc.get("_thought_sig") is not None:
                                        p_kw["thought_signature"] = tc["_thought_sig"]
                                    parts.append(types.Part(**p_kw))
                                if parts:
                                    contents.append(types.Content(role="model", parts=parts))
                        elif role == "tool":
                            if unsigned_tool_turn:
                                txt_res = f"[Tool result {h.get('tool_name')}]: {json.dumps(h.get('result'), default=str)[:2200]}"
                                parts = [types.Part.from_text(text=txt_res)] + ([types.Part.from_bytes(data=h["jpeg"], mime_type="image/jpeg")] if h.get("jpeg") and h_idx in keep_imgs else [])
                                if contents and contents[-1].role == "user":
                                    contents[-1].parts.extend(parts)
                                else:
                                    contents.append(types.Content(role="user", parts=parts))
                            else:
                                parts = [types.Part(function_response=types.FunctionResponse(name=h["tool_name"], response=h["result"]))] + ([types.Part.from_bytes(data=h["jpeg"], mime_type="image/jpeg")] if h.get("jpeg") and h_idx in keep_imgs else [])
                                if contents and contents[-1].role == "user" and any(getattr(p, "function_response", None) for p in (contents[-1].parts or [])):
                                    contents[-1].parts.extend(parts)
                                else:
                                    contents.append(types.Content(role="user", parts=parts))
                    cfg_kw: Dict[str, Any] = {"temperature": 0.0, "tools": gemini_tools}
                    if sys_txt:
                        cfg_kw["system_instruction"] = sys_txt
                    resp = self._call_gemini_safe(model_id, contents, cfg_kw, thinking_level=lvl)
                    cand = resp.candidates[0].content
                    txt = "\n".join(p.text for p in (cand.parts or []) if getattr(p, "text", None) and not getattr(p, "thought", False)).strip()
                    fcs = []
                    for ci, p in enumerate(cand.parts or []):
                        if getattr(p, "function_call", None):
                            fc_entry: Dict[str, Any] = {
                                "id": f"call_{int(time.time()*1000)}_{ci}",
                                "name": p.function_call.name,
                                "args": dict(p.function_call.args or {}),
                            }
                            sig = getattr(p, "thought_signature", None)
                            if sig is not None:
                                fc_entry["_thought_sig"] = sig
                            fcs.append(fc_entry)
                    ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    used = self._record(lvl, provider, model_id, ms)
                    return txt, fcs, used, ms

                else:
                    msgs, pending_imgs = [], []
                    keep_imgs = set([i for i, h in enumerate(history) if h.get("jpeg")][-2:])
                    for h_idx, h in enumerate(history):
                        role = h["role"]
                        if role == "system":
                            msgs.append({"role": "system", "content": h.get("text", "")})
                        elif role == "user":
                            if h.get("jpeg") and h_idx in keep_imgs:
                                msgs.append({"role": "user", "content": [{"type": "text", "text": h.get("text", "")}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(h['jpeg']).decode('ascii')}", "detail": "high"}}]})
                            else:
                                msgs.append({"role": "user", "content": h.get("text", "")})
                        elif role == "assistant":
                            tcs = h.get("tool_calls") or []
                            rc = str(h.get("reasoning_content") or (tcs[0].get("_reasoning") if tcs else "") or "")
                            m_obj: Dict[str, Any] = {"role": "assistant", "content": h.get("text") or ""}
                            if tcs:
                                m_obj["reasoning_content"] = rc or "Selecting next desktop action."
                                m_obj["tool_calls"] = [{"id": tc["id"], "type": "function", "function": {"name": tc["name"], "arguments": json.dumps(tc["args"])}} for tc in tcs]
                            msgs.append(m_obj)
                        elif role == "tool":
                            msgs.append({"role": "tool", "tool_call_id": h["tool_call_id"], "content": json.dumps(h["result"], default=str)[:3500]})
                            if h.get("jpeg") and h_idx in keep_imgs:
                                pending_imgs.append(h["jpeg"])
                        if role == "tool" and (h_idx + 1 >= len(history) or history[h_idx + 1]["role"] != "tool") and pending_imgs:
                            msgs.append({"role": "user", "content": [{"type": "text", "text": "Updated desktop screenshot:"}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(pending_imgs[-1]).decode('ascii')}", "detail": "high"}}]})
                            pending_imgs.clear()
                    data = self._chat(provider,model_id, msgs, tools=openai_tools, json_mode=False, fast_no_think=is_fast, max_tokens=(1024 if is_fast else 2048), timeout_s=12.0)
                    msg = (data.get("choices") or [{}])[0].get("message") or {}
                    rc_out = str(msg.get("reasoning_content") or "")
                    fcs = []
                    for ci, tc in enumerate(msg.get("tool_calls") or []):
                        fn = tc.get("function") or {}
                        raw_args = fn.get("arguments", {})
                        pa = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                        if not isinstance(pa, dict) or not fn.get("name"):
                            raise ValueError("Malformed tool call")
                        if provider.startswith("studio/") and fn["name"] not in {t["function"]["name"] for t in openai_tools}:
                            raise ValueError("Unknown gateway tool")
                        entry: Dict[str, Any] = {"id": tc.get("id") or f"sb_{ci}", "name": fn.get("name", ""), "args": pa}
                        if rc_out and ci == 0:
                            entry["_reasoning"] = rc_out[:1200]
                        fcs.append(entry)
                    ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    used = self._record(lvl, provider, model_id, ms)
                    return (msg.get("content") or "").strip(), fcs, used, ms
            except Exception as exc:
                last_err = exc
                self._trip_breaker(provider, model_id, str(exc))
                if idx == len(candidates):
                    candidates.extend(self._rescue_candidates(lvl, tried))
                continue
        raise RuntimeError(f"All autopilot models failed: {last_err}")

ROUTER = SmartModelRouter(ranker=CATHY)
