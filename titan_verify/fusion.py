"""Frixion v7 (@intelligence): 5-Provider Failover, Go/Python Red-Team & Test-Time Compute Engine.

Supports OpenRouter, NVIDIA NIM, Cohere, Requesty, and Groq with automatic
circuit-breaker failover on bad requests (400), rate limits (429), retired
models (410/404), server errors (5xx), or timeouts.
"""

from __future__ import annotations

import argparse
import ast
import concurrent.futures
import contextlib
import json
import os
import re
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from titan_verify import orion_routing
from titan_verify.adaptive_routing import (
    build_redteam_repair_prompt,
    compute_corpus_scores,
    rank_candidates_for_role,
)
from titan_verify.kaggle_critic import (
    _extract_findings,
    _is_clean_api_key,
    expand_target_paths,
)

try:
    import resource
except ImportError:
    resource = None  # type: ignore[assignment]


@dataclass(frozen=True)
class ModelSpec:
    name: str
    timeout_s: int = 45
    max_tokens: int = 8192
    max_concurrency: int = 0


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    env_var: str
    url: str
    models: tuple[ModelSpec, ...]
    timeout_s: int = 45
    max_concurrency: int = 0
    max_input_chars: int = 0


PROVIDERS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        name="openrouter",
        env_var="OPENROUTER_API_KEY",
        url="https://openrouter.ai/api/v1/chat/completions",
        models=(
            ModelSpec("nvidia/nemotron-3.5-super-vl:free", timeout_s=35, max_tokens=8192),
            ModelSpec("recursive/flint-v1.1:free", timeout_s=45, max_tokens=8192),
            ModelSpec("meta/muse-ember-1.1:free", timeout_s=45, max_tokens=8192),
            ModelSpec("openrouter/free", timeout_s=45, max_tokens=8192),
        ),
        timeout_s=45,
    ),
    ProviderSpec(
        name="nvidia-nim",
        env_var="NVIDIA_API_KEY",
        url="https://integrate.api.nvidia.com/v1/chat/completions",
        models=(
            ModelSpec("nvidia/nemotron-3.5-super-vl-120b-a12b", timeout_s=60, max_tokens=8192),
            ModelSpec("moonshotai/kimi-k3.1-pro", timeout_s=45, max_tokens=8192, max_concurrency=1),
            ModelSpec("nvidia/nemotron-3.5-lightning-30b-a3b", timeout_s=90, max_tokens=8192),
            ModelSpec("nvidia/nemotron-3-ultra-550b-a55b", timeout_s=120, max_tokens=8192, max_concurrency=1),
        ),
        timeout_s=90,
    ),
    ProviderSpec(
        name="cohere",
        env_var="COHERE_API_KEY",
        url="https://api.cohere.ai/compatibility/v1/chat/completions",
        models=(
            ModelSpec("command-a-plus-05-2026", timeout_s=75, max_tokens=16384),
            ModelSpec("command-a-reasoning-08-2025", timeout_s=90, max_tokens=16384),
            ModelSpec("command-a-03-2025", timeout_s=75, max_tokens=4096),
        ),
        timeout_s=75,
    ),
    ProviderSpec(
        name="requesty",
        env_var="REQUESTY_API_KEY",
        url="https://router.requesty.ai/v1/chat/completions",
        models=(
            ModelSpec("nvidia/nemotron-3.5-lightning-30b-a3b", timeout_s=35, max_tokens=8192),
            ModelSpec("google/gemma-4-31b-it", timeout_s=35, max_tokens=8192),
        ),
        timeout_s=75,
        max_concurrency=1,
    ),
    ProviderSpec(
        name="groq",
        env_var="GROQ_API_KEY",
        url="https://api.groq.com/openai/v1/chat/completions",
        models=(
            ModelSpec("openai/gpt-oss-120b", timeout_s=30, max_tokens=8192),
            ModelSpec("qwen/qwen3.8-27b", timeout_s=30, max_tokens=8192),
            ModelSpec("openai/gpt-oss-20b", timeout_s=30, max_tokens=8192),
        ),
        timeout_s=30,
        max_input_chars=14000,
    ),
)

VERIFICATION_AXES: dict[str, str] = {
    "invariants": (
        "Audit core logic, algorithmic complexity, mathematical invariants, and "
        "state transitions. Report ONLY concrete defects with exact file/line."
    ),
    "boundaries": (
        "Audit edge cases, empty/null inputs, integer/float precision, concurrency "
        "races, memory bounds, and injection vectors. Report ONLY concrete defects."
    ),
    "runtime": (
        "Audit build/environment parity, missing system/package dependencies, exit codes, "
        "and non-deterministic test behavior."
    ),
}

KEYWORD_ROUTES: dict[str, list[str]] = {
    "@titan": ["gate1_tdd", "gate2_index", "gate3_polyglot", "gate5_mutate", "gate6_ui"],
    "@titan-max": [
        "gate1_tdd",
        "gate2_index",
        "gate3_polyglot",
        "gate4_critic",
        "gate5_mutate",
        "gate6_ui",
    ],
    "@titan-gpu": [
        "gate1_tdd",
        "gate2_index",
        "gate3_polyglot",
        "gate4_gpu_ensemble",
        "gate5_mutate",
        "gate6_ui",
        "corpus_log",
        "auto_qlora",
    ],
    "@intelligence": [
        "gate0_premortem_debate",
        "gate1_tdd",
        "gate2_index",
        "gate3_polyglot",
        "gate4_red_team_execution",
        "gate4_copilot_fusion",
        "gate4_gpu_ensemble",
        "gate4_arbiter_synthesis",
        "gate5_mutate",
        "gate6_ui",
        "corpus_log",
        "auto_qlora",
    ],
}

_TRIPPED_LOCK = threading.Lock()
_TRIPPED_MODELS: set[tuple[str, str]] = set()
_SEM_LOCK = threading.Lock()
_SEMAPHORES: dict[tuple[str, str], threading.Semaphore] = {}

_SOURCE_FILE_CITE_RE = re.compile(
    r"\b([A-Za-z0-9_./-]+\.(?:py|go|ts|tsx|js|jsx|rs|c|cc|cpp|h|hpp|java|rb|sh))\b"
)
_FILE_LINE_CITE_RE = re.compile(
    r"\b([A-Za-z0-9_./-]+\.(?:py|go|ts|tsx|js|jsx|rs|c|cc|cpp|h|hpp|java|rb|sh))\s*(?::|\bline\s+)(\d+)\b",
    re.IGNORECASE,
)
_STANDALONE_LINE_CITE_RE = re.compile(r"\b(?:lines?\s+|L)(\d+)\b", re.IGNORECASE)
_HEADER_LINE_COUNT_RE = re.compile(
    r"^(?:#\s*---\s*(.+?)\s*(?:\((\d+)\s+lines?\))?\s*---|===\s*FILE:\s*(.+?)\s*===)$"
)
_RT_COPY_SKIP = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", ".titan-verify", ".hypothesis", "dist", "build"})


def reset_circuit_breaker() -> None:
    """Clear tripped models (primarily for tests or long-running daemons)."""
    with _TRIPPED_LOCK:
        _TRIPPED_MODELS.clear()


def _is_tripped(provider: str, model: str) -> bool:
    with _TRIPPED_LOCK:
        return (provider, model) in _TRIPPED_MODELS


def _trip_model(provider: str, model: str) -> None:
    with _TRIPPED_LOCK:
        _TRIPPED_MODELS.add((provider, model))


