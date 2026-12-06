"""Tests for Kaggle tar.gz bundling, credentials, standalone execution, and critic fallback."""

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
    # Secret & junk files that must NEVER enter the tar.gz bundle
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


def test_multi_file_critic_prompt_budget_and_zstd_ollama(tmp_path: Path) -> None:
    """Critic accepts nargs='+' files, allocates budget to all files, and pre-installs zstd."""
    f1 = tmp_path / "alpha.py"
    f2 = tmp_path / "beta.py"
    f3 = tmp_path / "gamma.py"
    f1.write_text("A" * 5000, encoding="utf-8")
    f2.write_text("B" * 200, encoding="utf-8")
    f3.write_text("C" * 5000, encoding="utf-8")

    prompt, resolved = kaggle_critic.build_multi_file_prompt([f1, f2, f3], max_total_chars=3000)
    assert len(resolved) == 3
    assert "=== FILE: alpha.py ===" in prompt
    assert "=== FILE: beta.py ===" in prompt
    assert "=== FILE: gamma.py ===" in prompt
    assert "B" * 200 in prompt

    ollama_script = kaggle_critic.build_ollama_runner_script("qwen2.5-coder:32b", prompt)
    assert '"zstd"' in ollama_script
    assert "shell=True" not in ollama_script
    assert ollama_script.index('"zstd"') < ollama_script.index('["sh", str(INSTALL_SCRIPT)]')

    parsed = kaggle_critic.build_parser().parse_args([str(f1), str(f2), str(f3)])
    assert len(parsed.target_files) == 3


def test_critic_cascade_openrouter_to_32b_gpu_to_7b_cpu(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cascade tries OpenRouter -> Kaggle 32B GPU -> Kaggle 7B CPU automatically."""
    target = tmp_path / "core.py"
    target.write_text("def f(x: int) -> int:\n    return x + 1\n", encoding="utf-8")

    # 1) OpenRouter succeeds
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

    # 2) OpenRouter fails -> 32B GPU succeeds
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

    # 3) OpenRouter fails AND 32B GPU queue times out (rc=2) -> 7B CPU succeeds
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
