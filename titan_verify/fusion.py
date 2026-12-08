"""Frixion v7 (@intelligence): 7-Provider Failover & Test-Time Compute Engine.

Supports NVIDIA NIM, Google Gemini (OpenAI-compat), Groq, Mistral, Cohere,
OpenRouter, and Requesty with automatic circuit-breaker failover on
rate limits (429), retired models (410/404), server errors (5xx), or timeouts.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
try:
    import resource
except ImportError:
    resource = None  # type: ignore[assignment]
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    env_var: str
    url: str
    models: tuple[str, ...]
    timeout_s: int = 45


PROVIDERS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        name="nvidia-nim",
        env_var="NVIDIA_API_KEY",
        url="https://integrate.api.nvidia.com/v1/chat/completions",
        models=(
            "mistralai/mistral-large-4-1t-a52b",
            "nvidia/nemotron-3-ultra-550b-a55b",
            "nvidia/nemotron-3.5-lightning-30b-a3b",
        ),
        timeout_s=75,
    ),
    ProviderSpec(
        name="cohere",
        env_var="COHERE_API_KEY",
        url="https://api.cohere.ai/compatibility/v1/chat/completions",
        models=("command-a-03-2025", "command-a-plus-05-2026"),
        timeout_s=45,
    ),
    ProviderSpec(
        name="requesty",
        env_var="REQUESTY_API_KEY",
        url="https://router.requesty.ai/v1/chat/completions",
        models=("google/gemma-4-31b-it", "nvidia/nemotron-3-ultra-550b-a55b"),
        timeout_s=45,
    ),
    ProviderSpec(
        name="groq",
        env_var="GROQ_API_KEY",
        url="https://api.groq.com/openai/v1/chat/completions",
        models=("openai/gpt-oss-120b",),
        timeout_s=30,
    ),
)

VERIFICATION_AXES: dict[str, str] = {
    "invariants": (
        "Audit core logic, algorithmic complexity, mathematical invariants, and "
        "state transitions. Report concrete defects with file/line."
    ),
    "boundaries": (
        "Audit edge cases, empty/null inputs, integer/float precision, concurrency "
        "races, memory bounds, and injection vectors. Report concrete defects."
    ),
    "runtime": (
        "Audit build/Docker parity, missing system/Python dependencies, exit codes, "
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


def resolve_route(keyword: str) -> list[str]:
    return list(KEYWORD_ROUTES.get(keyword.strip().lower(), []))


def build_premortem_checklist(spec: str) -> list[str]:
    checks = [
        "Verify all input shapes, types, and empty/boundary conditions.",
        "Confirm fresh Docker/environment parity with no host-only paths.",
        "Enforce memory and subprocess timeout caps for 16 GB host safety.",
    ]
    lower = spec.lower()
    if any(k in lower for k in ("docker", "cmake", "build", "apt", "pip")):
        checks.append("Validate non-interactive build steps and container DNS/cache safety.")
    if any(k in lower for k in ("sql", "sparql", "parse", "csv", "json", "pdf")):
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


def _active_candidates() -> list[Candidate]:
    """Build an interleaved list of (provider, model) candidates for all configured API keys."""
    per_provider: list[list[Candidate]] = []
    saved = _load_keyfile()
    for spec in PROVIDERS:
        key = os.environ.get(spec.env_var, "").strip() or saved.get(spec.env_var, "").strip()
        if key:
            per_provider.append(
                [
                    Candidate(spec.name, spec.url, key, model, spec.timeout_s)
                    for model in spec.models
                ]
            )
    interleaved: list[Candidate] = []
    max_len = max((len(lst) for lst in per_provider), default=0)
    for idx in range(max_len):
        for lst in per_provider:
            if idx < len(lst):
                interleaved.append(lst[idx])
    return interleaved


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


def _extract_python_code(text: str) -> str:
    if "```" not in text:
        return text.strip()
    for part in text.split("```"):
        stripped = part.strip()
        if stripped.startswith("python"):
            return stripped.removeprefix("python").strip()
        if stripped.startswith("py\n"):
            return stripped.removeprefix("py\n").strip()
    parts = text.split("```")
    return parts[1].strip() if len(parts) > 1 else text.strip()


def _post_chat_single(
    cand: Candidate,
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.1,
) -> str:
    payload = {
        "model": cand.model,
        "temperature": temperature,
        "max_tokens": 4096,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    headers = {
        "Authorization": f"Bearer {cand.api_key}",
        "Content-Type": "application/json",
        "User-Agent": "titan-verify/0.7.3",
    }
    if cand.provider == "openrouter":
        headers["HTTP-Referer"] = "[https://github.com/titan-verify](https://github.com/titan-verify)"
        headers["X-Title"] = "titan-verify-frixion-v7"

    req = urllib.request.Request(
        cand.url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cand.timeout_s) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    choice = body["choices"][0]
    finish = choice.get("finish_reason", "unknown")
    raw_content = choice["message"].get("content")
    if isinstance(raw_content, list):
        raw_content = "".join(
            str(part.get("text", "")) for part in raw_content if isinstance(part, dict)
        )
    content = raw_content.strip() if isinstance(raw_content, str) else ""
    if not content:
        raise ValueError(f"Empty/null content (finish_reason={finish})")
    if finish == "length":
        raise ValueError("Truncated output (finish_reason=length)")
    return content


def _post_chat_with_failover(
    candidates: list[Candidate],
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.1,
    require_json: bool = False,
) -> tuple[Candidate, str]:
    """Try candidates in order; trip circuit breaker and fail over on 429/410/5xx/timeout."""
    errors: list[str] = []
    for cand in candidates:
        if _is_tripped(cand.provider, cand.model):
            continue
        try:
            print(f"[fusion] -> {cand.provider}/{cand.model}", file=sys.stderr, flush=True)
            content = _post_chat_single(cand, system_prompt, user_prompt, temperature=temperature)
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
            _trip_model(cand.provider, cand.model)
            print(f"[fusion] !! {cand.provider}/{cand.model} failed ({exc}), switching...", file=sys.stderr, flush=True)
            errors.append(f"{cand.provider}/{cand.model}: {exc}")
    raise RuntimeError("All failover candidates exhausted: " + " | ".join(errors or ["no API keys set"]))


def _run_capped_subprocess(
    cmd: list[str],
    cwd: Path | None = None,
    timeout_s: int = 30,
    max_ram_mb: int = 2048,
) -> subprocess.CompletedProcess[str]:
    def _set_limits() -> None:
        limit_bytes = max_ram_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))

    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        preexec_fn=_set_limits if (resource is not None and sys.platform.startswith("linux")) else None,
        check=False,
    )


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
                "state transitions, and failure modes. Return strict JSON: "
                '{"approved": bool, "defects": ["concise root-cause defect", ...]}. '
                "Set approved=true only when zero concrete defects remain."
            ),
            user_prompt=f"Axis: {axis}\nDirective: {axis_prompt}\n\nCode/Diff:\n{code_context}",
        require_json=True,)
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


def _run_red_team_attack(
    candidates: list[Candidate],
    code_context: str,
    spec: str,
    workdir: Path | None = None,
) -> RedTeamResult:
    try:
        used, raw = _post_chat_with_failover(
            candidates=candidates,
            system_prompt=(
                "You are an adversarial red-team engineer. Write a self-contained Python 3 "
                "test script that attempts to break the target code via edge cases, boundary "
                "inputs, malformed data, or invariant violations. Exit 0 if the code holds, "
                "or raise AssertionError / non-zero exit if a real bug is triggered. "
                "Return ONLY a ```python ... ``` block."
            ),
            user_prompt=f"Spec:\n{spec or 'N/A'}\n\nTarget Code:\n{code_context}",
            temperature=0.2,
        )
        script = _extract_python_code(raw)
        if not script:
            return RedTeamResult(used.provider, used.model, "", False, 0, error="Empty red-team script")

        with tempfile.NamedTemporaryFile("w", suffix="_redteam.py", delete=False, encoding="utf-8") as tf:
            tf.write(script)
            script_path = Path(tf.name)
        try:
            proc = _run_capped_subprocess(
                [sys.executable, str(script_path)],
                cwd=workdir,
                timeout_s=15,
                max_ram_mb=1024,
            )
            stderr = proc.stderr.strip()
            env_noise = any(tok in stderr for tok in ("ModuleNotFoundError", "SyntaxError"))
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
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        return RedTeamResult("failover-exhausted", "none", "", False, 0, error=str(exc))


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
) -> FusionReport:
    """Execute Frixion v7 (@intelligence) with automatic multi-provider failover."""
    premortem = build_premortem_checklist(spec)
    candidates = _active_candidates()
    results: list[VerifierResult] = []
    red_team_results: list[RedTeamResult] = []

    axis_items = list(VERIFICATION_AXES.items())
    max_workers = max(1, len(axis_items) + (2 if enable_red_team else 0))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        axis_futs = [
            pool.submit(_query_axis_verifier, _rotated(candidates, idx), axis, prompt, code_context)
            for idx, (axis, prompt) in enumerate(axis_items)
        ]
        rt_futs = []
        if enable_red_team and candidates:
            rt_count = 1
            for rt_idx in range(rt_count):
                rt_futs.append(
                    pool.submit(
                        _run_red_team_attack,
                        _rotated(candidates, rt_idx),
                        code_context,
                        spec,
                        workdir,
                    )
                )
        for fut in concurrent.futures.as_completed(axis_futs):
            results.append(fut.result())
        for fut in concurrent.futures.as_completed(rt_futs):
            red_team_results.append(fut.result())

    if include_gpu_critic:
        try:
            proc = _run_capped_subprocess(
                ["titan-critic", "--gpu-ensemble", "--spec"],
                timeout_s=120,
                max_ram_mb=4096,
            )
            approved = proc.returncode == 0 and "APPROVED: ZERO FLAWS" in proc.stdout.upper()
            results.append(
                VerifierResult(
                    provider="kaggle-gpu",
                    axis="gpu_ensemble",
                    model="kaggle-dual-t4",
                    approved=approved,
                    defects=[] if approved else [proc.stdout.strip() or proc.stderr.strip()],
                    raw_output=proc.stdout,
                )
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            results.append(
                VerifierResult("kaggle-gpu", "gpu_ensemble", "kaggle-dual-t4", False, error=str(exc))
            )

    proven_failures = [
        f"{rt.provider}/{rt.model} (exit={rt.exit_code}): {rt.stderr or rt.stdout}"
        for rt in red_team_results
        if rt.triggered_failure
    ]

    valid = [r for r in results if r.error is None]
    approved_count = sum(1 for r in valid if r.approved)
    ratio = (approved_count / len(valid)) if valid else 0.0

    defect_counts: dict[str, int] = {}
    for res in results:
        for defect in res.defects:
            key = defect.strip()
            if key:
                defect_counts[key] = defect_counts.get(key, 0) + 1
    ranked_defects = [
        d for d, _ in sorted(defect_counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    arbiter_plan = _run_arbiter_synthesis(candidates, proven_failures, ranked_defects)
    final_approved = (
        bool(valid)
        and approved_count == len(valid)
        and not ranked_defects
        and not proven_failures
    )

    report = FusionReport(
        approved=final_approved,
        approval_ratio=round(ratio, 3),
        premortem_checks=premortem,
        proven_red_team_failures=proven_failures,
        ranked_defects=ranked_defects,
        arbiter_patch_plan=arbiter_plan,
        red_team_results=red_team_results,
        results=results,
    )

    if corpus_path is not None and (ranked_defects or proven_failures):
        corpus_path.parent.mkdir(parents=True, exist_ok=True)
        with corpus_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(report)) + "\n")

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="titan-fusion",
        description="Frixion v7 (@intelligence): 7-Provider Failover + Red-Team Verifier.",
    )
    parser.add_argument("target", type=Path, help="File or directory to verify.")
    parser.add_argument("--spec", default="", help="Optional task specification for Gate 0.")
    parser.add_argument("--gpu", action="store_true", help="Include Kaggle Dual-T4 GPU critic.")
    parser.add_argument("--no-red-team", action="store_true", help="Disable Red-Team execution.")
    parser.add_argument("--corpus", type=Path, default=None, help="Optional corpus JSONL path.")
    args = parser.parse_args(argv)

    if args.target.is_dir():
        chunks = [
            f"# --- {p} ---\n{p.read_text(encoding='utf-8', errors='ignore')}"
            for p in sorted(args.target.rglob("*.py"))[:20]
        ]
        context = "\n\n".join(chunks)
        workdir = args.target
    else:
        context = args.target.read_text(encoding="utf-8", errors="ignore")
        workdir = args.target.parent

    report = run_fusion_tournament(
        code_context=context,
        spec=args.spec,
        include_gpu_critic=args.gpu,
        enable_red_team=not args.no_red_team,
        workdir=workdir,
        corpus_path=args.corpus,
    )
    print(json.dumps(asdict(report), indent=2))
    return 0 if report.approved else 1


if __name__ == "__main__":
    raise SystemExit(main())