@dataclass(frozen=True)
class Candidate:
    provider: str
    url: str
    api_key: str
    model: str
    timeout_s: int
    max_tokens: int = 8192
    max_concurrency: int = 0
    provider_scoped_limit: bool = False
    max_input_chars: int = 0
    standby: bool = False
    limits: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class VerifierResult:
    provider: str
    axis: str
    model: str
    approved: bool
    defects: list[str] = field(default_factory=list)
    raw_output: str = ""
    error: str | None = None


@dataclass(frozen=True)
class RedTeamResult:
    provider: str
    model: str
    reproducer_code: str
    triggered_failure: bool
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    error: str | None = None


@dataclass(frozen=True)
class FusionReport:
    approved: bool
    approval_ratio: float
    premortem_checks: list[str]
    proven_red_team_failures: list[str]
    ranked_defects: list[str]
    arbiter_patch_plan: str
    red_team_results: list[RedTeamResult]
    results: list[VerifierResult]
    advisory_notes: list[str] = field(default_factory=list)


def resolve_route(keyword: str) -> list[str]:
    return list(KEYWORD_ROUTES.get(keyword.strip().lower(), []))


def build_premortem_checklist(spec: str) -> list[str]:
    checks = [
        "Verify all input shapes, types, and empty/boundary conditions.",
        "Confirm fresh Docker/environment parity with no host-only paths.",
        "Enforce memory and subprocess timeout caps for 16 GB host safety.",
    ]
    lower = spec.lower()
    if any(k in lower for k in ("docker", "cmake", "build", "apt", "pip", "go")):
        checks.append("Validate non-interactive build steps and container DNS/cache safety.")
    if any(k in lower for k in ("sql", "sparql", "parse", "csv", "json", "pdf", "cmark", "markdown")):
        checks.append("Validate schema parsing against malformed, missing, and unicode records.")
    return checks


def _load_keyfile(path: Path | None = None) -> dict[str, str]:
    """Load KEY=VALUE pairs from ~/.titan-verify/keys.env for GUI agent shells."""
    kf = path or (Path.home() / ".titan-verify" / "keys.env")
    if not kf.is_file():
        return {}
    out: dict[str, str] = {}
    for line in kf.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _resolve_provider_key(env_var: str, saved: dict[str, str]) -> str:
    raw_env = os.environ.get(env_var, "").strip()
    if _is_clean_api_key(raw_env):
        return raw_env
    if raw_env:
        print(
            f"[fusion] WARN: {env_var} in environment contains invalid control/whitespace chars; checking keys.env.",
            file=sys.stderr,
        )
    saved_val = saved.get(env_var, "").strip()
    return saved_val if _is_clean_api_key(saved_val) else ""


MODE_MODELS_PATH = Path.home() / ".titan-verify" / "mode_models.json"


def _configured_candidates(saved: dict[str, str]) -> list[list[Candidate]]:
    # Provider definitions supply transport metadata only. Config owns membership.
    specs = {spec.name.replace("-", "_"): spec for spec in PROVIDERS}
    for name, key, url in (
        ("google_gemini", "GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"),
        ("mistral", "MISTRAL_API_KEY", "https://api.mistral.ai/v1/chat/completions"),
        ("deepseek", "DEEPSEEK_API_KEY", "https://api.deepseek.com/v1/chat/completions"),
    ):
        specs[name] = ProviderSpec(name, key, url, ())
    keys = {pid: _resolve_provider_key(spec.env_var, saved) for pid, spec in specs.items()}
    if not keys["google_gemini"]:
        keys["google_gemini"] = _resolve_provider_key("GOOGLE_API_KEY", saved)
    gui = orion_routing.read_modes(MODE_MODELS_PATH.with_name("providers.json"))
    for pid, rec in gui.items():
        if pid in keys and not keys[pid] and isinstance(rec, dict) and rec.get("verified", True):
            key = str(rec.get("api_key", "")).strip()
            if _is_clean_api_key(key) and (
                not rec.get("base_url") or specs[pid].url.startswith(str(rec["base_url"]).rstrip("/") + "/")
            ):
                keys[pid] = key
    discovered = {m.name: p for p, sp in specs.items() for m in sp.models}
    for pid, models in orion_routing.read_modes(MODE_MODELS_PATH.with_name("discovered_models.json")).items():
        if pid in specs and isinstance(models, list):
            for item in models:
                if isinstance(item, str):
                    discovered.setdefault(item, pid)
    mode = orion_routing.read_modes(MODE_MODELS_PATH).get("intelligence")
    active, standby = orion_routing.resolve_groups(mode, {p for p, k in keys.items() if k}, discovered)
    limits = mode.get("limits", {}) if isinstance(mode, dict) else {}
    bandit = orion_routing.read_modes(MODE_MODELS_PATH.with_name("model_bandit.json"))
    buckets: dict[str, list[Candidate]] = {}
    for reserve, group in ((False, active), (True, standby)):
        for pid, mid in orion_routing.ranked(group, bandit, "systems"):
            meta = limits.get(mid, {}) if isinstance(limits, dict) else {}
            if not orion_routing.eligible(pid, mid, "systems", 0, meta):
                continue
            spec = specs[pid]
            model = next((m for m in spec.models if m.name == mid), ModelSpec(mid))
            buckets.setdefault(pid, []).append(
                Candidate(
                    spec.name,
                    spec.url,
                    keys[pid],
                    mid,
                    min(75, model.timeout_s),
                    model.max_tokens,
                    spec.max_concurrency or model.max_concurrency,
                    spec.max_concurrency > 0,
                    spec.max_input_chars,
                    reserve,
                    limits=meta if isinstance(meta, Mapping) else {},
                )
            )
    return list(buckets.values())


def _active_candidates_by_provider() -> list[list[Candidate]]:
    """Build per-provider candidate lists for all configured API keys."""
    per_provider: list[list[Candidate]] = []
    saved = _load_keyfile()
    if MODE_MODELS_PATH.exists():
        return _configured_candidates(saved)
    for spec in PROVIDERS:
        key = _resolve_provider_key(spec.env_var, saved)
        if not key:
            continue
        cands: list[Candidate] = []
        for m in spec.models:
            if spec.max_concurrency > 0:
                max_conc = spec.max_concurrency
                prov_scoped = True
            else:
                max_conc = m.max_concurrency
                prov_scoped = False
            cands.append(
                Candidate(
                    provider=spec.name,
                    url=spec.url,
                    api_key=key,
                    model=m.name,
                    timeout_s=m.timeout_s or spec.timeout_s,
                    max_tokens=m.max_tokens,
                    max_concurrency=max_conc,
                    provider_scoped_limit=prov_scoped,
                    max_input_chars=spec.max_input_chars,
                )
            )
        per_provider.append(cands)
    return per_provider


def _build_rotated_schedule(
    by_provider: list[list[Candidate]],
    offset: int,
    *,
    role: str | None = None,
    corpus_scores: Mapping[tuple[str, str], float] | None = None,
    adaptive: bool = True,
    preserve_provider_order: bool = False,
) -> list[Candidate]:
    """Rotate starting provider by ``offset`` and interleave primary models before fallbacks."""
    if not by_provider:
        return []
    working: list[list[Candidate]] = by_provider
    if role is not None:
        ranked_buckets: list[list[Candidate]] = []
        for bucket in by_provider:
            if not bucket:
                continue
            by_key = {(c.provider, c.model): c for c in bucket}
            ordered_keys = rank_candidates_for_role(
                [(c.provider, c.model) for c in bucket],
                role,
                corpus_scores=corpus_scores,
                adaptive=adaptive,
            )
            ranked_buckets.append([by_key[k] for k in ordered_keys if k in by_key])
        if ranked_buckets:
            if preserve_provider_order:
                working = ranked_buckets
            else:
                top_pairs = [(b[0].provider, b[0].model) for b in ranked_buckets]
                ordered_top = rank_candidates_for_role(
                    top_pairs,
                    role,
                    corpus_scores=corpus_scores,
                    adaptive=adaptive,
                )
                rank_index = {pair: i for i, pair in enumerate(ordered_top)}
                working = sorted(
                    ranked_buckets,
                    key=lambda b: rank_index.get((b[0].provider, b[0].model), len(ordered_top)),
                )
    shift = offset % len(working)
    ordered_providers = working[shift:] + working[:shift]
    interleaved: list[Candidate] = []
    max_len = max((len(lst) for lst in ordered_providers), default=0)
    for idx in range(max_len):
        for lst in ordered_providers:
            if idx < len(lst):
                interleaved.append(lst[idx])
    return sorted(interleaved, key=lambda c: c.standby)


