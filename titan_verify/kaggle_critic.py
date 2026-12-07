"""Multi-file spec+code critic with OpenRouter cascade and Kaggle fallback."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING or __package__:
    from titan_verify.run_on_kaggle import KaggleJobResult, run_kaggle_job
else:
    _rok_path = Path(__file__).resolve().with_name("run_on_kaggle.py")
    _spec = importlib.util.spec_from_file_location("run_on_kaggle", _rok_path)
    if _spec is None or _spec.loader is None:
        raise RuntimeError(f"Unable to load sibling module: {_rok_path}")
    _rok = importlib.util.module_from_spec(_spec)
    sys.modules[_spec.name] = _rok
    _spec.loader.exec_module(_rok)
    KaggleJobResult = _rok.KaggleJobResult
    run_kaggle_job = _rok.run_kaggle_job

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_MODELS: tuple[str, ...] = (
    "qwen/qwen3-coder:free",
    "openai/gpt-oss-120b:free",
)
DEFAULT_OPENROUTER_MODEL = DEFAULT_OPENROUTER_MODELS[0]
DEFAULT_OPENROUTER_TIMEOUT = 25
GPU_CRITIC_MODEL = "qwen2.5-coder:32b"
CPU_CRITIC_MODEL = "qwen2.5-coder:7b"

PROMPT_TEMPLATE = """Perform a strict line-by-line code and invariant audit across {file_count} file(s): {file_list}.
Check:
1. Specification conformance: verify every invariant, boundary condition, and complexity bound in the spec holds in code.
2. Numerical stability: 1-ULP float drift, cancellation, NaN/Inf propagation, unanchored baselines, or coupled constraint contention.
3. Concurrency and resource bounds: lock ordering, TOCTOU races, unbounded loops, or O(N^2) bottlenecks under load.
4. Security and portability: path traversal, tar-slip, shell injection, XSS DOM sinks, hardcoded credentials, or OS-specific path bugs.
5. Silent failures: swallowed exceptions, off-by-one bounds, or cross-language tolerance mismatches.
Output ONLY numbered defects with exact fixes. If zero defects exist, output 'APPROVED: ZERO FLAWS'.

{spec_section}{bundle_text}
"""

OLLAMA_RUNNER_TEMPLATE = """from __future__ import annotations

import json
import subprocess
import time
import urllib.request
from pathlib import Path

MODEL_TAG = {model_tag!r}
PROMPT_TEXT = {prompt_text!r}
INSTALL_SCRIPT = Path("/tmp/ollama_install.sh")


def _wait_for_ollama(timeout_secs: int = 30) -> None:
    deadline = time.monotonic() + timeout_secs
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("Ollama server failed to become ready within timeout.")


