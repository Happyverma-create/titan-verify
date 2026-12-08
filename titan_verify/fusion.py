"""Frixion v7 (@intelligence): Test-Time Compute Reasoning Engine.

Combines Gate 0 Pre-Mortem, Executable Red-Team Counterexample Synthesis,
Dual-Provider BoN-MAV (OpenRouter + NVIDIA NIM), Kaggle Dual-T4 GPU critique,
and an Execution-Grounded Arbiter with Linux RLIMIT_AS memory safety.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import resource
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
NVIDIA_NIM_URL = "https://integrate.api.nvidia.com/v1/chat/completions"

DEFAULT_OPENROUTER_MODELS: tuple[str, ...] = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-lightning:free",
    "openrouter/free",
)

DEFAULT_NVIDIA_MODELS: tuple[str, ...] = (
    "mistralai/mistral-large-4-1t-a52b",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    "nvidia/nemotron-3-ultra-550b-a55b",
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


@dataclass(frozen=True)
class VerifierResult:
    """Single-axis verification output from one provider/model or local critic."""

    provider: str
    axis: str
    model: str
    approved: bool
    defects: list[str] = field(default_factory=list)
    raw_output: str = ""
    error: str | None = None


@dataclass(frozen=True)
class RedTeamResult:
    """Executable adversarial counterexample result."""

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
    """Aggregated Frixion v7 (@intelligence) reasoning and verification verdict."""

    approved: bool
    approval_ratio: float
    premortem_checks: list[str]
    proven_red_team_failures: list[str]
    ranked_defects: list[str]
    arbiter_patch_plan: str
    red_team_results: list[RedTeamResult]
    results: list[VerifierResult]


def resolve_route(keyword: str) -> list[str]:
    """Return ordered execution gates for a router keyword."""
    return list(KEYWORD_ROUTES.get(keyword.strip().lower(), []))


def build_premortem_checklist(spec: str) -> list[str]:
    """Gate 0: Deterministic baseline pre-mortem checklist."""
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


def _extract_json_object(text: str) -> dict[str, Any]:
    """Extract a JSON object even if wrapped in Markdown fences or prose."""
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
        return dict(json.loads(cleaned[start : end + 1]))
    approved = "APPROVED: ZERO FLAWS" in text.upper()
    return {"approved": approved, "defects": [] if approved else [text[:240]]}


def _extract_python_code(text: str) -> str:
    """Extract Python code from fenced markdown or return raw text."""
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


def _post_chat(
    provider: str,
    url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    timeout_s: int = 120,
    temperature: float = 0.1,
) -> str:
    """Issue an OpenAI-compatible chat completion request."""
    payload = {
        "model": model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if provider == "openrouter":
        headers["HTTP-Referer"] = "[https://github.com/titan-verify](https://github.com/titan-verify)"
        headers["X-Title"] = "titan-verify-frixion-v7"

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    return str(body["choices"][0]["message"]["content"]).strip()


def _run_capped_subprocess(
    cmd: list[str],
    cwd: Path | None = None,
    timeout_s: int = 30,
    max_ram_mb: int = 2048,
) -> subprocess.CompletedProcess[str]:
    """Execute a subprocess with hard Linux virtual-memory and timeout caps."""

    def _set_limits() -> None:
        limit_bytes = max_ram_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))

    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        preexec_fn=_set_limits if sys.platform.startswith("linux") else None,
        check=False,
    )


def _query_axis_verifier(
    provider: str,
    url: str,
    api_key: str,
    model: str,
    axis: str,
    axis_prompt: str,
    code_context: str,
) -> VerifierResult:
    """Run one BoN-MAV verification axis against OpenRouter or NVIDIA NIM."""
    if not api_key:
        return VerifierResult(
            provider=provider,
            axis=axis,
            model=model,
            approved=False,
            error=f"API key not set for {provider}",
        )
    try:
        content = _post_chat(
            provider=provider,
            url=url,
            api_key=api_key,
            model=model,
            system_prompt=(
                "You are a senior systems verifier. Reason carefully through invariants, "
                "state transitions, and failure modes. Return strict JSON: "
                '{"approved": bool, "defects": ["concise root-cause defect", ...]}. '
                "Set approved=true only when zero concrete defects remain."
            ),
            user_prompt=f"Axis: {axis}\nDirective: {axis_prompt}\n\nCode/Diff:\n{code_context}",
        )
        parsed = _extract_json_object(content)
        return VerifierResult(
            provider=provider,
            axis=axis,
            model=model,
            approved=bool(parsed.get("approved", False)),
            defects=[str(d) for d in parsed.get("defects", []) if str(d).strip()],
            raw_output=content,
        )
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
        return VerifierResult(
            provider=provider,
            axis=axis,
            model=model,
            approved=False,
            error=str(exc),
        )


def _run_red_team_attack(
    provider: str,
    url: str,
    api_key: str,
    model: str,
    code_context: str,
    spec: str,
    workdir: Path | None = None,
) -> RedTeamResult:
    """Synthesize and execute an adversarial Python counterexample script."""
    if not api_key:
        return RedTeamResult(
            provider=provider,
            model=model,
            reproducer_code="",
            triggered_failure=False,
            exit_code=0,
            error=f"API key not set for {provider}",
        )
    try:
        raw = _post_chat(
            provider=provider,
            url=url,
            api_key=api_key,
            model=model,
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
            return RedTeamResult(
                provider=provider,
                model=model,
                reproducer_code="",
                triggered_failure=False,
                exit_code=0,
                error="Empty red-team script",
            )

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
                provider=provider,
                model=model,
                reproducer_code=script,
                triggered_failure=proven,
                exit_code=proc.returncode,
                stdout=proc.stdout.strip()[:1000],
                stderr=stderr[:1000],
            )
        finally:
            script_path.unlink(missing_ok=True)
    except (urllib.error.URLError, TimeoutError, subprocess.TimeoutExpired, OSError, KeyError, ValueError) as exc:
        return RedTeamResult(
            provider=provider,
            model=model,
            reproducer_code="",
            triggered_failure=False,
            exit_code=0,
            error=str(exc),
        )


def _run_arbiter_synthesis(
    proven_failures: list[str],
    ranked_defects: list[str],
    or_key: str,
    nv_key: str,
) -> str:
    """Execution-Grounded Arbiter: fuse proven tracebacks and critic defects into one patch plan."""
    if not proven_failures and not ranked_defects:
        return "APPROVED: ZERO FLAWS — No proven counterexamples or verifier defects."

    provider, url, key, model = (
        ("nvidia-nim", NVIDIA_NIM_URL, nv_key, DEFAULT_NVIDIA_MODELS[0])
        if nv_key
        else ("openrouter", OPENROUTER_URL, or_key, DEFAULT_OPENROUTER_MODELS[0])
    )
    if not key:
        lines = ["Arbiter unavailable (no API key). Raw prioritized defects:"]
        lines.extend(f"- [PROVEN] {f}" for f in proven_failures)
        lines.extend(f"- [CRITIC] {d}" for d in ranked_defects)
        return "\n".join(lines)

    try:
        return _post_chat(
            provider=provider,
            url=url,
            api_key=key,
            model=model,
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
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError):
        return "\n".join(
            [*(f"[PROVEN] {f}" for f in proven_failures), *(f"[CRITIC] {d}" for d in ranked_defects)]
        )


def run_fusion_tournament(
    code_context: str,
    spec: str = "",
    openrouter_models: tuple[str, ...] = DEFAULT_OPENROUTER_MODELS,
    nvidia_models: tuple[str, ...] = DEFAULT_NVIDIA_MODELS,
    include_gpu_critic: bool = False,
    enable_red_team: bool = True,
    workdir: Path | None = None,
    corpus_path: Path | None = None,
) -> FusionReport:
    """Execute full Frixion v7 (@intelligence) reasoning & verification loop."""
    premortem = build_premortem_checklist(spec)
    results: list[VerifierResult] = []
    red_team_results: list[RedTeamResult] = []

    or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    nv_key = os.environ.get("NVIDIA_API_KEY", "").strip()

    axis_tasks: list[tuple[str, str, str, str, str, str]] = []
    for idx, (axis, prompt) in enumerate(VERIFICATION_AXES.items()):
        if or_key or not nv_key:
            axis_tasks.append(
                ("openrouter", OPENROUTER_URL, or_key, openrouter_models[idx % len(openrouter_models)], axis, prompt)
            )
        if nv_key:
            axis_tasks.append(
                ("nvidia-nim", NVIDIA_NIM_URL, nv_key, nvidia_models[idx % len(nvidia_models)], axis, prompt)
            )

    red_team_tasks: list[tuple[str, str, str, str]] = []
    if enable_red_team:
        if nv_key:
            red_team_tasks.append(("nvidia-nim", NVIDIA_NIM_URL, nv_key, nvidia_models[0]))
        if or_key:
            red_team_tasks.append(("openrouter", OPENROUTER_URL, or_key, openrouter_models[0]))

    max_workers = max(1, len(axis_tasks) + len(red_team_tasks))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        axis_futs = [
            pool.submit(_query_axis_verifier, p, u, k, m, a, pr, code_context)
            for p, u, k, m, a, pr in axis_tasks
        ]
        rt_futs = [
            pool.submit(_run_red_team_attack, p, u, k, m, code_context, spec, workdir)
            for p, u, k, m in red_team_tasks
        ]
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
                VerifierResult(
                    provider="kaggle-gpu",
                    axis="gpu_ensemble",
                    model="kaggle-dual-t4",
                    approved=False,
                    error=str(exc),
                )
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

    arbiter_plan = _run_arbiter_synthesis(proven_failures, ranked_defects, or_key, nv_key)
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
    """CLI entrypoint for `titan-fusion` (@intelligence mode)."""
    parser = argparse.ArgumentParser(
        prog="titan-fusion",
        description="Frixion v7 (@intelligence): Red-Team + OpenRouter/NVIDIA NIM Fusion Verifier.",
    )
    parser.add_argument("target", type=Path, help="File or directory to verify.")
    parser.add_argument("--spec", default="", help="Optional task specification for Gate 0.")
    parser.add_argument("--gpu", action="store_true", help="Include Kaggle Dual-T4 GPU critic.")
    parser.add_argument(
        "--no-red-team",
        action="store_true",
        help="Disable executable adversarial counterexample synthesis.",
    )
    parser.add_argument(
        "--corpus",
        type=Path,
        default=None,
        help="Optional training_corpus.jsonl path for defect logging.",
    )
    args = parser.parse_args(argv)

    if args.target.is_dir():
        chunks = []
        for p in sorted(args.target.rglob("*.py"))[:20]:
            chunks.append(f"# --- {p} ---\n{p.read_text(encoding='utf-8', errors='ignore')}")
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
