"""Multi-file spec+code critic with OpenRouter cascade, Kaggle fallback, and GPU ensemble."""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import http.client
import importlib.util
import json
import os
import re
import subprocess  # nosec B404
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING, Any

from titan_verify.adaptive_routing import resolve_kaggle_models

if TYPE_CHECKING or __package__:
    from titan_verify.run_on_kaggle import (
        KaggleJobResult,
        find_kaggle_command,
        resolve_kaggle_credentials,
        run_kaggle_job,
        validate_dataset_sources,
    )
else:
    _rok_path = Path(__file__).resolve().with_name("run_on_kaggle.py")
    _spec = importlib.util.spec_from_file_location("run_on_kaggle", _rok_path)
    if _spec is None or _spec.loader is None:
        raise RuntimeError(f"Unable to load sibling module: {_rok_path}")
    _rok = importlib.util.module_from_spec(_spec)
    sys.modules[_spec.name] = _rok
    _spec.loader.exec_module(_rok)
    KaggleJobResult = _rok.KaggleJobResult
    find_kaggle_command = _rok.find_kaggle_command
    resolve_kaggle_credentials = _rok.resolve_kaggle_credentials
    run_kaggle_job = _rok.run_kaggle_job
    validate_dataset_sources = _rok.validate_dataset_sources

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_MODELS: tuple[str, ...] = (
    "openrouter/free",
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
)
DEFAULT_OPENROUTER_MODEL = DEFAULT_OPENROUTER_MODELS[0]
DEFAULT_OPENROUTER_TIMEOUT = 25
DEFAULT_GPU_QUEUE_TIMEOUT = 360
GPU_CRITIC_MODEL = "qwen2.5-coder:32b"
CPU_CRITIC_MODEL = "qwen2.5-coder:7b"
CRITIC_WEIGHTS_DATASET_SLUG = "crysta-critic-weights"

PROMPT_TEMPLATE = """Perform a strict line-by-line code and invariant audit across {file_count} file(s): {file_list}.
Check:
1. Specification conformance: verify every invariant, boundary condition, and complexity bound in the spec holds in code.
2. Numerical stability: 1-ULP float drift, cancellation, NaN/Inf propagation, unanchored baselines, or coupled constraint contention.
3. Concurrency and resource bounds: lock ordering, TOCTOU races, unbounded loops, or O(N^2) bottlenecks under load.
4. Security and portability: path traversal, tar-slip, shell injection, XSS DOM sinks, hardcoded credentials, or OS-specific path bugs.
5. Silent failures: swallowed exceptions, off-by-one bounds, or cross-language tolerance mismatches.
Do NOT report code snippet truncation markers as defects.
Output ONLY numbered defects with exact fixes. If zero defects exist, output 'APPROVED: ZERO FLAWS'.

{spec_section}{bundle_text}
"""