def _active_candidates() -> list[Candidate]:
    """Build an interleaved list of (provider, model) candidates for all configured API keys."""
    return _build_rotated_schedule(_active_candidates_by_provider(), 0)


@contextlib.contextmanager
def _concurrency_slot(cand: Candidate) -> Iterator[None]:
    if cand.max_concurrency <= 0:
        yield
        return
    scope_key = (cand.provider, "*" if cand.provider_scoped_limit else cand.model)
    with _SEM_LOCK:
        sem = _SEMAPHORES.get(scope_key)
        if sem is None:
            sem = threading.Semaphore(cand.max_concurrency)
            _SEMAPHORES[scope_key] = sem
    with sem:
        try:
            yield
        except Exception:
            if cand.provider_scoped_limit:
                time.sleep(1.5)
            raise


def adjudicate_red_team_failure(rt: RedTeamResult) -> tuple[bool, str]:
    """Distinguish genuine target code bugs from test-harness setup/assertion mistakes."""
    if not rt.triggered_failure:
        return False, ""
    combined = f"{rt.stderr}\n{rt.stdout}".lower()
    test_setup_hints = (
        "expected 1 removed, got 0",
        "already purged",
        "fixture error",
        "unboundlocalerror",
    )
    if any(hint in combined for hint in test_setup_hints) and "traceback" not in combined:
        return False, "Test harness assertion likely reflected prior state rather than a target defect."
    summary = (rt.stderr or rt.stdout or f"exit={rt.exit_code}").strip()
    return True, f"{rt.provider}/{rt.model} (exit={rt.exit_code}): {summary[:400]}"


def _extract_audited_files_from_context(code_context: str) -> dict[str, int]:
    """Infer filename -> line count map from `# --- file (N lines) ---` or `=== FILE: ... ===` markers."""
    files: dict[str, int] = {}
    lines = code_context.splitlines()
    current_name: str | None = None
    current_count = 0

    def _commit() -> None:
        if current_name is not None:
            p = Path(current_name)
            files.setdefault(current_name, current_count)
            files.setdefault(p.name, max(files.get(p.name, 0), current_count))

    for ln in lines:
        m = _HEADER_LINE_COUNT_RE.match(ln.strip())
        if m:
            _commit()
            raw_name = (m.group(1) or m.group(3) or "").strip()
            explicit_count = int(m.group(2)) if m.group(2) else None
            current_name = raw_name
            current_count = explicit_count if explicit_count is not None else 0
            if explicit_count is not None:
                _commit()
                current_name = None
        elif current_name is not None:
            current_count += 1
    _commit()
    return files


def _matches_audited_file(cited: str, audited_files: dict[str, int]) -> int | None:
    """Return max line count if ``cited`` matches an audited relative path or basename, else None."""
    norm = cited.replace("\\", "/").lstrip("./")
    if norm in audited_files:
        return audited_files[norm]
    base = Path(norm).name
    if base in audited_files and "/" not in norm:
        return audited_files[base]
    for key, line_count in audited_files.items():
        key_norm = key.replace("\\", "/").lstrip("./")
        if key_norm == norm or key_norm.endswith(f"/{norm}"):
            return line_count
    return None


def filter_symbol_grounded_defects(
    defects: list[str],
    code_context: str,
    audited_files: dict[str, int] | None = None,
) -> tuple[list[str], list[str]]:
    """Keep defects anchored to real audited files/lines/symbols; demote ungrounded claims."""
    file_map = dict(audited_files) if audited_files is not None else _extract_audited_files_from_context(code_context)
    code_tokens = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b", code_context))
    unique_line_counts = set(file_map.values())
    single_file_lines = next(iter(unique_line_counts)) if len(unique_line_counts) == 1 and len(file_map) <= 2 else None

    grounded: list[str] = []
    ungrounded: list[str] = []
    for item in defects:
        cleaned = item.strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        if "integer overflow" in low and "python" in low:
            ungrounded.append(cleaned)
            continue
        if "truncated" in low and ("critic budget" in low or "token budget" in low or "[truncated" in code_context.lower() or "[trimmed" in code_context.lower()):
            ungrounded.append(cleaned)
            continue
        if any(tok in low for tok in ("snippet is truncated", "code is truncated", "code snippet truncated", "incomplete snippet")) and (
            "[truncated by critic budget]" in code_context.lower() or "[trimmed to provider token budget]" in code_context.lower()
        ):
            ungrounded.append(cleaned)
            continue

        file_line_bad = False
        if file_map:
            for cited_file in _SOURCE_FILE_CITE_RE.findall(cleaned):
                if _matches_audited_file(cited_file, file_map) is None:
                    file_line_bad = True
                    break
            if not file_line_bad:
                for cited_file, line_str in _FILE_LINE_CITE_RE.findall(cleaned):
                    max_lines = _matches_audited_file(cited_file, file_map)
                    line_no = int(line_str)
                    if max_lines is None or line_no < 1 or line_no > max_lines:
                        file_line_bad = True
                        break
            if not file_line_bad and single_file_lines is not None:
                for line_str in _STANDALONE_LINE_CITE_RE.findall(cleaned):
                    line_no = int(line_str)
                    if line_no < 1 or line_no > single_file_lines:
                        file_line_bad = True
                        break
        if file_line_bad:
            ungrounded.append(cleaned)
            continue

        mentioned_symbols = set(re.findall(r"`([A-Za-z_][A-Za-z0-9_./-]*)`", cleaned))
        non_file_symbols = {
            s for s in mentioned_symbols if not _SOURCE_FILE_CITE_RE.fullmatch(s)
        }
        leaf_names = {s.split(".")[-1] for s in non_file_symbols if len(s.split(".")[-1]) >= 3}
        if leaf_names and not (leaf_names & code_tokens):
            ungrounded.append(cleaned)
            continue
        grounded.append(cleaned)
    return grounded, ungrounded


def _extract_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if "```" in cleaned:
        for part in cleaned.split("```"):
            candidate = part.removeprefix("json").strip()
            if candidate.startswith("{") and candidate.endswith("}"):
                cleaned = candidate
                break
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return dict(json.loads(cleaned[start : end + 1]))
        except json.JSONDecodeError:
            pass
    approved = cleaned.upper().startswith("APPROVED: ZERO FLAWS")
    return {"approved": approved, "defects": [] if approved else [cleaned[:240]]}


def _extract_fenced_code(text: str, langs: Sequence[str]) -> str:
    if "```" not in text:
        return text.strip()
    for part in text.split("```"):
        stripped = part.strip()
        for lang in langs:
            if stripped.lower().startswith(f"{lang}\n"):
                return stripped[len(lang) + 1 :].strip()
            if stripped.lower().startswith(f"{lang} "):
                return stripped[len(lang) + 1 :].strip()
    parts = text.split("```")
    return parts[1].strip() if len(parts) > 1 else text.strip()


