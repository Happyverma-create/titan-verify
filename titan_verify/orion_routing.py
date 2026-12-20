"""Read-only mode selection shared by Orion engines and the Fusion CLI."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

Pair = tuple[str, str]
ACTIVE_KEYS = ("primary", "active_10", "critics", "models", "pool", "active", "selected")


def read_modes(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(raw, dict):
        return raw["modes"] if isinstance(raw.get("modes"), dict) else raw
    return {}


def items(entry: Any, keys: Iterable[str]) -> Iterable[Any]:
    if isinstance(entry, list):
        entry = {"models": entry}
    if isinstance(entry, dict):
        for key in keys:
            value = entry.get(key)
            if isinstance(value, list):
                yield from value
            elif isinstance(value, (str, dict)):
                yield value


def slot_count(entry: Any) -> int:
    try:
        return max(1, min(10, int(entry["slot_limit"]))) if isinstance(entry, dict) and "slot_limit" in entry else 10
    except (TypeError, ValueError, OverflowError):
        return 10


def detect_tiers(path: Path) -> dict[str, Any]:
    pools = {}
    for name, entry in read_modes(path).items():
        refs = list(items(entry, ACTIVE_KEYS)) or list(items(entry, ("standby",)))
        count = len({str(r) for r in refs if r})
        if count:
            pools[name] = min(slot_count(entry), count)
    priority = ("intelligence", "titan-max", "titan-gpu", "titan")
    return {
        "scout": next((m for m in ("titan", "titan-gpu", "intelligence", "titan-max") if m in pools), "intelligence"),
        "commander": next((m for m in priority if m in pools), "intelligence"),
        "pools": pools,
    }


def _pair(item: Any, routes: Mapping[str, Any], providers: set[str], discovered: Mapping[str, str]) -> Pair | None:
    provider = ""
    if isinstance(item, dict):
        provider = str(item.get("provider") or item.get("provider_id") or "").strip()
        item = item.get("id") or item.get("model") or item.get("model_id") or item.get("name")
    if not isinstance(item, str) or not item.strip():
        return None
    mid = item.strip()
    if mid in routes:
        provider = str(routes[mid])
    elif "::" in mid or "|" in mid:
        provider, mid = mid.split("::" if "::" in mid else "|", 1)
    elif not provider:
        if mid in discovered:
            provider = discovered[mid]
        else:
            match = re.fullmatch(r"(?P<provider>[^:/]+)[:/](.+)", mid)
            if match and match.group("provider") in providers:
                provider, mid = match.groups()
            elif mid.endswith(":free"):
                provider = "openrouter"
    mid = mid.strip()
    provider = str(routes.get(mid, provider)).strip()
    if provider not in providers or not mid or any(c in mid for c in "\n\r"):
        return None
    return provider, mid


def resolve_groups(entry: Any, providers: set[str], discovered: Mapping[str, str]) -> tuple[list[Pair], list[Pair]]:
    routes = entry.get("routes") if isinstance(entry, dict) else None
    routes = routes if isinstance(routes, dict) else {}
    seen = set()

    def group(keys: Iterable[str]) -> list[Pair]:
        result = []
        for it in items(entry, keys):
            pair = _pair(it, routes, providers, discovered)
            if pair and pair not in seen:
                seen.add(pair)
                result.append(pair)
        return result

    active = group(ACTIVE_KEYS)
    n = slot_count(entry)
    return active[:n], active[n:] + group(("standby",))


def usage_domain(text: str) -> str:
    s = text.lower()
    if re.search(r"\bahc\d+|heuristic|optimi[sz]|benchmark", s):
        return "optimization"
    if re.search(r"c\+\+|\bcpp\b|\.cpp\b|\.hpp\b|bitboard|asan|ubsan", s):
        return "cpp"
    if re.search(r"\b(math|proof|prove|theorem|z3|sympy|geometry|lemma)\b", s):
        return "math"
    if re.search(r"\b(python|rust|golang|typescript|code|debug|tests?|system|algorithm|implement)\b", s):
        return "systems"
    return "general"


def eligible(
    provider: str,
    model: str,
    domain: str,
    payload_bytes: int,
    limits: object = None,
    output_tokens: int = 4096,
) -> bool:
    meta = limits or {}
    if not isinstance(meta, Mapping):
        return False
    if domain != "general" and (
        meta.get("code") is False
        or re.search(
            r"aya-vision|vision-only|chat-only|(?:^|[-/])(?:embed(?:ding)?|rerank|whisper|tts|moderation|image-gen)(?:[-/]|$)",
            model.lower(),
        )
    ):
        return False
    try:
        # Bytes are measured on the combined UTF-8 prompt, including files.
        cap = float(meta.get("max_input_bytes", 24576 if provider == "groq" else 2**31))
        context = float(meta.get("context_length", 2**31))
        return (
            math.isfinite(cap)
            and math.isfinite(context)
            and 0 <= payload_bytes <= cap
            and (payload_bytes + 2) // 3 + output_tokens <= context
        )
    except (TypeError, ValueError, OverflowError):
        return False


def ranked(pairs: list[Pair], bandit: dict[str, Any], domain: str, min_trials: int = 3) -> list[Pair]:
    """Shrink sparse evidence toward a neutral prior. Stable order on ties."""

    def score(pair: Pair) -> float:
        try:
            row = bandit["models"]["/".join(pair)]
            stats = row["domains"][domain]
            n = int(stats["trials"])
            reward = float(stats["reward_sum"])
            if n >= max(min_trials, 1) and 0 <= reward <= n:
                return (reward + 1) / (n + 2)
        except (TypeError, ValueError, KeyError, OverflowError):
            pass
        return 0.5

    return sorted(pairs, key=score, reverse=True)


def wire_model(provider: str, mid: str) -> str:
    if provider == "google_gemini":
        return re.sub(r"^(?:models/|google/)", "", mid)
    if provider in ("deepseek", "mistral"):
        return mid.removeprefix(provider + "/")
    return mid
