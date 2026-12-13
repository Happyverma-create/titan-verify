"""Role-specialized tiering, corpus scoring, Red-Team repair, and Kaggle model config."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any


class ModelTier(str, Enum):
    """Specialist execution tier for fusion critics and Red-Team generators."""

    HEAVY = "heavy"
    FAST_REDTEAM = "fast_redteam"


HEAVY_MODEL_HINTS: tuple[str, ...] = (
    "command-a-plus-05-2026",
    "nemotron-3.5-super-vl-120b",
    "command-a-reasoning-08-2025",
    "kimi-k3.1-pro",
    "nemotron-3-ultra-550b-a55b",
    "nemotron-3.5-lightning-30b",
    "gemma-4-31b-it",
    "command-a-03-2025",
)

FAST_REDTEAM_HINTS: tuple[str, ...] = (
    "nemotron-3.5-super-vl:free",
    "gpt-oss-120b",
    "qwen3.8-27b",
    "gpt-oss-20b",
    "flint-v1.1",
    "muse-ember-1.1",
    "nemotron-3.5-lightning-30b",
    "openrouter/free",
)

DEFAULT_KAGGLE_GPU_MODEL = "qwen2.5-coder:32b"
DEFAULT_KAGGLE_CPU_MODEL = "qwen2.5-coder:7b"


@dataclass
class _ModelStats:
    attempts: int = 0
    successes: int = 0
    grounded_defects: int = 0
    compiled_redteams: int = 0
    redteam_attempts: int = 0
    failures: int = 0
    total_latency_s: float = 0.0


def select_tier_for_role(role: str) -> ModelTier:
    """Map an audit role/axis to either the heavy reasoning or fast Red-Team tier."""
    normalized = role.strip().lower()
    if any(
        token in normalized
        for token in ("redteam", "red_team", "red-team", "boundary", "boundaries", "fuzz")
    ):
        return ModelTier.FAST_REDTEAM
    return ModelTier.HEAVY


def _tier_affinity(model: str, tier: ModelTier) -> float:
    low = model.lower()
    hints = HEAVY_MODEL_HINTS if tier is ModelTier.HEAVY else FAST_REDTEAM_HINTS
    for idx, hint in enumerate(hints):
        if hint in low:
            return max(0.05, 0.25 - idx * 0.02)
    return 0.0


def compute_corpus_scores(
    corpus_path: Path,
    max_entries: int = 200,
    prior: float = 0.5,
) -> dict[tuple[str, str], float]:
    """Compute bounded [0.05, 0.99] rolling quality scores from training_corpus.jsonl."""
    if not corpus_path.is_file():
        return {}

    try:
        lines = corpus_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}

    stats: dict[tuple[str, str], _ModelStats] = {}

    def bucket(provider: str, model: str) -> _ModelStats:
        key = (provider, model)
        if key not in stats:
            stats[key] = _ModelStats()
        return stats[key]

    for raw in lines[-max_entries:]:
        raw = raw.strip()
        if not raw:
            continue
        try:
            entry: Any = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue

        for list_key in ("critics", "provider_results", "axes", "results"):
            items = entry.get(list_key)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                prov = str(item.get("provider") or "").strip()
                mod = str(item.get("model") or "").strip()
                if not prov or not mod:
                    continue
                st = bucket(prov, mod)
                st.attempts += 1
                if item.get("error"):
                    st.failures += 1
                else:
                    st.successes += 1
                defects = item.get("defects")
                if isinstance(defects, list):
                    st.grounded_defects += len(defects)
                lat = item.get("elapsed_s") or item.get("latency_s")
                if isinstance(lat, (int, float)) and lat > 0:
                    st.total_latency_s += float(lat)

        rt_items = entry.get("red_team_results")
        if isinstance(rt_items, list):
            for item in rt_items:
                if not isinstance(item, dict):
                    continue
                prov = str(item.get("provider") or "").strip()
                mod = str(item.get("model") or "").strip()
                if not prov or not mod:
                    continue
                st = bucket(prov, mod)
                st.redteam_attempts += 1
                err_txt = str(item.get("error") or "")
                if not err_txt or "compile/syntax" not in err_txt.lower():
                    st.compiled_redteams += 1
                else:
                    st.failures += 1

    scores: dict[tuple[str, str], float] = {}
    for key, st in stats.items():
        total = max(1, st.attempts + st.redteam_attempts)
        success_rate = (st.successes + st.compiled_redteams) / total
        defect_bonus = min(0.15, st.grounded_defects * 0.02)
        fail_penalty = min(0.35, (st.failures / total) * 0.35)
        avg_lat = st.total_latency_s / max(1, st.attempts)
        latency_penalty = min(0.12, max(0.0, (avg_lat - 15.0) * 0.003))
        weight = min(1.0, total / 5.0)
        raw_score = success_rate + defect_bonus - fail_penalty - latency_penalty
        blended = (1.0 - weight) * prior + weight * raw_score
        scores[key] = round(min(0.99, max(0.05, blended)), 4)

    return scores


def rank_candidates_for_role(
    candidates: Sequence[tuple[str, str]],
    role: str,
    corpus_scores: Mapping[tuple[str, str], float] | None = None,
    adaptive: bool = True,
    cold_start_prior: float = 0.90,
) -> list[tuple[str, str]]:
    """Order (provider, model) pairs by specialist tier affinity and corpus score."""
    tier = select_tier_for_role(role)
    score_map = corpus_scores if (adaptive and corpus_scores is not None) else {}

    def sort_key(pair: tuple[str, str]) -> tuple[float, float]:
        base = score_map.get(pair, cold_start_prior) if adaptive else cold_start_prior
        affinity = _tier_affinity(pair[1], tier)
        return (-(base + affinity), -affinity)

    return sorted(list(candidates), key=sort_key)


def build_redteam_repair_prompt(
    language: str,
    broken_code: str,
    compiler_error: str,
) -> str:
    """Build a bounded 1-shot compiler/syntax repair prompt for Red-Team tests."""
    lang = language.strip().lower()
    if lang == "go":
        rules = (
            "Return ONLY a complete, compilable Go *_test.go file. "
            "Fix the exact compiler errors below (unused imports, wrong struct fields, "
            "or mismatched signatures) without removing the adversarial assertions."
        )
    else:
        rules = (
            "Return ONLY a complete, syntactically valid Python test script. "
            "Fix the exact syntax/import errors below without removing the "
            "adversarial assertions."
        )
    return (
        f"{rules}\n\n"
        f"Compiler/Syntax Error:\n{compiler_error.strip()[:2000]}\n\n"
        f"Broken Test Code:\n{broken_code.strip()[:8000]}\n"
    )


def resolve_kaggle_models(
    gpu_model: str | None = None,
    cpu_model: str | None = None,
    env: Mapping[str, str] | None = None,
    default_gpu: str = DEFAULT_KAGGLE_GPU_MODEL,
    default_cpu: str = DEFAULT_KAGGLE_CPU_MODEL,
) -> tuple[str, str]:
    """Resolve Kaggle Ollama model tags from CLI args, env vars, or defaults."""
    env_map = os.environ if env is None else env
    resolved_gpu = (
        (gpu_model or "").strip()
        or env_map.get("TITAN_KAGGLE_GPU_MODEL", "").strip()
        or default_gpu
    )
    resolved_cpu = (
        (cpu_model or "").strip()
        or env_map.get("TITAN_KAGGLE_CPU_MODEL", "").strip()
        or default_cpu
    )
    return resolved_gpu, resolved_cpu