def _extract_python_code(text: str) -> str:
    return _extract_fenced_code(text, ("python", "py"))


def _extract_from_reasoning(reasoning_text: str, require_json: bool) -> str | None:
    if not reasoning_text:
        return None
    if require_json:
        start = reasoning_text.find("{")
        end = reasoning_text.rfind("}")
        if start != -1 and end > start:
            candidate = reasoning_text[start : end + 1]
            with contextlib.suppress(json.JSONDecodeError):
                parsed = json.loads(candidate)
                if isinstance(parsed, dict) and "approved" in parsed:
                    return candidate
        return None
    if "```" in reasoning_text:
        extracted = _extract_fenced_code(reasoning_text, ("go", "golang", "python", "py"))
        if extracted:
            return extracted
    return None


def _fit_user_prompt(user_prompt: str, max_input_chars: int) -> str:
    if max_input_chars <= 0 or len(user_prompt) <= max_input_chars:
        return user_prompt
    marker = "\n// ... [TRIMMED TO PROVIDER TOKEN BUDGET] ...\n"
    take = max(512, max_input_chars - len(marker))
    nl = user_prompt.rfind("\n", 0, take)
    if nl >= take // 2:
        take = nl
    return f"{user_prompt[:take]}{marker}"


def _post_chat_single(
    cand: Candidate,
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.1,
    max_tokens: int | None = None,
    require_json: bool = False,
) -> str:
    effective_max_tokens = max_tokens if max_tokens is not None else cand.max_tokens
    bounded_user_prompt = _fit_user_prompt(user_prompt, cand.max_input_chars)
    base_payload: dict[str, Any] = {
        "model": orion_routing.wire_model(cand.provider, cand.model),
        "temperature": temperature,
        "max_tokens": effective_max_tokens,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": bounded_user_prompt},
        ],
    }
    extra_payload = dict(base_payload)
    if cand.provider == "openrouter":
        if not any(tok in cand.model.lower() for tok in ("flint", "muse-ember")):
            extra_payload["reasoning"] = {"enabled": False}
    elif cand.provider == "nvidia-nim":
        extra_payload["chat_template_kwargs"] = {"enable_thinking": False}
    elif cand.provider == "groq" and "gpt-oss" in cand.model:
        extra_payload["reasoning_effort"] = "low"

    attempts = [extra_payload, base_payload] if extra_payload != base_payload else [base_payload]

    headers = {
        "Authorization": f"Bearer {cand.api_key}",
        "Content-Type": "application/json",
        "User-Agent": "titan-verify/0.8.0",
    }
    if cand.provider == "openrouter":
        headers["HTTP-Referer"] = "https://github.com/Happyverma-create/titan-verify"
        headers["X-Title"] = "titan-verify-frixion-v7"

    body: dict[str, Any] | None = None
    for idx, payload in enumerate(attempts):
        req = urllib.request.Request(
            cand.url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        if not req.full_url.startswith("https://"):
            raise ValueError("Provider endpoint must use HTTPS.")
        try:
            with _concurrency_slot(cand), urllib.request.urlopen(req, timeout=cand.timeout_s) as resp:  # nosec B310
                body = json.loads(resp.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            err_body = ""
            with contextlib.suppress(Exception):
                err_body = exc.read().decode("utf-8", errors="replace").strip()
            detail = f"{exc.reason}: {err_body[:500]}" if err_body else str(exc.reason)
            if exc.code == 400 and idx == 0 and len(attempts) > 1:
                print(
                    f"[fusion] {cand.provider}/{cand.model} HTTP 400 ({detail}); retrying without optional params...",
                    file=sys.stderr,
                    flush=True,
                )
                continue
            raise urllib.error.HTTPError(exc.url, exc.code, detail, exc.headers, None) from exc

    if body is None:
        raise RuntimeError(f"{cand.provider}/{cand.model} returned no response body.")
    choice = body["choices"][0]
    finish = choice.get("finish_reason", "unknown")
    message = choice["message"]
    raw_content = message.get("content")
    if isinstance(raw_content, list):
        raw_content = "".join(
            str(part.get("text", "")) for part in raw_content if isinstance(part, dict)
        )
    content = raw_content.strip() if isinstance(raw_content, str) else ""
    reasoning_raw = message.get("reasoning_content") or message.get("reasoning") or ""
    reasoning_text = reasoning_raw.strip() if isinstance(reasoning_raw, str) else ""

    if not content:
        fallback = _extract_from_reasoning(reasoning_text, require_json=require_json)
        if fallback and finish != "length":
            return fallback
        raise ValueError(f"Empty/null content (finish_reason={finish}, reasoning_chars={len(reasoning_text)})")
    if finish == "length":
        raise ValueError("Truncated output (finish_reason=length)")
    return content


def _post_chat_with_failover(
    candidates: list[Candidate],
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.1,
    require_json: bool = False,
    max_tokens: int | None = None,
) -> tuple[Candidate, str]:
    """Skip unsuitable payloads and trip the breaker on transport or availability failures."""
    errors: list[str] = []
    size = len((system_prompt + user_prompt).encode())
    for cand in candidates:
        if _is_tripped(cand.provider, cand.model):
            continue
        if not orion_routing.eligible(
            cand.provider,
            cand.model,
            "systems",
            size,
            cand.limits,
            max_tokens if max_tokens is not None else cand.max_tokens,
        ):
            continue
        try:
            print(f"[fusion] -> {cand.provider}/{cand.model}", file=sys.stderr, flush=True)
            if max_tokens is not None or require_json:
                content = _post_chat_single(
                    cand,
                    system_prompt,
                    user_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    require_json=require_json,
                )
            else:
                content = _post_chat_single(
                    cand,
                    system_prompt,
                    user_prompt,
                    temperature=temperature,
                )
            if require_json:
                _cleaned = content.strip()
                if "```" in _cleaned:
                    for _part in _cleaned.split("```"):
                        _cj = _part.removeprefix("json").strip()
                        if _cj.startswith("{") and _cj.endswith("}"):
                            _cleaned = _cj
                            break
                _s, _e = _cleaned.find("{"), _cleaned.rfind("}")
                if _s == -1 or _e <= _s:
                    raise ValueError("Model returned non-JSON prose instead of strict JSON")
                _parsed = json.loads(_cleaned[_s : _e + 1])
                if not isinstance(_parsed, dict) or "approved" not in _parsed:
                    raise ValueError("JSON response missing required approved field")
            return cand, content
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError) as exc:
            if not (isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 413)) and not isinstance(
                exc, ValueError
            ):
                _trip_model(cand.provider, cand.model)
            print(f"[fusion] !! {cand.provider}/{cand.model} failed ({exc}), switching...", file=sys.stderr, flush=True)
            errors.append(f"{cand.provider}/{cand.model}: {exc}")
    raise RuntimeError("All failover candidates exhausted: " + " | ".join(errors or ["no API keys set"]))


def _run_capped_subprocess(
    cmd: list[str],
    cwd: Path | None = None,
    timeout_s: int = 30,
    max_ram_mb: int = 2048,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    def _set_limits() -> None:
        limit_bytes = max_ram_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))

    return subprocess.run(  # nosec B603
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        preexec_fn=_set_limits if (resource is not None and sys.platform.startswith("linux")) else None,
        check=False,
    )


