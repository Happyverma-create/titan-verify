"""McCarthy V15. Cathy Adaptive Score and bounded, session-local feedback."""

from __future__ import annotations

import json
import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

AXES = ("ground", "ttfa", "adapt", "tool", "voice", "resil", "bw")
LEVELS = ("NONE", "MINIMAL", "LOW", "MEDIUM", "HIGH", "MAX")
# Entries are percentages, ordered like AXES. Local paths never consume a vendor slot.
MATRIX = {
    "voice": ("MINIMAL", (0, 30, 0, 20, 35, 0, 15), "Text HUD / local reflex"),
    "fast": ("MINIMAL", (30, 40, 0, 15, 0, 0, 15), "OCR / Pure30Hz"),
    "purecursor": ("MINIMAL", (45, 30, 15, 0, 0, 0, 10), "Hover-lock and one safe retry"),
    "balanced": ("LOW", (35, 20, 25, 20, 0, 0, 0), "Fast vision"),
    "precision": ("LOW", (50, 0, 25, 20, 0, 5, 0), "Require independent agreement"),
    "cdp": ("MINIMAL", (0, 35, 25, 40, 0, 0, 0), "Pure30Hz"),
    "brain_auto": ("LOW", (20, 0, 35, 30, 0, 15, 0), "Local steps"),
    "brain_fast": ("MINIMAL", (30, 40, 0, 15, 0, 0, 15), "Local steps"),
    "brain_deep": ("HIGH", (0, 0, 45, 35, 0, 20, 0), "Local diagnostics"),
    "verify": ("MINIMAL", (20, 45, 0, 35, 0, 0, 0), "Keep reached_required false"),
    "low_bandwidth": ("MINIMAL", (20, 35, 0, 0, 0, 10, 35), "Local OCR / DOM"),
}
ALIASES = {
    "hyper": "fast",
    "default": "fast",
    "def": "fast",
    "pure30hz": "purecursor",
    "voice_live": "voice",
    "liveverify": "verify",
    "brain: auto": "brain_auto",
    "brain: fast": "brain_fast",
    "brain: deep": "brain_deep",
    "low-bandwidth": "low_bandwidth",
}


def lane_name(mode: str) -> str:
    x = mode.strip().lower()
    x = ALIASES.get(x, x)
    if x not in MATRIX:
        raise ValueError("Unknown Cathy mode")
    return x


def thinking(
    mode: str,
    *,
    local: bool = False,
    dom: bool = False,
    accessible: bool = False,
    ambiguous: bool = False,
    compound: bool = False,
    rung: int = 0,
    steps: int = 1,
    destructive: bool = False,
    contradiction: bool = False,
    degraded: bool = False,
    jitter: float = 0.0,
    requested: str = "NONE",
) -> str:
    mode = lane_name(mode)
    if destructive or contradiction or degraded:
        return "MAX"
    if (local or dom or accessible) and not (ambiguous or rung or compound):
        return "NONE"
    tier = max(LEVELS.index(MATRIX[mode][0]), LEVELS.index(requested.upper()))
    if compound or jitter > 60:
        tier = max(tier, 2)
    if ambiguous or rung or steps >= 3:
        tier = max(tier, 3)
    if rung >= 3 or steps > 6:
        tier = max(tier, 4)
    return LEVELS[tier]


def cas(mode, scores, health=0.0, network=0.0):
    vals = [float(scores[a]) for a in AXES]
    if not all(math.isfinite(x) and 0 <= x <= 100 for x in vals) or any(
        not math.isfinite(x) or x < 0 for x in (health, network)
    ):
        raise ValueError("Invalid CAS input")
    total = math.fsum(x * w for x, w in zip(vals, MATRIX[lane_name(mode)][1], strict=True)) / 100
    return round(max(0.0, min(100.0, total - health - network)), 3)


def vendor(pid, model):
    pid = pid.lower()
    name = model.lower()
    for family, pattern in (
        ("google", "gemini|gemma|vertex"),
        ("openai", "gpt-|codex|openai/"),
        ("anthropic", "claude|anthropic/"),
        ("deepseek", "deepseek"),
        ("alibaba", "qwen"),
        ("meta", "llama"),
        ("mistral", "mistral|pixtral"),
        ("xai", "grok"),
        ("nvidia", "nemotron"),
    ):
        if re.search(pattern, name):
            return family
    return {
        "google_gemini": "google",
        "vertex": "google",
        "gemini": "google",
        "azure": "openai",
        "codex": "openai",
    }.get(pid, pid)


@dataclass
class Observations:
    latency: deque[float] = field(default_factory=lambda: deque(maxlen=64))
    success: deque[bool] = field(default_factory=lambda: deque(maxlen=32))
    quality: dict[str, float] = field(default_factory=dict)
    ema: float = 0.0
    jitter: float = 0.0
    until: float = 0.0

    def samples(self):
        return len(self.success)

    def p95(self):
        return sorted(self.latency)[math.ceil(0.95 * len(self.latency)) - 1] if self.latency else None