OLLAMA_RUNNER_TEMPLATE = """from __future__ import annotations

import json
import os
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


def _resolve_active_model() -> str:
    input_root = Path("/kaggle/input")
    if input_root.is_dir():
        for modelfile in sorted(input_root.rglob("Modelfile")):
            proc = subprocess.run(
                ["ollama", "create", "crysta-critic", "-f", str(modelfile)],
                cwd=modelfile.parent,
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0:
                return "crysta-critic"
    subprocess.run(["ollama", "pull", MODEL_TAG], check=True)
    return MODEL_TAG


def main() -> None:
    os.environ.setdefault("OLLAMA_MODELS", "/tmp/ollama")
    Path(os.environ["OLLAMA_MODELS"]).mkdir(parents=True, exist_ok=True)
    print(f"Pre-installing zstd + curl & starting {{MODEL_TAG}} Critic on Kaggle...", flush=True)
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
        active_model = _resolve_active_model()
        payload = json.dumps(
            {{
                "model": active_model,
                "prompt": PROMPT_TEXT,
                "stream": False,
                "options": {{"temperature": 0.1, "num_predict": 1536, "num_ctx": 8192}},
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
        print(f"=== KAGGLE CRITIC REPORT ({{active_model}}) ===")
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
    """Outcome of a single-pass or ensemble spec+code critic audit."""

    backend: str  # "openrouter", "kaggle-32b-gpu", "kaggle-7b-cpu", or "ensemble"
    model: str
    report: str
    files: tuple[Path, ...]


def _is_clean_api_key(val: str) -> bool:
    """Return True if key is non-empty and free of control chars/whitespace."""
    return bool(val) and not any(ord(c) < 32 or ord(c) >= 127 or c.isspace() for c in val)


def resolve_openrouter_key(home: Path | None = None) -> str | None:
    """Locate a valid OpenRouter API key from environment, keys.env, or user config files."""
    raw_env = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if _is_clean_api_key(raw_env):
        return raw_env
    if raw_env:
        print(
            "WARN: OPENROUTER_API_KEY in environment contains invalid control/whitespace chars; checking keys.env fallback.",
            file=sys.stderr,
        )

    saved_env = _load_saved_env(home=home).get("OPENROUTER_API_KEY", "").strip()
    if _is_clean_api_key(saved_env):
        return saved_env

    base_home = Path.home() if home is None else home
    candidates = (
        base_home / ".gemini" / "openrouter_key",
        base_home / ".config" / "titan-verify" / "openrouter_key",
    )
    for key_file in candidates:
        if key_file.is_file():
            val = key_file.read_text(encoding="utf-8").strip()
            if _is_clean_api_key(val):
                return val
    return None


def _resolve_spec_text(spec_text: str | None, spec_file: Path | None) -> str | None:
    if spec_file is not None:
        resolved = spec_file.expanduser().resolve()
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
        candidate = Path(stripped).expanduser()
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8", errors="replace").strip()
    return stripped


SOURCE_EXTS: frozenset[str] = frozenset(
    {
        ".py",
        ".go",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".rs",
        ".c",
        ".cc",
        ".cpp",
        ".h",
        ".hpp",
        ".java",
        ".rb",
        ".sh",
    }
)
SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "vendor",
        "node_modules",
        "__pycache__",
        ".titan-verify",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "dist",
        "build",
    }
)


def expand_target_paths(paths: Sequence[str | Path]) -> list[Path]:
    """Recursively expand directory targets to sorted source files while skipping non-source dirs."""
    expanded: list[Path] = []
    seen: set[Path] = set()
    for item in paths:
        p = Path(item).expanduser().resolve()
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_symlink():
                    continue
                rel_parts = child.relative_to(p).parts
                if any(part in SKIP_DIRS for part in rel_parts):
                    continue
                if child.is_file() and child.suffix.lower() in SOURCE_EXTS and child not in seen:
                    seen.add(child)
                    expanded.append(child)
        elif p not in seen:
            seen.add(p)
            expanded.append(p)
    return expanded


def _expand_target_paths(paths: Sequence[str | Path]) -> list[Path]:
    return expand_target_paths(paths)


def build_multi_file_prompt(
    files: Sequence[str | Path],
    max_total_chars: int = 48000,
    spec_text: str | None = None,
) -> tuple[str, tuple[Path, ...]]:
    """Build a bounded single-pass prompt spanning optional spec and all target files."""
    expanded_files = expand_target_paths(files)
    if not expanded_files:
        raise ValueError("At least one target file is required.")

    resolved_files: list[Path] = []
    contents: list[tuple[str, str]] = []
    for resolved in expanded_files:
        if not resolved.is_file():
            raise FileNotFoundError(f"Target file not found: {resolved}")
        resolved_files.append(resolved)
        contents.append((resolved.name, resolved.read_text(encoding="utf-8", errors="replace")))

    if not any(text.strip() for _, text in contents):
        raise ValueError("Empty code payload: resolved target files contain 0 bytes of code.")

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
                nl = text.rfind("\n", 0, take)
                if nl >= take // 2:
                    take = nl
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
    payload_attempts: list[dict[str, Any]] = [
        {
            "model": chosen_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
            "max_tokens": 8192,
            "reasoning": {"enabled": False},
        },
        {
            "model": chosen_model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
            "max_tokens": 8192,
        },
    ]

    for attempt_idx, payload_dict in enumerate(payload_attempts):
        payload = json.dumps(payload_dict).encode("utf-8")
        req = urllib.request.Request(
            OPENROUTER_API_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "titan-verify/0.8.0",
                "HTTP-Referer": "https://github.com/Happyverma-create/titan-verify",
                "X-Title": "titan-verify-critic",
            },
            data=payload,
            method="POST",
        )
        deadline = time.monotonic() + float(timeout)
        print(f"OpenRouter -> {chosen_model} (timeout={timeout}s)...", file=sys.stderr, flush=True)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
                if isinstance(resp, http.client.HTTPResponse):
                    chunks: list[bytes] = []
                    raw_sock = getattr(getattr(getattr(resp, "fp", None), "raw", None), "_sock", None)
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError(f"wall-clock timeout after {timeout}s")
                        if raw_sock is not None:
                            with contextlib.suppress(OSError):
                                raw_sock.settimeout(remaining)
                        chunk = resp.read1(4096)
                        if not chunk:
                            break
                        chunks.append(chunk)
                    raw_bytes = b"".join(chunks)
                else:
                    raw_bytes = resp.read()
                data: dict[str, Any] = json.loads(raw_bytes.decode("utf-8"))
            choices = data.get("choices")
            if isinstance(choices, list) and choices:
                message = choices[0].get("message", {})
                raw_content = message.get("content")
                if isinstance(raw_content, list):
                    raw_content = "".join(
                        str(part.get("text", "")) for part in raw_content if isinstance(part, dict)
                    )
                content = raw_content.strip() if isinstance(raw_content, str) else ""
                if content:
                    return content
                reasoning_raw = message.get("reasoning_content") or message.get("reasoning") or ""
                reasoning_text = reasoning_raw.strip() if isinstance(reasoning_raw, str) else ""
                if "APPROVED: ZERO FLAWS" in reasoning_text.upper() or "\n1. " in reasoning_text:
                    return reasoning_text
            _fin = choices[0].get("finish_reason") if isinstance(choices, list) and choices else None
            _rlen = len(str((choices[0].get("message") or {}).get("reasoning") or "")) if isinstance(choices, list) and choices else 0
            print(
                f"OpenRouter ({chosen_model}) returned empty response (finish_reason={_fin}, reasoning_chars={_rlen}).",
                file=sys.stderr,
            )
            return None
        except urllib.error.HTTPError as exc:
            err_body = ""
            with contextlib.suppress(Exception):
                err_body = exc.read().decode("utf-8", errors="replace").strip()
            detail = f"HTTP {exc.code} {exc.reason}" + (f": {err_body[:500]}" if err_body else "")
            print(f"OpenRouter ({chosen_model}) error: {detail}", file=sys.stderr)
            if exc.code == 400 and attempt_idx == 0:
                continue
            return None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, KeyError) as exc:
            print(f"OpenRouter ({chosen_model}) unavailable ({exc}).", file=sys.stderr)
            return None
    return None


def _load_saved_env(home: Path | None = None) -> dict[str, str]:
    base_home = Path.home() if home is None else Path(home)
    kf = base_home / ".titan-verify" / "keys.env"
    if not kf.is_file():
        return {}
    out: dict[str, str] = {}
    for ln in kf.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = ln.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out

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
    gpu_queue_timeout: int = DEFAULT_GPU_QUEUE_TIMEOUT,
    dataset_sources: Sequence[str] | None = None,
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
        dataset_sources=dataset_sources,
    )


def _discover_available_dataset_sources(
    *,
    kaggle_dir: Path | None = None,
    username: str | None = None,
    home: Path | None = None,
) -> tuple[str, ...]:
    """Return ``(<username>/crysta-critic-weights,)`` when cached locally or published on Kaggle."""
    base_home = Path.home() if home is None else Path(home)
    state_file = base_home / ".titan-verify" / "corpus_state.json"
    if state_file.is_file():
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
            published = state.get("published_dataset_id")
            if isinstance(published, str) and "/" in published:
                return validate_dataset_sources((published,))
        except (OSError, json.JSONDecodeError, ValueError):
            pass

    try:
        auth = resolve_kaggle_credentials(kaggle_dir=kaggle_dir, username_override=username)
        kaggle_cmd = find_kaggle_command()
    except (RuntimeError, FileNotFoundError):
        return ()

    candidate = f"{auth.username}/{CRITIC_WEIGHTS_DATASET_SLUG}"
    env = os.environ.copy()
    env["KAGGLE_CONFIG_DIR"] = str(auth.kaggle_dir)
    try:
        proc = subprocess.run(  # nosec B603
            [*kaggle_cmd, "datasets", "status", candidate],
            env=env,
            capture_output=True,
            text=True,
            timeout=4,
        )
        if proc.returncode == 0:
            return (candidate,)
    except (OSError, subprocess.TimeoutExpired):
        return ()
    return ()


_ITEM_PREFIX_RE = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+")
_BANNER_RE = re.compile(r"^===\s*KAGGLE CRITIC REPORT.*?===$", re.IGNORECASE)


def _extract_findings(report_text: str) -> tuple[list[str], bool]:
    """Parse numbered or bulleted defect findings from a critic output block."""
    body_lines: list[str] = []
    for raw_line in report_text.splitlines():
        if _BANNER_RE.match(raw_line.strip()):
            continue
        body_lines.append(raw_line)

    body = "\n".join(body_lines).strip()
    if not body:
        return [], False
    if "APPROVED: ZERO FLAWS" in body.upper() and not _ITEM_PREFIX_RE.search(body):
        return [], True

    items: list[str] = []
    current: list[str] = []
    for line in body.splitlines():
        if _ITEM_PREFIX_RE.match(line):
            if current:
                items.append(" ".join(current).strip())
                current.clear()
            current.append(_ITEM_PREFIX_RE.sub("", line, count=1).strip())
        elif line.strip():
            if current:
                current.append(line.strip())
            else:
                current.append(line.strip())
        elif current:
            items.append(" ".join(current).strip())
            current.clear()
    if current:
        items.append(" ".join(current).strip())

    cleaned = [item for item in items if item and "APPROVED: ZERO FLAWS" not in item.upper()]
    return cleaned, not cleaned


def _normalize_for_dedupe(text: str) -> tuple[str, str, frozenset[str]]:
    lowered = text.lower().strip()
    heading = lowered.split(":", 1)[0] if ":" in lowered else ""
    heading_norm = re.sub(r"[^a-z0-9\s]+", " ", heading).strip()
    full_norm = re.sub(r"[^a-z0-9\s]+", " ", lowered)
    full_norm = re.sub(r"\s+", " ", full_norm).strip()
    tokens = frozenset(tok for tok in full_norm.split() if len(tok) >= 2)
    return heading_norm, full_norm, tokens


def _is_duplicate_finding(candidate: str, accepted: Sequence[str]) -> bool:
    cand_head, cand_full, cand_tokens = _normalize_for_dedupe(candidate)
    for prev in accepted:
        prev_head, prev_full, prev_tokens = _normalize_for_dedupe(prev)
        if cand_full == prev_full:
            return True
        if cand_head and prev_head and cand_head == prev_head:
            return True
        if SequenceMatcher(None, cand_full, prev_full).ratio() >= 0.80:
            return True
        if cand_tokens and prev_tokens:
            jaccard = len(cand_tokens & prev_tokens) / len(cand_tokens | prev_tokens)
            if jaccard >= 0.72:
                return True
    return False


def merge_ensemble_reports(
    leg_outputs: Sequence[tuple[str, str]],
    *,
    header_label: str = "OpenRouter + Kaggle-GPU",
) -> str:
    """Merge and deduplicate findings across concurrent ensemble critic legs."""
    unique_findings: list[str] = []
    saw_approval = False

    for _leg_name, text in leg_outputs:
        findings, approved = _extract_findings(text)
        if approved:
            saw_approval = True
        for item in findings[:64]:
            if not _is_duplicate_finding(item, unique_findings):
                unique_findings.append(item)

    header = f"=== ENSEMBLE CRITIC ({header_label}) ==="
    if not unique_findings:
        if saw_approval:
            return f"{header}\nAPPROVED: ZERO FLAWS"
        return f"{header}\nNo findings reported."
    numbered = "\n".join(f"{idx}. {item}" for idx, item in enumerate(unique_findings, start=1))
    return f"{header}\n{numbered}"


def _resolve_openrouter_models(openrouter_model: str | None) -> tuple[str, ...]:
    env_model = os.environ.get("TITAN_OPENROUTER_MODEL", "").strip()
    if openrouter_model:
        return (openrouter_model,)
    if env_model:
        return (env_model, *(m for m in DEFAULT_OPENROUTER_MODELS if m != env_model))
    return DEFAULT_OPENROUTER_MODELS


def _run_ensemble_critic(
    prompt: str,
    resolved_files: tuple[Path, ...],
    *,
    openrouter_model: str | None,
    openrouter_timeout: int,
    kaggle_dir: Path | None,
    username: str | None,
    home: Path | None,
    gpu_queue_timeout: int,
    dataset_sources: Sequence[str] | None,
    gpu_model: str | None = None,
    cpu_model: str | None = None,
) -> CriticResult:
    """Run OpenRouter cascade and Kaggle Dual-T4 GPU (with 7B CPU fallback) concurrently."""
    if dataset_sources is not None:
        resolved_ds = validate_dataset_sources(dataset_sources)
    else:
        resolved_ds = _discover_available_dataset_sources(
            kaggle_dir=kaggle_dir,
            username=username,
            home=home,
        )

    api_key = resolve_openrouter_key(home=home)
    model_chain = _resolve_openrouter_models(openrouter_model)

    def _or_leg() -> tuple[str, str] | None:
        if not api_key:
            return None
        return run_openrouter_cascade(
            prompt,
            api_key=api_key,
            models=model_chain,
            timeout=openrouter_timeout,
        )

    resolved_gpu_tag, resolved_cpu_tag = resolve_kaggle_models(
        gpu_model=gpu_model,
        cpu_model=cpu_model,
        default_gpu=GPU_CRITIC_MODEL,
        default_cpu=CPU_CRITIC_MODEL,
    )

    def _kaggle_leg() -> tuple[str, str, str]:
        gpu_err_msg = ""
        try:
            gpu_res = _run_kaggle_ollama_tier(
                prompt,
                model_tag=resolved_gpu_tag,
                gpu=True,
                title="titan-verify-32b-critic",
                kaggle_dir=kaggle_dir,
                username=username,
                gpu_queue_timeout=gpu_queue_timeout,
                dataset_sources=resolved_ds or None,
            )
            if gpu_res.returncode == 0 and gpu_res.log_text.strip():
                return "Kaggle-GPU", resolved_gpu_tag, gpu_res.log_text
            gpu_err_msg = gpu_res.status
        except (RuntimeError, subprocess.CalledProcessError, OSError) as exc:
            gpu_err_msg = str(exc)

        print(
            f"Ensemble GPU unavailable ({gpu_err_msg}) -> Falling back to Kaggle CPU Critic (7B)...",
            file=sys.stderr,
        )
        cpu_res = _run_kaggle_ollama_tier(
            prompt,
            model_tag=resolved_cpu_tag,
            gpu=False,
            title="titan-verify-7b-cpu-critic",
            kaggle_dir=kaggle_dir,
            username=username,
            gpu_queue_timeout=gpu_queue_timeout,
            dataset_sources=resolved_ds or None,
        )
        if cpu_res.returncode != 0 or not cpu_res.log_text.strip():
            raise RuntimeError(
                f"Kaggle GPU+CPU critic failed (rc={cpu_res.returncode}, status={cpu_res.status})."
            )
        return "Kaggle-CPU", resolved_cpu_tag, cpu_res.log_text

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        or_future = pool.submit(_or_leg)
        kaggle_future = pool.submit(_kaggle_leg)

        or_hit: tuple[str, str] | None = None
        or_err: Exception | None = None
        try:
            or_hit = or_future.result()
        except Exception as exc:
            or_err = exc

        kaggle_hit: tuple[str, str, str] | None = None
        kaggle_err: Exception | None = None
        try:
            kaggle_hit = kaggle_future.result()
        except Exception as exc:
            kaggle_err = exc

    legs: list[tuple[str, str]] = []
    models_used: list[str] = []
    labels: list[str] = []

    if or_hit is not None:
        or_used_model, or_report = or_hit
        legs.append(("OpenRouter", or_report))
        models_used.append(or_used_model)
        labels.append("OpenRouter")
    elif or_err is not None:
        print(f"Ensemble OpenRouter leg unavailable ({or_err}).", file=sys.stderr)

    if kaggle_hit is not None:
        kg_label, kg_model, kg_report = kaggle_hit
        legs.append((kg_label, kg_report))
        models_used.append(kg_model)
        labels.append(kg_label)
    elif kaggle_err is not None:
        print(f"Ensemble Kaggle leg unavailable ({kaggle_err}).", file=sys.stderr)

    if not legs:
        raise RuntimeError("All ensemble critic backends (OpenRouter and Kaggle GPU/CPU) failed.")

    header_label = " + ".join(labels)
    merged = merge_ensemble_reports(legs, header_label=header_label)
    return CriticResult(
        backend=f"ensemble ({header_label})",
        model=" + ".join(models_used),
        report=merged,
        files=resolved_files,
    )


def run_critic(
    target_files: Sequence[str | Path],
    *,
    spec_text: str | None = None,
    spec_file: Path | None = None,
    tier: str = "auto",
    openrouter_model: str | None = None,
    openrouter_timeout: int = DEFAULT_OPENROUTER_TIMEOUT,
    kaggle_dir: Path | None = None,
    username: str | None = None,
    home: Path | None = None,
    gpu_queue_timeout: int = DEFAULT_GPU_QUEUE_TIMEOUT,
    max_total_chars: int = 48000,
    gpu_ensemble: bool = False,
    dataset_sources: Sequence[str] | None = None,
    gpu_model: str | None = None,
    cpu_model: str | None = None,
) -> CriticResult:
    """Audit spec+code via OpenRouter cascade, Kaggle fallback, or concurrent GPU ensemble."""
    rc_gpu_tag, rc_cpu_tag = resolve_kaggle_models(
        gpu_model=gpu_model,
        cpu_model=cpu_model,
        default_gpu=GPU_CRITIC_MODEL,
        default_cpu=CPU_CRITIC_MODEL,
    )
    resolved_spec = _resolve_spec_text(spec_text, spec_file)
    prompt, resolved_files = build_multi_file_prompt(
        target_files,
        max_total_chars=max_total_chars,
        spec_text=resolved_spec,
    )
    if gpu_ensemble:
        return _run_ensemble_critic(
            prompt,
            resolved_files,
            openrouter_model=openrouter_model,
            openrouter_timeout=openrouter_timeout,
            kaggle_dir=kaggle_dir,
            username=username,
            home=home,
            gpu_queue_timeout=gpu_queue_timeout,
            dataset_sources=dataset_sources,
            gpu_model=rc_gpu_tag,
            cpu_model=rc_cpu_tag,
        )

    chosen_tier = tier.lower()
    if chosen_tier not in {"auto", "openrouter", "gpu", "cpu"}:
        raise ValueError(f"Invalid tier {tier!r}. Choose auto, openrouter, gpu, or cpu.")

    if chosen_tier in {"auto", "openrouter"}:
        api_key = resolve_openrouter_key(home=home)
        if api_key:
            model_chain = _resolve_openrouter_models(openrouter_model)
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
        gpu_status = ""
        try:
            gpu_res = _run_kaggle_ollama_tier(
                prompt,
                model_tag=rc_gpu_tag,
                gpu=True,
                title="titan-verify-32b-critic",
                kaggle_dir=kaggle_dir,
                username=username,
                gpu_queue_timeout=gpu_queue_timeout,
                dataset_sources=dataset_sources,
            )
            if gpu_res.returncode == 0 and gpu_res.log_text.strip():
                return CriticResult(
                    backend="kaggle-32b-gpu",
                    model=rc_gpu_tag,
                    report=gpu_res.log_text,
                    files=resolved_files,
                )
            gpu_status = gpu_res.status
        except (RuntimeError, subprocess.CalledProcessError, OSError) as exc:
            gpu_status = str(exc)
        if chosen_tier == "gpu":
            raise RuntimeError(f"Kaggle 32B GPU critic failed (status={gpu_status}).")
        print(
            f"GPU tier unavailable ({gpu_status}) -> Switching to Kaggle CPU Critic (7B)...",
            file=sys.stderr,
        )

    cpu_res = _run_kaggle_ollama_tier(
        prompt,
        model_tag=rc_cpu_tag,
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
        model=rc_cpu_tag,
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
        default=DEFAULT_GPU_QUEUE_TIMEOUT,
        help=f"Seconds before GPU queue falls back to Kaggle 7B CPU (default: {DEFAULT_GPU_QUEUE_TIMEOUT}).",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=48000,
        help="Maximum combined source characters in critic prompt (default: 48000).",
    )
    parser.add_argument(
        "--gpu-ensemble",
        action="store_true",
        help="Run OpenRouter cascade and Kaggle Dual-T4 GPU concurrently and merge findings.",
    )
    parser.add_argument(
        "--dataset",
        action="append",
        dest="datasets",
        default=None,
        help="Kaggle dataset source (user/slug) mounted via dataset_sources; repeatable.",
    )
    parser.add_argument(
        "--gpu-model",
        default=None,
        help=f"Override Kaggle GPU Ollama model tag (env: TITAN_KAGGLE_GPU_MODEL, default: {GPU_CRITIC_MODEL}).",
    )
    parser.add_argument(
        "--cpu-model",
        default=None,
        help=f"Override Kaggle CPU Ollama model tag (env: TITAN_KAGGLE_CPU_MODEL, default: {CPU_CRITIC_MODEL}).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ``titan-critic``."""
    args = build_parser().parse_args(argv)
    try:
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
            gpu_ensemble=args.gpu_ensemble,
            dataset_sources=args.datasets,
            gpu_model=args.gpu_model,
            cpu_model=args.cpu_model,
        )
    except (ValueError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"=== CRITIC REPORT ({result.backend} | {result.model}) ===")
    print(result.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