def _rewrite_red_team_imports(script: str, target_module: str | None) -> str:
    """Rewrite generic 'target_code' placeholder imports to the real target module name."""
    if not target_module or target_module == "target_code":
        return script
    rewritten = re.sub(
        r"\bfrom\s+target_code\s+import\b",
        f"from {target_module} import",
        script,
    )
    rewritten = re.sub(
        r"\bimport\s+target_code\s+as\b",
        f"import {target_module} as",
        rewritten,
    )
    rewritten = re.sub(
        r"\bimport\s+target_code\b",
        f"import {target_module} as target_code",
        rewritten,
    )
    return rewritten


def _detect_target_language(
    target_path: Path | None,
    target_files: Sequence[Path],
    workdir: Path | None,
    code_context: str,
) -> str:
    exts: set[str] = {p.suffix.lower() for p in target_files}
    if target_path is not None and target_path.is_file():
        exts.add(target_path.suffix.lower())
    if ".go" in exts:
        return "go"
    if ".py" in exts:
        return "python"
    if workdir is not None and (workdir / "go.mod").is_file() and not exts:
        return "go"
    if "package " in code_context and "func " in code_context and "def " not in code_context:
        return "go"
    if exts:
        return sorted(exts)[0].lstrip(".")
    return "python"


def _find_go_module_and_package(
    workdir: Path | None,
    target_files: Sequence[Path],
    code_context: str,
) -> tuple[Path | None, str, str, str]:
    """Return ``(go_mod_root, rel_pkg_dir, pkg_name, module_name)`` for Go red-team tests."""
    probe_start: Path | None = None
    for tf in target_files:
        if tf.suffix.lower() == ".go" and not tf.name.endswith("_test.go"):
            probe_start = tf.parent
            break
    if probe_start is None and target_files:
        probe_start = target_files[0].parent
    if probe_start is None:
        probe_start = workdir

    go_mod_root: Path | None = None
    if probe_start is not None:
        for parent in (probe_start, *probe_start.parents):
            if (parent / "go.mod").is_file():
                go_mod_root = parent
                break

    mod_name = "main"
    if go_mod_root is not None:
        for ln in (go_mod_root / "go.mod").read_text(encoding="utf-8", errors="ignore").splitlines():
            s = ln.strip()
            if s.startswith("module "):
                mod_name = s.split(None, 1)[1].strip()
                break

    pkg_dir = probe_start or go_mod_root or workdir
    pkg_name = "main"
    # Prefer a non-main library package dir if multiple files were provided
    non_main_pkg: tuple[Path, str] | None = None
    for tf in target_files:
        if tf.suffix.lower() != ".go" or tf.name.endswith("_test.go"):
            continue
        m = re.search(r"^\s*package\s+([A-Za-z_][A-Za-z0-9_]*)", tf.read_text(encoding="utf-8", errors="ignore"), re.M)
        if m:
            found_pkg = m.group(1)
            if found_pkg != "main":
                non_main_pkg = (tf.parent, found_pkg)
                break
            pkg_dir, pkg_name = tf.parent, found_pkg
    if non_main_pkg is not None:
        pkg_dir, pkg_name = non_main_pkg
    elif pkg_dir is not None and pkg_name == "main":
        m = re.search(r"^\s*package\s+([A-Za-z_][A-Za-z0-9_]*)", code_context, re.M)
        if m:
            pkg_name = m.group(1)

    rel_pkg = "."
    if go_mod_root is not None and pkg_dir is not None:
        with contextlib.suppress(ValueError):
            rel = pkg_dir.resolve().relative_to(go_mod_root.resolve()).as_posix()
            rel_pkg = "." if rel in {"", "."} else rel
    return go_mod_root or pkg_dir, rel_pkg, pkg_name, mod_name


def _query_axis_verifier(
    candidates: list[Candidate],
    axis: str,
    axis_prompt: str,
    code_context: str,
) -> VerifierResult:
    try:
        used, content = _post_chat_with_failover(
            candidates=candidates,
            system_prompt=(
                "You are a senior systems verifier. Reason carefully through invariants, "
                "state transitions, and failure modes. Report ONLY concrete, reproducible "
                "defects grounded in exact symbol/function names, filenames, and line numbers "
                "present in the audited code. Do NOT report snippet truncation markers, style "
                "preferences, theoretical Python arbitrary-precision integer overflow, or "
                "nonexistent filenames. Return strict JSON: "
                '{"approved": bool, "defects": ["concise root-cause defect", ...]}. '
                "Set approved=true when zero concrete reproducible defects remain."
            ),
            user_prompt=f"Axis: {axis}\nDirective: {axis_prompt}\n\nCode/Diff:\n{code_context}",
            require_json=True,
        )
        parsed = _extract_json_object(content)
        return VerifierResult(
            provider=used.provider,
            axis=axis,
            model=used.model,
            approved=bool(parsed.get("approved", False)),
            defects=[str(d) for d in parsed.get("defects", []) if str(d).strip()],
            raw_output=content,
        )
    except RuntimeError as exc:
        return VerifierResult(
            provider="failover-exhausted",
            axis=axis,
            model="none",
            approved=False,
            error=str(exc),
        )