def main() -> None:
    print(f"Pre-installing zstd + curl & starting {{MODEL_TAG}} Critic on Kaggle...")
    subprocess.run(["apt-get", "update", "-qq"], check=True)
    subprocess.run(["apt-get", "install", "-y", "-qq", "zstd", "curl", "ca-certificates"], check=True)
    subprocess.run(
        ["curl", "-fsSL", "https://ollama.com/install.sh", "-o", str(INSTALL_SCRIPT)],
        check=True,
    )
    subprocess.run(["sh", str(INSTALL_SCRIPT)], check=True)

    serve_proc = subprocess.Popen(
        ["ollama", "serve"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_for_ollama(timeout_secs=30)
        subprocess.run(["ollama", "pull", MODEL_TAG], check=True)
        payload = json.dumps(
            {{
                "model": MODEL_TAG,
                "prompt": PROMPT_TEXT,
                "stream": False,
                "options": {{"temperature": 0.1}},
            }}
        ).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=payload,
            headers={{"Content-Type": "application/json"}},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=600) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        print(f"=== KAGGLE CRITIC REPORT ({{MODEL_TAG}}) ===")
        print(body.get("response", "").strip())
    finally:
        serve_proc.terminate()
        try:
            serve_proc.wait(timeout=5)
        except Exception:
            serve_proc.kill()


if __name__ == "__main__":
    main()
"""


@dataclass(frozen=True)
class CriticResult:
    """Outcome of a single-pass spec+code critic audit."""

    backend: str  # "openrouter", "kaggle-32b-gpu", or "kaggle-7b-cpu"
    model: str
    report: str
    files: tuple[Path, ...]


def resolve_openrouter_key(home: Path | None = None) -> str | None:
    """Locate an OpenRouter API key from environment or user config files."""
    env_val = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if env_val:
        return env_val

    base_home = Path.home() if home is None else home
    candidates = (
        base_home / ".gemini" / "openrouter_key",
        base_home / ".config" / "titan-verify" / "openrouter_key",
    )
    for key_file in candidates:
        if key_file.is_file():
            val = key_file.read_text(encoding="utf-8").strip()
            if val:
                return val
    return None


def _resolve_spec_text(spec_text: str | None, spec_file: Path | None) -> str | None:
    if spec_file is not None:
        resolved = spec_file.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Spec file not found: {resolved}")
        return resolved.read_text(encoding="utf-8", errors="replace").strip()
    if spec_text is None:
        return None
    stripped = spec_text.strip()
    if not stripped:
        return None
    if stripped == "-":
        return sys.stdin.read().strip() or None
    if "\n" not in stripped and "<crysta_spec>" not in stripped:
        candidate = Path(stripped)
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace").strip()
    return stripped


def build_multi_file_prompt(
    files: Sequence[Path],
    max_total_chars: int = 48000,
    spec_text: str | None = None,
) -> tuple[str, tuple[Path, ...]]:
    """Build a bounded single-pass prompt spanning optional spec and all target files."""
    if not files:
        raise ValueError("At least one target file is required.")

    resolved_files: list[Path] = []
    contents: list[tuple[str, str]] = []
    for raw_path in files:
        resolved = Path(raw_path).resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Target file not found: {resolved}")
        resolved_files.append(resolved)
        contents.append((resolved.name, resolved.read_text(encoding="utf-8", errors="replace")))

    spec_section = ""
    file_budget = max_total_chars
    if spec_text and spec_text.strip():
        spec_limit = max(1024, max_total_chars // 4)
        trimmed_spec = spec_text.strip()[:spec_limit]
        spec_section = f"=== SPECIFICATION ===\n{trimmed_spec}\n\n"
        file_budget = max(1024, max_total_chars - len(spec_section))

    total_chars = sum(len(text) for _, text in contents)
    sections: list[str] = []
    if total_chars <= file_budget:
        for fname, text in contents:
            sections.append(f"=== FILE: {fname} ===\n{text}")
    else:
        remaining_budget = file_budget
        remaining_files = len(contents)
        for fname, text in contents:
            fair_share = max(512, remaining_budget // remaining_files)
            if len(text) <= fair_share:
                sections.append(f"=== FILE: {fname} ===\n{text}")
                remaining_budget = max(0, remaining_budget - len(text))
            else:
                marker = "\n... [TRUNCATED BY CRITIC BUDGET] ...\n"
                take = max(256, fair_share - len(marker))
                sections.append(f"=== FILE: {fname} ===\n{text[:take]}{marker}")
                remaining_budget = max(0, remaining_budget - fair_share)
            remaining_files -= 1

    bundle_text = "\n\n".join(sections)
    file_list = ", ".join(name for name, _ in contents)
    prompt = PROMPT_TEMPLATE.format(
        file_count=len(contents),
        file_list=file_list,
        spec_section=spec_section,
        bundle_text=bundle_text,
    )
    return prompt, tuple(resolved_files)


def build_ollama_runner_script(model_tag: str, prompt: str) -> str:
    """Render the self-contained Kaggle Ollama runner script with ``zstd`` pre-install."""
    return OLLAMA_RUNNER_TEMPLATE.format(model_tag=model_tag, prompt_text=prompt)


def run_openrouter_instant(
    prompt: str,
    api_key: str,
    model: str | None = None,
    timeout: int = DEFAULT_OPENROUTER_TIMEOUT,
) -> str | None:
    """Attempt single-pass OpenRouter audit; return report string or None on fallback."""
    if not OPENROUTER_API_URL.startswith("https://"):
        raise ValueError("OpenRouter endpoint must use HTTPS.")

    chosen_model = (
        model
        or os.environ.get("TITAN_OPENROUTER_MODEL", "").strip()
        or DEFAULT_OPENROUTER_MODEL
    )
    payload = json.dumps(
        {
            "model": chosen_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        OPENROUTER_API_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "titan-verify/0.6.0",
            "X-Title": "titan-verify-critic",
        },
        data=payload,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            data: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices")
        if isinstance(choices, list) and choices:
            message = choices[0].get("message", {})
            content = str(message.get("content", "")).strip()
            if content:
                return content
        print(f"OpenRouter ({chosen_model}) returned empty response.", file=sys.stderr)
        return None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, KeyError) as exc:
        print(f"OpenRouter ({chosen_model}) unavailable ({exc}).", file=sys.stderr)
        return None


def run_openrouter_cascade(
    prompt: str,
    api_key: str,
    models: Sequence[str] | None = None,
    timeout: int = DEFAULT_OPENROUTER_TIMEOUT,
) -> tuple[str, str] | None:
    """Try OpenRouter models in order and return ``(model, report)`` for the first hit."""
    candidates = tuple(models) if models else DEFAULT_OPENROUTER_MODELS
    for model_name in candidates:
        if timeout == DEFAULT_OPENROUTER_TIMEOUT:
            report = run_openrouter_instant(prompt, api_key=api_key, model=model_name)
        else:
            report = run_openrouter_instant(prompt, api_key=api_key, model=model_name, timeout=timeout)
        if report is not None:
            return model_name, report
    return None


def _run_kaggle_ollama_tier(
    prompt: str,
    *,
    model_tag: str,
    gpu: bool,
    title: str,
    kaggle_dir: Path | None = None,
    username: str | None = None,
    gpu_queue_timeout: int = 150,
) -> KaggleJobResult:
    runner_code = build_ollama_runner_script(model_tag=model_tag, prompt=prompt)
    return run_kaggle_job(
        script_path=None,
        script_code_override=runner_code,
        gpu=gpu,
        title=title,
        kaggle_dir=kaggle_dir,
        username=username,
        gpu_queue_timeout=gpu_queue_timeout,
    )


def run_critic(
    target_files: Sequence[Path],
    *,
    spec_text: str | None = None,
    spec_file: Path | None = None,
    tier: str = "auto",
    openrouter_model: str | None = None,
    openrouter_timeout: int = DEFAULT_OPENROUTER_TIMEOUT,
    kaggle_dir: Path | None = None,
    username: str | None = None,
    home: Path | None = None,
    gpu_queue_timeout: int = 150,
    max_total_chars: int = 48000,
) -> CriticResult:
    """Audit spec+code via OpenRouter cascade, falling back to Kaggle GPU/CPU when needed."""
    resolved_spec = _resolve_spec_text(spec_text, spec_file)
    prompt, resolved_files = build_multi_file_prompt(
        target_files,
        max_total_chars=max_total_chars,
        spec_text=resolved_spec,
    )
    chosen_tier = tier.lower()
    if chosen_tier not in {"auto", "openrouter", "gpu", "cpu"}:
        raise ValueError(f"Invalid tier {tier!r}. Choose auto, openrouter, gpu, or cpu.")

    if chosen_tier in {"auto", "openrouter"}:
        api_key = resolve_openrouter_key(home=home)
        if api_key:
            env_model = os.environ.get("TITAN_OPENROUTER_MODEL", "").strip()
            if openrouter_model:
                model_chain: tuple[str, ...] = (openrouter_model,)
            elif env_model:
                model_chain = (env_model, *(m for m in DEFAULT_OPENROUTER_MODELS if m != env_model))
            else:
                model_chain = DEFAULT_OPENROUTER_MODELS

            hit = run_openrouter_cascade(
                prompt,
                api_key=api_key,
                models=model_chain,
                timeout=openrouter_timeout,
            )
            if hit is not None:
                used_model, report = hit
                return CriticResult(
                    backend="openrouter",
                    model=used_model,
                    report=report,
                    files=resolved_files,
                )
            if chosen_tier == "openrouter":
                raise RuntimeError("OpenRouter tier failed across all configured models.")
        elif chosen_tier == "openrouter":
            raise RuntimeError("OpenRouter tier selected but no OPENROUTER_API_KEY was found.")

    if chosen_tier in {"auto", "gpu"}:
        gpu_res = _run_kaggle_ollama_tier(
            prompt,
            model_tag=GPU_CRITIC_MODEL,
            gpu=True,
            title="titan-verify-32b-critic",
            kaggle_dir=kaggle_dir,
            username=username,
            gpu_queue_timeout=gpu_queue_timeout,
        )
        if gpu_res.returncode == 0 and gpu_res.log_text.strip():
            return CriticResult(
                backend="kaggle-32b-gpu",
                model=GPU_CRITIC_MODEL,
                report=gpu_res.log_text,
                files=resolved_files,
            )
        if chosen_tier == "gpu":
            raise RuntimeError(f"Kaggle 32B GPU critic failed (status={gpu_res.status}).")
        print(
            f"GPU tier unavailable ({gpu_res.status}) -> Switching to Kaggle CPU Critic (7B)...",
            file=sys.stderr,
        )

    cpu_res = _run_kaggle_ollama_tier(
        prompt,
        model_tag=CPU_CRITIC_MODEL,
        gpu=False,
        title="titan-verify-7b-cpu-critic",
        kaggle_dir=kaggle_dir,
        username=username,
        gpu_queue_timeout=gpu_queue_timeout,
    )
    if cpu_res.returncode != 0:
        raise RuntimeError(
            f"Kaggle 7B CPU critic failed (returncode={cpu_res.returncode}, status={cpu_res.status})."
        )
    return CriticResult(
        backend="kaggle-7b-cpu",
        model=CPU_CRITIC_MODEL,
        report=cpu_res.log_text,
        files=resolved_files,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``titan-critic`` / ``kaggle_critic.py``."""
    parser = argparse.ArgumentParser(
        description="Audit <crysta_spec> and multi-file code via OpenRouter cascade or Kaggle fallback."
    )
    parser.add_argument(
        "target_files",
        nargs="+",
        type=Path,
        help="One or more source files to audit together.",
    )
    parser.add_argument(
        "--spec",
        default=None,
        help="Optional <crysta_spec> file path, inline text, or '-' for stdin.",
    )
    parser.add_argument(
        "--tier",
        choices=("auto", "openrouter", "gpu", "cpu"),
        default="auto",
        help="Force a specific tier or run full fallback cascade (default: auto).",
    )
    parser.add_argument(
        "--openrouter-model",
        default=None,
        help=f"Override OpenRouter model (default cascade: {' -> '.join(DEFAULT_OPENROUTER_MODELS)}).",
    )
    parser.add_argument(
        "--openrouter-timeout",
        type=int,
        default=DEFAULT_OPENROUTER_TIMEOUT,
        help=f"OpenRouter request timeout in seconds (default: {DEFAULT_OPENROUTER_TIMEOUT}).",
    )
    parser.add_argument(
        "--kaggle-dir",
        type=Path,
        default=None,
        help="Override Kaggle credential directory (default: ~/.kaggle).",
    )
    parser.add_argument(
        "--username",
        default=None,
        help="Optional Kaggle username override.",
    )
    parser.add_argument(
        "--gpu-queue-timeout",
        type=int,
        default=150,
        help="Seconds before GPU queue falls back to Kaggle 7B CPU (default: 150).",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=48000,
        help="Maximum combined source characters in critic prompt (default: 48000).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ``titan-critic``."""
    args = build_parser().parse_args(argv)
    result = run_critic(
        args.target_files,
        spec_text=args.spec,
        tier=args.tier,
        openrouter_model=args.openrouter_model,
        openrouter_timeout=args.openrouter_timeout,
        kaggle_dir=args.kaggle_dir,
        username=args.username,
        gpu_queue_timeout=args.gpu_queue_timeout,
        max_total_chars=args.max_chars,
    )
    print(f"=== CRITIC REPORT ({result.backend} | {result.model}) ===")
    print(result.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
