"""Tests for Kaggle tar.gz bundling, credentials, standalone execution, and spec+code critic."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path
from typing import Any
from urllib.error import URLError

import pytest

from titan_verify import kaggle_critic, run_on_kaggle


def test_resolve_kaggle_credentials_supports_both_formats(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Supports both kaggle.json and access_token + username without leaking secrets."""
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
    monkeypatch.delenv("KAGGLE_CONFIG_DIR", raising=False)

    kjson_dir = tmp_path / "k1"
    kjson_dir.mkdir()
    (kjson_dir / "kaggle.json").write_text(
        json.dumps({"username": "alice", "key": "secret-val-1"}),
        encoding="utf-8",
    )
    auth1 = run_on_kaggle.resolve_kaggle_credentials(kaggle_dir=kjson_dir)
    assert auth1.username == "alice"
    assert auth1.auth_mode == "kaggle.json"
    assert "secret-val-1" not in repr(auth1)

    tok_dir = tmp_path / "k2"
    tok_dir.mkdir()
    (tok_dir / "access_token").write_text("secret-token-2\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="no username"):
        run_on_kaggle.resolve_kaggle_credentials(kaggle_dir=tok_dir)

    (tok_dir / "username").write_text("bob\n", encoding="utf-8")
    auth2 = run_on_kaggle.resolve_kaggle_credentials(kaggle_dir=tok_dir)
    assert auth2.username == "bob"
    assert auth2.auth_mode == "access_token+username"
    assert "secret-token-2" not in repr(auth2)


def test_build_tar_gz_bundle_excludes_secrets_and_executes_roundtrip(tmp_path: Path) -> None:
    """--dir bundling strips secrets/caches, stays deterministic, and executes extracted code."""
    proj = tmp_path / "sample_proj"
    (proj / "pkg").mkdir(parents=True)
    (proj / ".git").mkdir()
    (proj / "__pycache__").mkdir()

    (proj / "pkg" / "__init__.py").write_text("VALUE = 42\n", encoding="utf-8")
    (proj / "runner.py").write_text(
        "from pkg import VALUE\nfrom pathlib import Path\nPath('ok.txt').write_text(str(VALUE))\n",
        encoding="utf-8",
    )
    (proj / ".git" / "config").write_text("git-internal", encoding="utf-8")
    (proj / "__pycache__" / "x.pyc").write_bytes(b"pyc")
    (proj / "kaggle.json").write_text('{"username":"x","key":"y"}', encoding="utf-8")
    (proj / "access_token").write_text("do-not-bundle", encoding="utf-8")
    (proj / "openrouter_key").write_text("do-not-bundle", encoding="utf-8")
    (proj / ".env").write_text("API=secret", encoding="utf-8")
    (proj / "private.pem").write_text("pem", encoding="utf-8")
    (proj / "old.bak").write_text("bak", encoding="utf-8")

    b1 = run_on_kaggle.build_tar_gz_bundle(proj)
    b2 = run_on_kaggle.build_tar_gz_bundle(proj)
    assert b1.archive_bytes == b2.archive_bytes
    assert set(b1.files) == {"pkg/__init__.py", "runner.py"}

    main_py = run_on_kaggle.build_bootstrap_main_py(
        bundle_gz_bytes=b1.archive_bytes,
        script_code=(proj / "runner.py").read_text(encoding="utf-8"),
    )
    exec_dir = tmp_path / "remote_exec"
    exec_dir.mkdir()
    bootstrap_file = exec_dir / "main.py"
    bootstrap_file.write_text(main_py, encoding="utf-8")

    subprocess.run([sys.executable, str(bootstrap_file)], cwd=exec_dir, check=True)
    assert (exec_dir / "titan_workspace" / "ok.txt").read_text(encoding="utf-8") == "42"


def test_bootstrap_blocks_tar_slip_traversal(tmp_path: Path) -> None:
    """Generated bundle extractor rejects ../ path traversal inside tar.gz archives."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        payload = b"pwned"
        info = tarfile.TarInfo(name="../escape.txt")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))

    main_py = run_on_kaggle.build_bootstrap_main_py(
        bundle_gz_bytes=buf.getvalue(),
        cmd=["__PYTHON__", "-c", "print('ok')"],
    )
    exec_dir = tmp_path / "exec_slip"
    exec_dir.mkdir()
    bootstrap_file = exec_dir / "main.py"
    bootstrap_file.write_text(main_py, encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(bootstrap_file)],
        cwd=exec_dir,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert "unsafe tar member" in proc.stderr.lower()
    assert not (tmp_path / "escape.txt").exists()


def test_multi_file_critic_prompt_spec_budget_and_zstd_ollama(tmp_path: Path) -> None:
    """Critic bundles <crysta_spec> + nargs='+' files, allocates budgets, and pre-installs zstd."""
    f1 = tmp_path / "alpha.py"
    f2 = tmp_path / "beta.py"
    f3 = tmp_path / "gamma.py"
    spec_file = tmp_path / "spec.md"
    f1.write_text("A" * 5000, encoding="utf-8")
    f2.write_text("B" * 200, encoding="utf-8")
    f3.write_text("C" * 5000, encoding="utf-8")
    spec_file.write_text("<crysta_spec>Invariant: energy >= 0</crysta_spec>", encoding="utf-8")

    prompt, resolved = kaggle_critic.build_multi_file_prompt(
        [f1, f2, f3],
        max_total_chars=3000,
        spec_text=spec_file.read_text(encoding="utf-8"),
    )
    assert len(resolved) == 3
    assert "=== SPECIFICATION ===" in prompt
    assert "Invariant: energy >= 0" in prompt
    assert "=== FILE: alpha.py ===" in prompt
    assert "=== FILE: beta.py ===" in prompt
    assert "=== FILE: gamma.py ===" in prompt
    assert "B" * 200 in prompt

    ollama_script = kaggle_critic.build_ollama_runner_script("qwen2.5-coder:32b", prompt)
    assert '"zstd"' in ollama_script
    assert "shell=True" not in ollama_script
    assert ollama_script.index('"zstd"') < ollama_script.index('["sh", str(INSTALL_SCRIPT)]')

    parsed = kaggle_critic.build_parser().parse_args(["--spec", str(spec_file), str(f1), str(f2), str(f3)])
    assert len(parsed.target_files) == 3
    assert parsed.spec == str(spec_file)
    assert parsed.openrouter_timeout == 25


def test_critic_openrouter_dual_model_cascade_and_spec_bundle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OpenRouter cascades qwen/qwen3-coder:free -> openai/gpt-oss-120b:free with 25s timeout before Kaggle."""
    target = tmp_path / "core.py"
    target.write_text("def f(x: int) -> int:\n    return x + 1\n", encoding="utf-8")
    spec = tmp_path / "spec.md"
    spec.write_text("<crysta_spec>Invariant: f(x) > x</crysta_spec>", encoding="utf-8")

    monkeypatch.setenv("OPENROUTER_API_KEY", "or-dummy-key")
    monkeypatch.delenv("TITAN_OPENROUTER_MODEL", raising=False)
    seen_models: list[str] = []
    seen_timeouts: list[int | float | None] = []
    captured_prompts: list[str] = []

    class _FakeResp:
        def __init__(self, body: dict[str, Any]) -> None:
            self._body = json.dumps(body).encode("utf-8")

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

    def fake_urlopen(req: urllib.request.Request, timeout: int | None = None) -> _FakeResp:
        assert isinstance(req.data, bytes)
        payload = json.loads(req.data.decode("utf-8"))
        model = str(payload["model"])
        seen_models.append(model)
        seen_timeouts.append(timeout)
        captured_prompts.append(str(payload["messages"][0]["content"]))
        if model == kaggle_critic.DEFAULT_OPENROUTER_MODEL:
            raise URLError("rate-limited")
        return _FakeResp({"choices": [{"message": {"content": "APPROVED: ZERO FLAWS"}}]})

    kaggle_called = False

    def fail_if_kaggle(*args: Any, **kwargs: Any) -> run_on_kaggle.KaggleJobResult:
        nonlocal kaggle_called
        kaggle_called = True
        raise AssertionError("Kaggle must not be called when OpenRouter succeeds")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(kaggle_critic, "run_kaggle_job", fail_if_kaggle)

    res = kaggle_critic.run_critic([target], spec_file=spec)
    assert res.backend == "openrouter"
    assert res.model == kaggle_critic.DEFAULT_OPENROUTER_MODELS[1]
    assert seen_models == list(kaggle_critic.DEFAULT_OPENROUTER_MODELS[:2])
    assert seen_timeouts == [25, 25]
    assert "Invariant: f(x) > x" in captured_prompts[0]
    assert not kaggle_called


def test_critic_cascade_openrouter_to_32b_gpu_to_7b_cpu(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cascade tries OpenRouter -> Kaggle 32B GPU -> Kaggle 7B CPU automatically."""
    target = tmp_path / "core.py"
    target.write_text("def f(x: int) -> int:\n    return x + 1\n", encoding="utf-8")

    monkeypatch.setenv("OPENROUTER_API_KEY", "or-dummy-key")
    orig_openrouter = kaggle_critic.run_openrouter_instant
    monkeypatch.setattr(
        kaggle_critic,
        "run_openrouter_instant",
        lambda prompt, api_key, model=None: "APPROVED: ZERO FLAWS",
    )
    res1 = kaggle_critic.run_critic([target])
    assert res1.backend == "openrouter"
    assert "APPROVED" in res1.report

    monkeypatch.setattr(kaggle_critic, "run_openrouter_instant", orig_openrouter)
    calls: list[tuple[bool, str]] = []

    def fake_urlopen(*args: Any, **kwargs: Any) -> Any:
        raise URLError("offline")

    def fake_kaggle_gpu_ok(
        script_path: Path | None = None,
        *,
        gpu: bool = False,
        title: str = "",
        **kwargs: Any,
    ) -> run_on_kaggle.KaggleJobResult:
        calls.append((gpu, title))
        return run_on_kaggle.KaggleJobResult(
            returncode=0,
            status="complete",
            kernel_id="user/titan",
            output_dir=tmp_path,
            log_text="=== KAGGLE CRITIC REPORT ===\nAPPROVED: ZERO FLAWS",
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(kaggle_critic, "run_kaggle_job", fake_kaggle_gpu_ok)
    res2 = kaggle_critic.run_critic([target])
    assert res2.backend == "kaggle-32b-gpu"
    assert calls == [(True, "titan-verify-32b-critic")]

    calls.clear()

    def fake_kaggle_gpu_timeout_then_cpu(
        script_path: Path | None = None,
        *,
        gpu: bool = False,
        title: str = "",
        **kwargs: Any,
    ) -> run_on_kaggle.KaggleJobResult:
        calls.append((gpu, title))
        if gpu:
            return run_on_kaggle.KaggleJobResult(
                returncode=2,
                status="gpu_queue_timeout",
                kernel_id="user/titan-32b",
                output_dir=tmp_path,
                log_text="",
            )
        return run_on_kaggle.KaggleJobResult(
            returncode=0,
            status="complete",
            kernel_id="user/titan-7b",
            output_dir=tmp_path,
            log_text="=== KAGGLE CRITIC REPORT ===\n1. Check edge case.",
        )

    monkeypatch.setattr(kaggle_critic, "run_kaggle_job", fake_kaggle_gpu_timeout_then_cpu)
    res3 = kaggle_critic.run_critic([target])
    assert res3.backend == "kaggle-7b-cpu"
    assert res3.model == "qwen2.5-coder:7b"
    assert calls == [(True, "titan-verify-32b-critic"), (False, "titan-verify-7b-cpu-critic")]


def test_standalone_bridge_scripts_execute_outside_package(tmp_path: Path) -> None:
    """Copied run_on_kaggle.py and kaggle_critic.py run standalone without titan_verify installed."""
    pkg_dir = Path(__file__).resolve().parent.parent / "titan_verify"
    bridge_dir = tmp_path / "kaggle_bridge"
    bridge_dir.mkdir()
    for name in ("run_on_kaggle.py", "kaggle_critic.py"):
        shutil.copy2(pkg_dir / name, bridge_dir / name)

    for name in ("run_on_kaggle.py", "kaggle_critic.py"):
        proc = subprocess.run(
            [sys.executable, str(bridge_dir / name), "--help"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        )
        assert "usage:" in proc.stdout.lower()


def test_run_on_kaggle_dataset_sources_in_kernel_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--dataset <user/slug> populates dataset_sources in kernel-metadata.json and rejects bad slugs."""
    kaggle_dir = tmp_path / ".kaggle"
    kaggle_dir.mkdir()
    (kaggle_dir / "kaggle.json").write_text(
        json.dumps({"username": "alice", "key": "dummy"}),
        encoding="utf-8",
    )
    script = tmp_path / "job.py"
    script.write_text("print('ok')\n", encoding="utf-8")
    job_dir = tmp_path / "job_meta"

    monkeypatch.setattr(run_on_kaggle, "find_kaggle_command", lambda: ["kaggle"])

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "status" in cmd:
            return subprocess.CompletedProcess(cmd, returncode=0, stdout="complete", stderr="")
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    res = run_on_kaggle.run_kaggle_job(
        script_path=script,
        gpu=True,
        title="cached-job",
        kaggle_dir=kaggle_dir,
        job_dir=job_dir,
        poll_interval=0,
        dataset_sources=("alice/crysta-critic-weights", "org/qwen-cache"),
    )
    assert res.returncode == 0
    meta = json.loads((job_dir / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert meta["dataset_sources"] == ["alice/crysta-critic-weights", "org/qwen-cache"]
    assert meta["enable_gpu"] == "true"

    with pytest.raises(ValueError, match="user/slug"):
        run_on_kaggle.run_kaggle_job(
            script_path=script,
            kaggle_dir=kaggle_dir,
            job_dir=job_dir,
            dataset_sources=("invalid-no-slash",),
        )

    parsed = run_on_kaggle.build_parser().parse_args(
        ["job.py", "--dataset", "alice/crysta-critic-weights", "--dataset", "bob/models"]
    )
    assert parsed.datasets == ["alice/crysta-critic-weights", "bob/models"]


def test_critic_gpu_ensemble_runs_concurrently_and_deduplicates_findings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--gpu-ensemble runs OpenRouter + Kaggle GPU concurrently, merges & deduplicates, while default stays fast."""
    target = tmp_path / "solver.py"
    target.write_text("def step(x: float) -> float:\n    return x\n", encoding="utf-8")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-dummy-key")

    def fake_or_cascade(*args: Any, **kwargs: Any) -> tuple[str, str]:
        return (
            "openrouter/free",
            "1. Missing finite check: reject NaN/Inf at solver entry.\n"
            "2. Unanchored PE baseline: anchor potential energy to lowest polygon vertex.",
        )

    gpu_calls: list[dict[str, Any]] = []

    def fake_kaggle_gpu(*args: Any, **kwargs: Any) -> run_on_kaggle.KaggleJobResult:
        gpu_calls.append(kwargs)
        return run_on_kaggle.KaggleJobResult(
            returncode=0,
            status="complete",
            kernel_id="alice/titan-gpu",
            output_dir=tmp_path,
            log_text=(
                "=== KAGGLE CRITIC REPORT (qwen2.5-coder:32b) ===\n"
                "1. Missing finite check: reject NaN/Inf at solver entry!\n"
                "2. Zeno livelock: bound collision events per step with PGS remainder."
            ),
        )

    monkeypatch.setattr(kaggle_critic, "run_openrouter_cascade", fake_or_cascade)
    monkeypatch.setattr(kaggle_critic, "run_kaggle_job", fake_kaggle_gpu)

    # Default mode (@titan-max) must stay OpenRouter-only and never invoke Kaggle GPU.
    fast_res = kaggle_critic.run_critic([target])
    assert fast_res.backend == "openrouter"
    assert gpu_calls == []

    # Ensemble mode (@titan-gpu) runs both concurrently and deduplicates overlapping finding #1.
    ens_res = kaggle_critic.run_critic(
        [target],
        gpu_ensemble=True,
        dataset_sources=("alice/crysta-critic-weights",),
    )
    assert "ensemble" in ens_res.backend
    assert len(gpu_calls) == 1
    assert gpu_calls[0]["gpu"] is True
    assert gpu_calls[0]["dataset_sources"] == ("alice/crysta-critic-weights",)
    assert ens_res.report.count("Missing finite check") == 1
    assert "Unanchored PE baseline" in ens_res.report
    assert "Zeno livelock" in ens_res.report
    assert "OpenRouter + Kaggle-GPU" in ens_res.report

    parsed = kaggle_critic.build_parser().parse_args(
        ["--gpu-ensemble", "--dataset", "alice/crysta-critic-weights", str(target)]
    )
    assert parsed.gpu_ensemble is True
    assert parsed.datasets == ["alice/crysta-critic-weights"]


def test_run_on_kaggle_async_push_skips_polling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--async-push pushes the kernel and exits immediately without polling kernels status."""
    kaggle_dir = tmp_path / ".kaggle"
    kaggle_dir.mkdir()
    (kaggle_dir / "kaggle.json").write_text(
        json.dumps({"username": "alice", "key": "dummy"}),
        encoding="utf-8",
    )
    script = tmp_path / "train.py"
    script.write_text("print('async')\n", encoding="utf-8")
    job_dir = tmp_path / "async_job"

    monkeypatch.setattr(run_on_kaggle, "find_kaggle_command", lambda: ["kaggle"])
    cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="pushed", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    res = run_on_kaggle.run_kaggle_job(
        script_path=script,
        gpu=True,
        title="async-train",
        kaggle_dir=kaggle_dir,
        job_dir=job_dir,
        async_push=True,
    )
    assert res.returncode == 0
    assert res.status == "pushed_async"
    assert len(cmds) == 1
    assert "push" in cmds[0]
    assert all("status" not in c for c in cmds)

    parsed = run_on_kaggle.build_parser().parse_args(["train.py", "--async-push", "--gpu"])
    assert parsed.async_push is True
    assert parsed.gpu is True


def test_critic_gpu_ensemble_falls_back_to_7b_cpu_on_queue_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When T4 GPUs queue >120s in ensemble mode, Kaggle leg falls back to 7B CPU and merges findings."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("KAGGLE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)

    titan_dir = tmp_path / ".titan-verify"
    titan_dir.mkdir()
    (titan_dir / "corpus_state.json").write_text(
        json.dumps({"published_dataset_id": "alice/crysta-critic-weights"}),
        encoding="utf-8",
    )

    target = tmp_path / "solver.py"
    target.write_text("def step(x: float) -> float:\n    return x\n", encoding="utf-8")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-dummy-key")

    def fake_or_cascade(*args: Any, **kwargs: Any) -> tuple[str, str]:
        return ("openrouter/free", "1. Missing NaN guard: reject non-finite inputs.")

    calls: list[tuple[bool, int, Any]] = []

    def fake_kaggle(
        *args: Any,
        gpu: bool = False,
        gpu_queue_timeout: int = 120,
        dataset_sources: Any = None,
        **kwargs: Any,
    ) -> run_on_kaggle.KaggleJobResult:
        calls.append((gpu, gpu_queue_timeout, dataset_sources))
        if gpu:
            return run_on_kaggle.KaggleJobResult(
                returncode=2,
                status="gpu_queue_timeout",
                kernel_id="alice/titan-gpu",
                output_dir=tmp_path,
                log_text="",
            )
        return run_on_kaggle.KaggleJobResult(
            returncode=0,
            status="complete",
            kernel_id="alice/titan-cpu",
            output_dir=tmp_path,
            log_text="=== KAGGLE CRITIC REPORT (qwen2.5-coder:7b) ===\n1. Missing NaN guard: reject non-finite inputs!\n2. Off-by-one loop bound: verify <= vs <.",
        )

    monkeypatch.setattr(kaggle_critic, "run_openrouter_cascade", fake_or_cascade)
    monkeypatch.setattr(kaggle_critic, "run_kaggle_job", fake_kaggle)

    ens_res = kaggle_critic.run_critic([target], gpu_ensemble=True)
    assert calls == [
        (True, 360, ("alice/crysta-critic-weights",)),
        (False, 360, ("alice/crysta-critic-weights",)),
    ]
    assert "ensemble" in ens_res.backend
    assert ens_res.report.count("Missing NaN guard") == 1
    assert "Off-by-one loop bound" in ens_res.report


def test_boundary_slug_bundle_limits_and_critic_prompt_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify exact boundary invariants for slug length, bundle limits, CLI lookup, stdin spec, and prompt budgets."""
    from types import SimpleNamespace

    assert len(run_on_kaggle.sanitize_slug("a" * 60)) == 50

    import importlib.util as imp_util
    import os as std_os

    with monkeypatch.context() as mp:
        mp.setattr(shutil, "which", lambda cmd: None)
        mp.setattr(imp_util, "find_spec", lambda name: None)
        mp.setattr("titan_verify.run_on_kaggle.os", SimpleNamespace(name="nt", environ=std_os.environ))
        mp.setattr(Path, "home", classmethod(lambda cls: tmp_path))
        fake_bin = tmp_path / ".local" / "bin"
        fake_bin.mkdir(parents=True)
        (fake_bin / "kaggle.exe").write_text("", encoding="utf-8")
        assert run_on_kaggle.find_kaggle_command() == [str(fake_bin / "kaggle.exe")]

    bundle_dir = tmp_path / "b_limits"
    bundle_dir.mkdir()
    (bundle_dir / "a.txt").write_text("a" * 512, encoding="utf-8")
    (bundle_dir / "b.txt").write_text("b" * 512, encoding="utf-8")
    exact_res = run_on_kaggle.build_tar_gz_bundle(bundle_dir, max_bytes=256, max_files=2)
    assert exact_res.raw_bytes == 1024
    assert len(exact_res.files) == 2
    with pytest.raises(ValueError, match="Uncompressed bundle"):
        run_on_kaggle.build_tar_gz_bundle(bundle_dir, max_bytes=255, max_files=2)
    (bundle_dir / "c.txt").write_text("1", encoding="utf-8")
    with pytest.raises(ValueError, match="file count"):
        run_on_kaggle.build_tar_gz_bundle(bundle_dir, max_bytes=1024, max_files=2)

    assert bool(kaggle_critic.DEFAULT_OPENROUTER_MODEL)
    monkeypatch.setattr(sys, "stdin", io.StringIO("Stdin Spec Invariant"))
    assert kaggle_critic._resolve_spec_text("-", None) == "Stdin Spec Invariant"

    # Exact prompt budget boundary: total_chars == file_budget with asymmetric files avoids truncation.
    spec_text = "S" * 100
    spec_section_len = len(f"=== SPECIFICATION ===\n{spec_text}\n\n")
    file_budget = 2500 - spec_section_len
    f_exact_big = tmp_path / "exact_big.py"
    f_exact_tiny = tmp_path / "exact_tiny.py"
    f_exact_big.write_text("X" * (file_budget - 10), encoding="utf-8")
    f_exact_tiny.write_text("T" * 10, encoding="utf-8")
    p_exact, _ = kaggle_critic.build_multi_file_prompt(
        [f_exact_big, f_exact_tiny], max_total_chars=2500, spec_text=spec_text
    )
    assert "TRUNCATED BY CRITIC BUDGET" not in p_exact

    # Over file_budget by 10 chars must truncate even though total_chars < max_total_chars + len(spec_section).
    f_over = tmp_path / "over.py"
    f_over.write_text("Q" * (file_budget + 10), encoding="utf-8")
    p_over, _ = kaggle_critic.build_multi_file_prompt([f_over], max_total_chars=2500, spec_text=spec_text)
    assert "TRUNCATED BY CRITIC BUDGET" in p_over

    f_small = tmp_path / "small.py"
    f_large = tmp_path / "large.py"
    f_small.write_text("Y" * (file_budget // 2), encoding="utf-8")
    f_large.write_text("Z" * (file_budget + 200), encoding="utf-8")
    p_split, _ = kaggle_critic.build_multi_file_prompt([f_small, f_large], max_total_chars=2500, spec_text=spec_text)
    assert f"=== FILE: {f_small.name} ===\n{'Y' * (file_budget // 2)}" in p_split
    assert "TRUNCATED BY CRITIC BUDGET" in p_split


def test_critic_directory_expansion_empty_payload_guard_and_key_sanitization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expands mixed language dirs, fails closed on empty payloads, and falls back from corrupt env keys."""
    proj = tmp_path / "go_repo"
    (proj / "internal").mkdir(parents=True)
    (proj / "vendor").mkdir()
    (proj / ".git").mkdir()
    (proj / "internal" / "core.go").write_text("package core\nfunc F() int { return 1 }\n", encoding="utf-8")
    (proj / "vendor" / "dep.go").write_text("package dep\n", encoding="utf-8")
    (proj / ".git" / "hooks.sh").write_text("echo skip\n", encoding="utf-8")

    prompt, resolved = kaggle_critic.build_multi_file_prompt([proj])
    assert resolved == ((proj / "internal" / "core.go").resolve(),)
    assert "func F() int" in prompt

    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    (empty_dir / "README.txt").write_text("docs only\n", encoding="utf-8")
    with pytest.raises(ValueError, match="At least one"):
        kaggle_critic.build_multi_file_prompt([empty_dir])

    zero_file = tmp_path / "blank.go"
    zero_file.write_text("   \n", encoding="utf-8")
    with pytest.raises(ValueError, match="Empty code payload"):
        kaggle_critic.build_multi_file_prompt([zero_file])

    # Corrupt env key with terminal escape chars must fall back to clean keys.env entry.
    fake_home = tmp_path / "home_key"
    (fake_home / ".titan-verify").mkdir(parents=True)
    (fake_home / ".titan-verify" / "keys.env").write_text("OPENROUTER_API_KEY=sk-or-clean-key\n", encoding="utf-8")
    monkeypatch.setenv("OPENROUTER_API_KEY", "\x1bw\x1bwsk-or-clean-key")
    assert kaggle_critic.resolve_openrouter_key(home=fake_home) == "sk-or-clean-key"


def test_openrouter_400_logs_body_and_retries_without_reasoning_and_no_retired_lightning(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """HTTP 400 logs server response body and retries once without reasoning field."""
    from urllib.error import HTTPError

    assert "nvidia/nemotron-3.5-lightning:free" not in kaggle_critic.DEFAULT_OPENROUTER_MODELS
    payloads: list[dict[str, Any]] = []

    class _FakeResp:
        def __init__(self, body: dict[str, Any]) -> None:
            self._body = json.dumps(body).encode("utf-8")

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

    def fake_urlopen(req: urllib.request.Request, timeout: int | None = None) -> _FakeResp:
        assert isinstance(req.data, bytes)
        data = json.loads(req.data.decode("utf-8"))
        payloads.append(data)
        if "reasoning" in data:
            raise HTTPError(
                req.full_url,
                400,
                "Bad Request",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(b'{"error":{"message":"Unsupported parameter: reasoning"}}'),
            )
        return _FakeResp({"choices": [{"message": {"content": "APPROVED: ZERO FLAWS"}}]})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    report = kaggle_critic.run_openrouter_instant("audit", api_key="sk-or-test", model="openrouter/free")
    assert report == "APPROVED: ZERO FLAWS"
    assert len(payloads) == 2
    assert "reasoning" in payloads[0]
    assert "reasoning" not in payloads[1]
    assert "Unsupported parameter: reasoning" in capsys.readouterr().err


def test_critic_gpu_tier_falls_back_to_7b_cpu_on_quota_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When Dual-T4 GPU push raises CalledProcessError (e.g. quota), critic falls back to 7B CPU."""
    target = tmp_path / "solver.py"
    target.write_text("def step(x: float) -> float:\n    return x\n", encoding="utf-8")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-dummy-key")
    monkeypatch.setattr(kaggle_critic, "run_openrouter_cascade", lambda *a, **k: ("openrouter/free", "APPROVED: ZERO FLAWS"))

    calls: list[bool] = []

    def fake_kaggle(*_a: Any, gpu: bool = False, **_k: Any) -> run_on_kaggle.KaggleJobResult:
        calls.append(gpu)
        if gpu:
            raise subprocess.CalledProcessError(1, ["kaggle", "kernels", "push"], stderr="GPU quota exceeded")
        return run_on_kaggle.KaggleJobResult(
            returncode=0,
            status="complete",
            kernel_id="alice/titan-cpu",
            output_dir=tmp_path,
            log_text="=== KAGGLE CRITIC REPORT (qwen2.5-coder:7b) ===\nAPPROVED: ZERO FLAWS",
        )

    monkeypatch.setattr(kaggle_critic, "run_kaggle_job", fake_kaggle)
    ens_res = kaggle_critic.run_critic([target], gpu_ensemble=True)
    assert calls == [True, False]
    assert "Kaggle-CPU" in ens_res.backend
    assert "APPROVED: ZERO FLAWS" in ens_res.report