def _run_red_team_go(
    candidates: list[Candidate],
    code_context: str,
    spec: str,
    workdir: Path | None,
    target_files: Sequence[Path],
) -> RedTeamResult:
    go_bin = shutil.which("go")
    if not go_bin:
        return RedTeamResult("none", "none", "", False, 0, error="Go toolchain not in PATH; skipped Go red-team")

    mod_root, rel_pkg, pkg_name, mod_name = _find_go_module_and_package(workdir, target_files, code_context)
    if mod_root is None or not mod_root.is_dir():
        return RedTeamResult("none", "none", "", False, 0, error="Unable to locate Go workspace root")

    pkg_pattern = "." if rel_pkg == "." else f"./{rel_pkg}"
    sys_prompt = (
        f"You are an adversarial Go red-team engineer. Write a concise, self-contained Go test file "
        f"(`package {pkg_name}`, 3-6 focused `func TestRedTeam...(t *testing.T)` tests, under 120 lines) "
        "that attempts to trigger real bugs, panics, bounds errors, infinite loops, or spec violations "
        "using ONLY symbols defined in the audited Go code and imported stdlib packages (no unused imports/vars). "
        "Call `t.Fatalf(...)` if a real bug is triggered, or return normally "
        "if the code holds. Do NOT use Python. Do NOT import nonexistent packages. "
        "Return ONLY a ```go ... ``` block."
    )
    user_prompt = (
        f"Module: {mod_name}\nPackage: package {pkg_name} (path: {pkg_pattern})\n"
        f"Spec:\n{spec or 'N/A'}\n\nTarget Code:\n{code_context}"
    )

    last_err = ""
    last_script = ""
    last_cand = candidates[0] if candidates else Candidate("none", "", "", "none", 30)
    for attempt_start in range(min(2, len(candidates))):
        try:
            used, raw = _post_chat_with_failover(
                candidates=candidates[attempt_start:],
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
                temperature=0.2,
                max_tokens=8192,
            )
            last_cand = used
        except RuntimeError as exc:
            return RedTeamResult("failover-exhausted", "none", last_script, False, 0, error=str(exc))

        script = _extract_fenced_code(raw, ("go", "golang"))
        last_script = script
        if not script or f"package {pkg_name}" not in script:
            last_err = f"Invalid Go red-team output (missing package {pkg_name})"
            _trip_model(used.provider, used.model)
            continue

        with tempfile.TemporaryDirectory(prefix="titan_rt_go_") as tmpdir:
            ws = Path(tmpdir) / "ws"
            shutil.copytree(
                mod_root,
                ws,
                ignore=lambda _d, names: {n for n in names if n in _RT_COPY_SKIP},
                symlinks=False,
            )
            test_dir = ws if rel_pkg == "." else (ws / rel_pkg)
            test_file = test_dir / "titan_redteam_rt_test.go"
            test_file.write_text(script, encoding="utf-8")

            compile_bin = Path(tmpdir) / "rt_check.test"
            compile_proc = _run_capped_subprocess(
                [go_bin, "test", "-c", "-o", str(compile_bin), pkg_pattern],
                cwd=ws,
                timeout_s=30,
                max_ram_mb=2048,
            )
            if compile_proc.returncode != 0:
                comp_err = (compile_proc.stderr or compile_proc.stdout).strip()[:600]
                repair_cands = [used] + [
                    c for c in candidates[attempt_start:] if (c.provider, c.model) != (used.provider, used.model)
                ]
                repaired_ok = False
                try:
                    repair_used, repaired_raw = _post_chat_with_failover(
                        candidates=repair_cands,
                        system_prompt=sys_prompt,
                        user_prompt=build_redteam_repair_prompt("go", script, comp_err),
                        temperature=0.1,
                        max_tokens=8192,
                    )
                    repaired_script = _extract_fenced_code(repaired_raw, ("go", "golang"))
                    if repaired_script and f"package {pkg_name}" in repaired_script:
                        test_file.write_text(repaired_script, encoding="utf-8")
                        compile_proc = _run_capped_subprocess(
                            [go_bin, "test", "-c", "-o", str(compile_bin), pkg_pattern],
                            cwd=ws,
                            timeout_s=30,
                            max_ram_mb=2048,
                        )
                        if compile_proc.returncode == 0:
                            script = repaired_script
                            last_script = repaired_script
                            used = repair_used
                            last_cand = repair_used
                            repaired_ok = True
                        else:
                            comp_err = (compile_proc.stderr or compile_proc.stdout).strip()[:600]
                except RuntimeError:
                    pass
                if not repaired_ok:
                    last_err = f"Generated Go red-team test failed compile/syntax check: {comp_err}"
                    _trip_model(used.provider, used.model)
                    continue

            proc = _run_capped_subprocess(
                [go_bin, "test", "-v", "-run", "TestRedTeam", pkg_pattern],
                cwd=ws,
                timeout_s=20,
                max_ram_mb=2048,
            )
            combined = f"{proc.stdout}\n{proc.stderr}"
            build_noise = "[build failed]" in combined or "[setup failed]" in combined
            proven = proc.returncode != 0 and not build_noise and ("--- FAIL:" in combined or "panic:" in combined or "FAIL\t" in combined)
            return RedTeamResult(
                provider=used.provider,
                model=used.model,
                reproducer_code=script,
                triggered_failure=proven,
                exit_code=proc.returncode,
                stdout=proc.stdout.strip()[:1000],
                stderr=proc.stderr.strip()[:1000],
                error=None if (proc.returncode == 0 or proven) else (proc.stderr or proc.stdout).strip()[:400],
            )
    return RedTeamResult(last_cand.provider, last_cand.model, last_script, False, 0, error=last_err or "Go red-team generation failed")


def _run_red_team_attack(
    candidates: list[Candidate],
    code_context: str,
    spec: str,
    workdir: Path | None = None,
    target_module: str | None = None,
    target_files: Sequence[Path] = (),
    target_language: str | None = None,
) -> RedTeamResult:
    lang = target_language or _detect_target_language(None, target_files, workdir, code_context)
    if lang == "go":
        return _run_red_team_go(candidates, code_context, spec, workdir, target_files)
    if lang != "python":
        return RedTeamResult(
            "none",
            "none",
            "",
            False,
            0,
            error=f"Red-team execution skipped for unsupported language: {lang}",
        )

    import_hint = (
        f"Import the target directly via `import {target_module}` or `from {target_module} import ...` "
        "(its directory is already on PYTHONPATH). Do NOT import `target_code`."
        if target_module
        else "Import target modules from the working directory (already on PYTHONPATH)."
    )
    last_err = ""
    last_script = ""
    last_cand = candidates[0] if candidates else Candidate("none", "", "", "none", 30)
    try:
        for attempt_start in range(min(2, len(candidates))):
            used, raw = _post_chat_with_failover(
                candidates=candidates[attempt_start:],
                system_prompt=(
                    "You are an adversarial red-team engineer. Write a concise, self-contained Python 3 "
                    "test script (under 100 lines) that attempts to break the target code via edge cases, boundary "
                    "inputs, malformed data, concurrency races, re-entrant callbacks, or invariant "
                    f"violations. {import_hint} Exit 0 if the code holds, or raise AssertionError / "
                    "non-zero exit if a real bug is triggered. Return ONLY a ```python ... ``` block."
                ),
                user_prompt=f"Spec:\n{spec or 'N/A'}\n\nTarget Code:\n{code_context}",
                temperature=0.2,
                max_tokens=8192,
            )
            last_cand = used
            script = _rewrite_red_team_imports(_extract_python_code(raw), target_module)
            last_script = script
            if not script:
                last_err = "Empty red-team script"
                _trip_model(used.provider, used.model)
                continue
            try:
                ast.parse(script)
            except SyntaxError as exc:
                repair_cands = [used] + [
                    c for c in candidates[attempt_start:] if (c.provider, c.model) != (used.provider, used.model)
                ]
                repaired_ok = False
                repair_err = str(exc)
                try:
                    repair_used, repaired_raw = _post_chat_with_failover(
                        candidates=repair_cands,
                        system_prompt=(
                            "You are a Python repair engineer. Fix the syntax error in the test script "
                            "while preserving its adversarial assertions. Return ONLY a ```python ... ``` block."
                        ),
                        user_prompt=build_redteam_repair_prompt("python", script, str(exc)),
                        temperature=0.1,
                        max_tokens=8192,
                    )
                    repaired_script = _rewrite_red_team_imports(_extract_python_code(repaired_raw), target_module)
                    if repaired_script:
                        ast.parse(repaired_script)
                        script = repaired_script
                        last_script = repaired_script
                        used = repair_used
                        last_cand = repair_used
                        repaired_ok = True
                except (RuntimeError, SyntaxError) as rep_exc:
                    repair_err = str(rep_exc)
                if not repaired_ok:
                    last_err = f"Red-team Python SyntaxError: {repair_err}"
                    _trip_model(used.provider, used.model)
                    continue

            with tempfile.NamedTemporaryFile("w", suffix="_redteam.py", delete=False, encoding="utf-8") as tf:
                tf.write(script)
                script_path = Path(tf.name)
            try:
                run_env = os.environ.copy()
                if workdir is not None:
                    prev_pypath = run_env.get("PYTHONPATH", "")
                    resolved_wd = str(workdir.resolve())
                    run_env["PYTHONPATH"] = (
                        f"{resolved_wd}{os.pathsep}{prev_pypath}" if prev_pypath else resolved_wd
                    )
                proc = _run_capped_subprocess(
                    [sys.executable, str(script_path)],
                    cwd=workdir,
                    timeout_s=15,
                    max_ram_mb=1024,
                    env=run_env,
                )
                stderr = proc.stderr.strip()
                env_noise = any(
                    tok in stderr
                    for tok in ("ModuleNotFoundError", "ImportError", "SyntaxError", "IndentationError")
                )
                proven = proc.returncode != 0 and not env_noise
                return RedTeamResult(
                    provider=used.provider,
                    model=used.model,
                    reproducer_code=script,
                    triggered_failure=proven,
                    exit_code=proc.returncode,
                    stdout=proc.stdout.strip()[:1000],
                    stderr=stderr[:1000],
                )
            finally:
                script_path.unlink(missing_ok=True)
        return RedTeamResult(last_cand.provider, last_cand.model, last_script, False, 0, error=last_err or "Python red-team syntax check failed")
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        return RedTeamResult("failover-exhausted", "none", last_script, False, 0, error=str(exc))