class CathyRanker:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.RLock()
        self.stats: dict[tuple[str, str], Observations] = {}
        self.history: deque[dict[str, Any]] = deque(maxlen=32)
        self.current: dict[str, Any] = {
            "lane": "fast",
            "thinking": "NONE",
            "provider": "local",
            "model": "reflex",
            "ranking": [],
        }
        self.last = threading.local()

    def observe(self, pid, model, *, ok=True, ms=None, cooldown=0.0, **scores):
        if any(a not in AXES or not 0 <= v <= 100 for a, v in scores.items()):
            raise ValueError("Invalid feedback")
        with self.lock:
            obs = self.stats.setdefault((pid, model), Observations())
            if ms is not None:
                if not math.isfinite(ms) or ms < 0:
                    raise ValueError("Invalid latency")
                if obs.latency:
                    obs.jitter = 0.8 * obs.jitter + 0.2 * abs(ms - obs.ema)
                    obs.ema = 0.75 * obs.ema + 0.25 * ms
                else:
                    obs.ema = float(ms)
                obs.latency.append(ms)
            for a, val in scores.items():
                obs.quality[a] = 0.7 * obs.quality.get(a, val) + 0.3 * val
            if ok is None:
                return
            obs.success.append(bool(ok))
            if ok:
                self.current.update(provider=pid, model=model)
                self.last.pair = (pid, model)
            else:
                obs.until = max(obs.until, self.clock() + cooldown)
            self.history.append(
                {
                    "provider": pid,
                    "model": model,
                    "ok": bool(ok),
                    "cooldown_s": cooldown,
                    "ms": ms,
                    "at": round(self.clock(), 3),
                }
            )

    def verification(self, passed, grounded=None):
        pair = getattr(self.last, "pair", None)
        if pair:
            scores = {"tool": 100 * int(passed), "adapt": 100 * int(passed)}
            if grounded is not None:
                scores["ground"] = 100 * int(grounded)
            self.observe(*pair, ok=None, **scores)
            self.last.pair = None

    def action_feedback(self, tier, passed):
        # Locator work runs in bounded worker threads. Use its explicit route here.
        match = re.search(r"(?:vision(?:\+ocr)?|anchor_zoom):studio/([^:]+):([^+\s]+)", tier)
        if match:
            self.observe(*match.groups(), ok=None, ground=100 * int(passed), tool=100 * int(passed))

    def local(self, lane):
        with self.lock:
            self.current.update(lane=lane_name(lane), thinking="NONE", provider="local", model="reflex", ranking=[])
            self.last.pair = None

    def rank(self, mode, entries, *, capabilities=(), jitter=0.0, low_bandwidth=False, **signals):
        lane = lane_name(mode)
        with self.lock:
            ranked = []
            now = self.clock()
            for e in entries:
                pid, model = e["provider"], e["model"]
                if not e.get("healthy", True) or not set(capabilities) <= set(e.get("capabilities", ())):
                    continue
                obs = self.stats.get((pid, model), Observations())
                if obs.until > now:
                    continue
                fast = bool(re.search("flash|mini|lite|haiku|instant|small", model, re.I))
                deep = bool(re.search("reason|thinking|opus|pro\\b|astra|helium|sonnet", model, re.I))
                # Modest, explicit cold-start priors. Never presented as measurements.
                axes: dict[str, float] = dict(
                    zip(
                        AXES,
                        (
                            65,
                            20 if pid in ("chatgpt_codex", "gemini_plan_cli") else (75 if fast else 50),
                            78 if deep else 55,
                            65,
                            85 if "voice" in e.get("capabilities", ()) else 35,
                            65,
                            80 if fast else 55,
                        ),
                        strict=True,
                    )
                )
                axes.update(e.get("scores", {}))
                axes.update(obs.quality)
                p95 = obs.p95()
                if p95 is not None:
                    axes["ttfa"] = 100 / (1 + (0.7 * obs.ema + 0.3 * p95) / 1200)
                errors = obs.samples() - sum(obs.success)
                if obs.samples():
                    axes["resil"] = 100 * (sum(obs.success) + 1) / (obs.samples() + 2)
                health = 25 * errors / max(1, obs.samples())
                net = (
                    (200 - axes["bw"] - axes["ttfa"]) * 0.12
                    if max(jitter, obs.jitter) > 60 or low_bandwidth or lane == "low_bandwidth"
                    else 0.0
                )
                ranked.append(
                    {
                        "provider": pid,
                        "model": model,
                        "upstream": e.get("vendor") or vendor(pid, model),
                        "score": cas(lane, axes, health, net),
                        "samples": obs.samples(),
                        "ema_ms": round(obs.ema, 2) if obs.latency else None,
                        "p95_ms": p95,
                        "jitter_ms": round(obs.jitter, 2),
                        "axes": {a: round(axes[a], 2) for a in AXES},
                        "health_penalty": round(health, 3),
                        "network_penalty": round(net, 3),
                    }
                )
            ranked.sort(key=lambda x: -x["score"])
            chosen = []
            providers = set()
            vendors = set()
            for item in ranked:
                if item["provider"] in providers or item["upstream"] in vendors:
                    continue
                providers.add(item["provider"])
                vendors.add(item["upstream"])
                chosen.append((item["provider"], item["model"]))
                item["slot"] = len(chosen)
                if len(chosen) == 4:
                    break
            effort = thinking(lane, jitter=max(jitter, ranked[0]["jitter_ms"] if ranked else 0), **signals)
            self.current = {
                "lane": lane,
                "thinking": effort,
                "provider": "local",
                "model": "pending" if chosen else "reflex",
                "rescue": MATRIX[lane][2],
                "ranking": ranked[:10] + [e for e in ranked[10:] if "slot" in e],
            }
            self.last.pair = None
            self.last.effort = effort
            return chosen

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {**self.current, "history": list(self.history), "failures": sum(not v["ok"] for v in self.history)}

    def export(self, fmt="json"):
        state = self.snapshot()
        if fmt == "json":
            return json.dumps(state, allow_nan=False)
        if fmt != "markdown":
            raise ValueError("Choose json or markdown")
        rows = ["| Provider | Model | CAS | Samples | p95 ms |", "|---|---|---:|---:|---:|"]
        for e in state["ranking"]:
            rows.append("| {provider} | {model} | {score:.3f} | {samples} | {p95_ms} |".format(**e))
        return "\n".join(rows)


CATHY = CathyRanker()