def _run_arbiter_synthesis(
    candidates: list[Candidate],
    proven_failures: list[str],
    ranked_defects: list[str],
) -> str:
    if not proven_failures and not ranked_defects:
        return "APPROVED: ZERO FLAWS — No proven counterexamples or verifier defects."
    if not candidates:
        return "\n".join(
            [*(f"[PROVEN] {f}" for f in proven_failures), *(f"[CRITIC] {d}" for d in ranked_defects)]
        )
    try:
        _, plan = _post_chat_with_failover(
            candidates=candidates,
            system_prompt=(
                "You are the Principal Arbiter. Deduplicate overlapping findings, discard "
                "speculative nitpicks, prioritize PROVEN execution failures first, and output "
                "a concise, ordered engineering patch plan."
            ),
            user_prompt=(
                f"PROVEN RED-TEAM FAILURES:\n{json.dumps(proven_failures, indent=2)}\n\n"
                f"MULTI-AXIS CRITIC DEFECTS:\n{json.dumps(ranked_defects, indent=2)}"
            ),
            temperature=0.0,
        )
        return plan
    except RuntimeError:
        return "\n".join(
            [*(f"[PROVEN] {f}" for f in proven_failures), *(f"[CRITIC] {d}" for d in ranked_defects)]
        )


def _rotated(candidates: list[Candidate], offset: int) -> list[Candidate]:
    if not candidates:
        return []
    shift = offset % len(candidates)
    return candidates[shift:] + candidates[:shift]


def run_fusion_tournament(
    code_context: str,
    spec: str = "",
    include_gpu_critic: bool = False,
    enable_red_team: bool = True,
    workdir: Path | None = None,
    corpus_path: Path | None = None,
    target_path: Path | None = None,
    *,
    gpu_timeout_s: int = 360,
    target_files: Sequence[Path] = (),
    target_language: str | None = None,
    audited_files: dict[str, int] | None = None,
    adaptive: bool = True,
) -> FusionReport:
    """Execute Frixion v7 (@intelligence) with 5-provider failover and language-aware red-team."""
    premortem = build_premortem_checklist(spec)
    if not code_context or not code_context.strip():
        return FusionReport(
            approved=False,
            approval_ratio=0.0,
            premortem_checks=premortem,
            proven_red_team_failures=[],
            ranked_defects=["Empty code payload: 0 source files or 0 bytes of code resolved."],
            arbiter_patch_plan="FAILED: Empty code payload; cannot approve 0 bytes of code.",
            red_team_results=[],
            results=[],
            advisory_notes=["Fail-closed guard aborted dispatch before querying providers."],
        )

    by_provider = _active_candidates_by_provider()
    _score_corpus = Path(corpus_path).expanduser().resolve() if corpus_path is not None else (Path.home() / ".titan-verify" / "training_corpus.jsonl")
    corpus_scores = compute_corpus_scores(_score_corpus) if adaptive else {}
    candidates = _build_rotated_schedule(by_provider, 0, role="invariants", corpus_scores=corpus_scores, adaptive=adaptive)
    _prov_rank: dict[str, int] = {}
    for _cand in candidates:
        if _cand.provider not in _prov_rank:
            _prov_rank[_cand.provider] = len(_prov_rank)
    tournament_providers = sorted(
        [b for b in by_provider if b],
        key=lambda b: _prov_rank.get(b[0].provider, len(_prov_rank)),
    )
    results: list[VerifierResult] = []
    red_team_results: list[RedTeamResult] = []

    resolved_target = Path(target_path).expanduser().resolve() if target_path is not None else None
    resolved_workdir = Path(workdir).expanduser().resolve() if workdir is not None else None
    if resolved_workdir is None and resolved_target is not None:
        resolved_workdir = resolved_target.parent if resolved_target.is_file() else resolved_target

    resolved_files = tuple(Path(p).expanduser().resolve() for p in target_files)
    if not resolved_files and resolved_target is not None and resolved_target.is_file():
        resolved_files = (resolved_target,)

    detected_lang = target_language or _detect_target_language(
        resolved_target, resolved_files, resolved_workdir, code_context
    )
    target_module = (
        resolved_target.stem
        if (resolved_target is not None and resolved_target.is_file() and resolved_target.suffix == ".py")
        else None
    )

    axis_items = list(VERIFICATION_AXES.items())
    rt_count = (2 if len(by_provider) >= 4 else 1) if (enable_red_team and candidates) else 0
    max_workers = max(1, len(axis_items) + rt_count)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        axis_futs = [
            pool.submit(
                _query_axis_verifier,
                _build_rotated_schedule(tournament_providers, idx, role="invariants", corpus_scores=corpus_scores, adaptive=adaptive, preserve_provider_order=True),
                axis,
                prompt,
                code_context,
            )
            for idx, (axis, prompt) in enumerate(axis_items)
        ]
        rt_futs = [
            pool.submit(
                _run_red_team_attack,
                _build_rotated_schedule(tournament_providers, len(axis_items) + rt_idx, role="red_team", corpus_scores=corpus_scores, adaptive=adaptive, preserve_provider_order=True),
                code_context,
                spec,
                resolved_workdir,
                target_module,
                resolved_files,
                detected_lang,
            )
            for rt_idx in range(rt_count)
        ]
        for fut in concurrent.futures.as_completed(axis_futs):
            results.append(fut.result())
        for rt_fut in concurrent.futures.as_completed(rt_futs):
            red_team_results.append(rt_fut.result())

    cloud_valid_count = sum(1 for r in results if r.error is None)
    gpu_degraded_note: str | None = None

    if include_gpu_critic:
        spec_tmp: Path | None = None
        try:
            queue_timeout = min(120, max(30, gpu_timeout_s // 3))
            cmd = ["titan-critic", "--gpu-ensemble", "--gpu-queue-timeout", str(queue_timeout)]
            if spec.strip():
                with tempfile.NamedTemporaryFile("w", suffix="_spec.md", delete=False, encoding="utf-8") as sf:
                    sf.write(spec)
                    spec_tmp = Path(sf.name)
                cmd.extend(["--spec", str(spec_tmp)])
            if resolved_target is not None:
                cmd.append(str(resolved_target))
            elif resolved_workdir is not None:
                cmd.append(str(resolved_workdir))
            proc = _run_capped_subprocess(
                cmd,
                cwd=resolved_workdir,
                timeout_s=gpu_timeout_s,
                max_ram_mb=4096,
            )
            if proc.returncode == 0:
                parsed_findings, is_approved = _extract_findings(proc.stdout)
                approved = is_approved or ("APPROVED: ZERO FLAWS" in proc.stdout.upper() and not parsed_findings)
                results.append(
                    VerifierResult(
                        provider="kaggle-gpu",
                        axis="gpu_ensemble",
                        model="kaggle-dual-t4",
                        approved=approved,
                        defects=[] if approved else parsed_findings,
                        raw_output=proc.stdout,
                    )
                )
            else:
                err_msg = (proc.stderr or proc.stdout or f"exit={proc.returncode}").strip()[:500]
                results.append(
                    VerifierResult("kaggle-gpu", "gpu_ensemble", "kaggle-dual-t4", False, error=err_msg)
                )
                if cloud_valid_count >= 2:
                    gpu_degraded_note = f"Kaggle GPU ensemble exited {proc.returncode}; degraded gracefully using cloud quorum."
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            results.append(
                VerifierResult("kaggle-gpu", "gpu_ensemble", "kaggle-dual-t4", False, error=str(exc))
            )
            if cloud_valid_count >= 2:
                gpu_degraded_note = f"Kaggle GPU ensemble timed out/unavailable ({exc}); degraded gracefully using cloud quorum."
        finally:
            if spec_tmp is not None:
                spec_tmp.unlink(missing_ok=True)

    proven_failures: list[str] = []
    rt_advisory: list[str] = []
    for rt in red_team_results:
        is_real, msg = adjudicate_red_team_failure(rt)
        if is_real:
            if msg not in proven_failures:
                proven_failures.append(msg)
        elif msg:
            rt_advisory.append(msg)

    valid = [r for r in results if r.error is None]
    approved_count = sum(1 for r in valid if r.approved)
    ratio = (approved_count / len(valid)) if valid else 0.0

    defect_counts: dict[str, int] = {}
    for res in valid:
        seen_in_res: set[str] = set()
        for defect in res.defects:
            key = defect.strip()
            if key and key not in seen_in_res:
                seen_in_res.add(key)
                defect_counts[key] = defect_counts.get(key, 0) + 1

    cloud_results_only = [r for r in results if r.axis != "gpu_ensemble"]
    min_quorum = 2 if len(cloud_results_only) >= 3 else 1
    has_quorum = len(valid) >= min_quorum
    supermajority = (approved_count == len(valid)) if len(valid) < 3 else (ratio >= (2 / 3))
    ordered_defects = [
        d for d, _ in sorted(defect_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    grounded_defects, ungrounded_defects = filter_symbol_grounded_defects(
        ordered_defects,
        code_context,
        audited_files=audited_files,
    )
    corroborated = [d for d in grounded_defects if defect_counts.get(d, 0) >= 2]

    extra_notes = [gpu_degraded_note] if gpu_degraded_note else []
    if has_quorum and supermajority and not proven_failures and not corroborated:
        ranked_defects: list[str] = []
        advisory_notes = [*extra_notes, *grounded_defects, *ungrounded_defects, *rt_advisory]
        final_approved = True
    else:
        ranked_defects = grounded_defects
        advisory_notes = [*extra_notes, *ungrounded_defects, *rt_advisory]
        final_approved = False

    arbiter_cands = _build_rotated_schedule(by_provider, 0, role="arbiter", corpus_scores=corpus_scores, adaptive=adaptive)
    arbiter_plan = _run_arbiter_synthesis(arbiter_cands, proven_failures, ranked_defects)

    report = FusionReport(
        approved=final_approved,
        approval_ratio=round(ratio, 3),
        premortem_checks=premortem,
        proven_red_team_failures=proven_failures,
        ranked_defects=ranked_defects,
        arbiter_patch_plan=arbiter_plan,
        red_team_results=red_team_results,
        results=results,
        advisory_notes=advisory_notes,
    )

    if corpus_path is not None and (ranked_defects or proven_failures):
        corpus_path.parent.mkdir(parents=True, exist_ok=True)
        with corpus_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(report)) + "\n")

    return report


def _build_fusion_context(
    resolved_target: Path,
    max_total_chars: int = 20000,
) -> tuple[str, dict[str, int], tuple[Path, ...], Path]:
    """Expand target path into bounded source context, line-count map, file list, and workdir."""
    if resolved_target.is_dir():
        expanded = expand_target_paths([resolved_target])
        workdir = resolved_target
        base_root = resolved_target
    else:
        expanded = [resolved_target] if resolved_target.is_file() else []
        workdir = resolved_target.parent
        base_root = resolved_target.parent
        for parent in resolved_target.parents:
            if (parent / "go.mod").is_file() or (parent / "pyproject.toml").is_file():
                workdir = parent
                base_root = parent
                break

    if not expanded:
        return "", {}, (), workdir

    # Prioritize non-test production sources before test files while preserving deterministic order
    ordered = sorted(
        expanded,
        key=lambda p: (
            1 if (p.name.endswith("_test.go") or p.name.startswith("test_") or p.name.endswith("_test.py")) else 0,
            p.as_posix(),
        ),
    )

    file_records: list[tuple[str, str, int]] = []
    audited_files: dict[str, int] = {}
    for fp in ordered:
        text = fp.read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            continue
        try:
            rel = fp.relative_to(base_root).as_posix()
        except ValueError:
            rel = fp.name
        line_count = len(text.splitlines())
        audited_files[rel] = line_count
        audited_files[fp.name] = max(audited_files.get(fp.name, 0), line_count)
        file_records.append((rel, text, line_count))

    if not file_records:
        return "", audited_files, tuple(ordered), workdir

    total_chars = sum(len(t) for _, t, _ in file_records)
    chunks: list[str] = []
    if total_chars <= max_total_chars:
        for rel, text, lcnt in file_records:
            chunks.append(f"# --- {rel} ({lcnt} lines) ---\n{text}")
    else:
        remaining_budget = max_total_chars
        remaining_files = len(file_records)
        for rel, text, lcnt in file_records:
            fair_share = max(512, remaining_budget // remaining_files)
            if len(text) <= fair_share:
                chunks.append(f"# --- {rel} ({lcnt} lines) ---\n{text}")
                remaining_budget = max(0, remaining_budget - len(text))
            else:
                marker = "\n// ... [TRUNCATED BY CRITIC BUDGET] ...\n"
                take = max(256, fair_share - len(marker))
                nl = text.rfind("\n", 0, take)
                if nl >= take // 2:
                    take = nl
                chunks.append(f"# --- {rel} ({lcnt} lines) ---\n{text[:take]}{marker}")
                remaining_budget = max(0, remaining_budget - fair_share)
            remaining_files -= 1

    return "\n\n".join(chunks), audited_files, tuple(ordered), workdir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="titan-fusion",
        description="Frixion v7 (@intelligence): 5-Provider Failover + Language-Aware Red-Team Verifier.",
    )
    parser.add_argument("target", type=Path, help="File or directory to verify.")
    parser.add_argument("--spec", default="", help="Optional task specification for Gate 0.")
    parser.add_argument("--gpu", action="store_true", help="Include Kaggle Dual-T4 GPU critic.")
    parser.add_argument(
        "--gpu-timeout",
        type=int,
        default=360,
        help="Timeout in seconds for Kaggle GPU/CPU ensemble subprocess (default: 360).",
    )
    parser.add_argument("--no-red-team", action="store_true", help="Disable Red-Team execution.")
    parser.add_argument("--corpus", type=Path, default=None, help="Optional corpus JSONL path.")
    parser.add_argument(
        "--no-adaptive",
        action="store_true",
        help="Disable corpus-backed adaptive model scoring (deterministic tier order).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    resolved_target = args.target.expanduser().resolve()
    if not resolved_target.exists():
        print(f"Error: target not found: {resolved_target}", file=sys.stderr)
        return 1

    resolved_corpus = args.corpus.expanduser().resolve() if args.corpus is not None else None
    context, audited_files, target_files, workdir = _build_fusion_context(resolved_target)

    report = run_fusion_tournament(
        code_context=context,
        spec=args.spec,
        include_gpu_critic=args.gpu,
        enable_red_team=not args.no_red_team,
        workdir=workdir,
        corpus_path=resolved_corpus,
        target_path=resolved_target,
        gpu_timeout_s=args.gpu_timeout,
        target_files=target_files,
        audited_files=audited_files,
        adaptive=not args.no_adaptive,
    )
    print(json.dumps(asdict(report), indent=2))
    return 0 if report.approved else 1
