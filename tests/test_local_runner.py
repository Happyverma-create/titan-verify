"""TDD tests for lag-free local-first polyglot runner (titan-check)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from titan_verify import local_runner, run_on_kaggle


def test_compute_half_cores_and_low_priority_kwargs() -> None:
    """Caps CPU affinity to max(1, cpu_count // 2) and applies nice(19) safely across OSes."""
    assert local_runner.compute_half_cores(cpu_count=1) == (0,)
    assert local_runner.compute_half_cores(cpu_count=2) == (0,)
    assert local_runner.compute_half_cores(cpu_count=8) == (0, 1, 2, 3)
    assert local_runner.compute_half_cores(available_cores=[2, 4, 6, 8]) == (2, 4)

    posix_kwargs = local_runner.build_low_priority_kwargs(os_name="posix", cpu_count=8)
    assert callable(posix_kwargs.get("preexec_fn"))

    nt_kwargs = local_runner.build_low_priority_kwargs(os_name="nt", cpu_count=8)
    assert "preexec_fn" not in nt_kwargs


def test_sql_sqlite3_detects_duplicate_join_fanout_and_null_grain(tmp_path: Path) -> None:
    """In-memory sqlite3 check catches duplicate-join fan-out and NULL grain while passing clean SQL."""
    fanout_sql = tmp_path / "fanout.sql"
    fanout_sql.write_text(
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL);\n"
        "CREATE TABLE tags (user_id INTEGER, tag TEXT);\n"
        "INSERT INTO orders VALUES (1, 10), (2, 20);\n"
        "INSERT INTO tags VALUES (10, 'a'), (10, 'b'), (20, 'c');\n"
        "SELECT o.id, t.tag FROM orders o JOIN tags t ON o.user_id = t.user_id;\n",
        encoding="utf-8",
    )
    ok_fanout, msg_fanout = local_runner.check_sql_file(fanout_sql)
    assert not ok_fanout
    assert "fan-out" in msg_fanout.lower()

    null_grain_sql = tmp_path / "null_grain.sql"
    null_grain_sql.write_text(
        "CREATE TABLE events (account_id INTEGER, amount REAL);\n"
        "INSERT INTO events VALUES (1, 10.0), (NULL, 5.0);\n"
        "SELECT account_id, SUM(amount) AS total FROM events GROUP BY account_id;\n",
        encoding="utf-8",
    )
    ok_null, msg_null = local_runner.check_sql_file(null_grain_sql)
    assert not ok_null
    assert "null" in msg_null.lower()

    clean_sql = tmp_path / "clean.sql"
    clean_sql.write_text(
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL);\n"
        "CREATE TABLE tags (user_id INTEGER, tag TEXT);\n"
        "INSERT INTO orders VALUES (1, 10), (2, 20);\n"
        "INSERT INTO tags VALUES (10, 'a'), (10, 'b'), (20, 'c');\n"
        "SELECT o.id, COUNT(t.tag) AS tag_count\n"
        "FROM orders o\n"
        "JOIN tags t ON o.user_id = t.user_id\n"
        "WHERE o.id IS NOT NULL\n"
        "GROUP BY o.id;\n",
        encoding="utf-8",
    )
    ok_clean, msg_clean = local_runner.check_sql_file(clean_sql)
    assert ok_clean, msg_clean


def test_local_runner_skips_cloud_when_local_passes_and_bursts_only_on_triggers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Runs locally first; bursts to Kaggle ONLY for --cloud, missing tools, or >25s timeout."""
    (tmp_path / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    (tmp_path / "test_app.py").write_text("from app import add\n\ndef test_add() -> None:\n    assert add(1, 2) == 3\n", encoding="utf-8")

    cloud_calls: list[dict[str, Any]] = []

    def fake_kaggle(**kwargs: Any) -> run_on_kaggle.KaggleJobResult:
        cloud_calls.append(kwargs)
        return run_on_kaggle.KaggleJobResult(
            returncode=0,
            status="complete",
            kernel_id="u/check",
            output_dir=tmp_path,
            log_text="cloud ok",
        )

    monkeypatch.setattr(local_runner, "run_kaggle_job", fake_kaggle)
    monkeypatch.setattr(local_runner, "_resolve_tool", lambda root, tool: [tool])

    # 1) All local checks pass quickly -> NO cloud burst
    def fake_run_ok(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=args[0], returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run_ok)
    rep_local = local_runner.run_local_checks(tmp_path)
    assert rep_local.ok
    assert not rep_local.bursted_to_cloud
    assert cloud_calls == []

    # 2) --cloud forces cloud burst
    rep_cloud = local_runner.run_local_checks(tmp_path, cloud=True)
    assert rep_cloud.ok
    assert rep_cloud.bursted_to_cloud
    assert rep_cloud.burst_reason == "explicit_cloud_flag"
    assert len(cloud_calls) == 1

    # 3) Missing tool triggers cloud burst
    cloud_calls.clear()
    monkeypatch.setattr(local_runner, "_resolve_tool", lambda root, tool: None if tool == "mypy" else [tool])
    rep_missing = local_runner.run_local_checks(tmp_path)
    assert rep_missing.ok
    assert rep_missing.bursted_to_cloud
    assert rep_missing.burst_reason is not None and "missing_tool" in rep_missing.burst_reason

    # 4) Execution exceeding 25s triggers cloud burst
    cloud_calls.clear()
    monkeypatch.setattr(local_runner, "_resolve_tool", lambda root, tool: [tool])

    def fake_run_timeout(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=25.0)

    monkeypatch.setattr(subprocess, "run", fake_run_timeout)
    rep_timeout = local_runner.run_local_checks(tmp_path, timeout_secs=25.0)
    assert rep_timeout.ok
    assert rep_timeout.bursted_to_cloud
    assert rep_timeout.burst_reason == "local_timeout_exceeded"


def test_detect_stacks_identifies_polyglot_repo(tmp_path: Path) -> None:
    """Detects Python, TS/JS, C/C++, Rust, and SQL files while pruning caches."""
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "b.ts").write_text("export const x = 1;\n", encoding="utf-8")
    (tmp_path / "c.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")
    (tmp_path / "d.rs").write_text("fn main() {}\n", encoding="utf-8")
    (tmp_path / "e.sql").write_text("SELECT 1;\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "skip.js").write_text("var x = 1;\n", encoding="utf-8")

    detected = local_runner.detect_stacks(tmp_path)
    assert set(detected.stacks) == {"python", "ts_js", "c_cpp", "rust", "sql"}
    assert all("node_modules" not in str(p) for p in detected.ts_js_files)
    assert os.name in {"posix", "nt"}


def test_cpp_asan_ubsan_runs_and_catches_oob(tmp_path: Path) -> None:
    """Compiles C++ with ASan+UBSan, passing valid code and catching stack out-of-bounds."""
    import shutil

    if shutil.which("g++") is None:
        pytest.skip("g++ not available")

    clean_dir = tmp_path / "cpp_ok"
    clean_dir.mkdir()
    (clean_dir / "ok.cpp").write_text(
        "int main() { int arr[3] = {1, 2, 3}; return arr[2] == 3 ? 0 : 1; }\n",
        encoding="utf-8",
    )
    rep_ok = local_runner.run_local_checks(clean_dir, allow_cloud_burst=False)
    assert rep_ok.ok

    bad_dir = tmp_path / "cpp_oob"
    bad_dir.mkdir()
    (bad_dir / "oob.cpp").write_text(
        "int main() { volatile int idx = 5; int arr[3] = {1, 2, 3}; return arr[idx]; }\n",
        encoding="utf-8",
    )
    rep_bad = local_runner.run_local_checks(bad_dir, allow_cloud_burst=False)
    assert not rep_bad.ok
    assert any(s.status == "failed" and s.stack == "c_cpp" for s in rep_bad.steps)


def test_detect_stacks_and_plan_go_workspace_with_120s_per_step_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auto-detects go.mod workspaces, plans go vet/test, defaults timeout to 120s per step."""
    assert local_runner.build_parser().parse_args([]).timeout == 120.0

    go_ws = tmp_path / "goproj"
    (go_ws / "vendor").mkdir(parents=True)
    (go_ws / "vendor" / "ignored.go").write_text("package vendor\n", encoding="utf-8")
    (go_ws / "go.mod").write_text("module example.com/goproj\n\ngo 1.22\n", encoding="utf-8")
    (go_ws / "lib.go").write_text("package goproj\n\nfunc Add(a, b int) int { return a + b }\n", encoding="utf-8")

    detected = local_runner.detect_stacks(go_ws)
    assert "go" in detected.stacks
    assert len(detected.go_files) == 1
    assert all("vendor" not in str(p) for p in detected.go_files)

    seen_cmds: list[list[str]] = []
    seen_timeouts: list[float | None] = []
    monkeypatch.setattr(local_runner, "_resolve_tool", lambda root, tool: [tool])

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(cmd)
        seen_timeouts.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    report = local_runner.run_local_checks(go_ws, allow_cloud_burst=False, timeout_secs=120.0)
    assert report.ok
    assert seen_cmds == [["go", "vet", "./..."], ["go", "test", "./..."]]
    assert seen_timeouts == [120.0, 120.0]


def test_custom_cmd_extracts_leading_env_assignments(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leading KEY=VALUE tokens in --cmd populate child env while tool lookup uses executable."""
    resolved_tools: list[str] = []
    captured: list[tuple[list[str], dict[str, str]]] = []

    def fake_resolve(root: Path, tool: str) -> list[str] | None:
        resolved_tools.append(tool)
        return ["/usr/local/go/bin/go"] if tool == "go" else None

    def fake_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        captured.append((cmd, dict(kwargs.get("env") or {})))
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(local_runner, "_resolve_tool", fake_resolve)
    monkeypatch.setattr(subprocess, "run", fake_run)

    rc = local_runner.main(
        [
            "--cmd",
            "CMARK_REF_BIN=/tmp/cmark-ref-docker CGO_ENABLED=0 go test ./... -run=KEY=KEEP",
            "--no-cloud",
            str(tmp_path),
        ]
    )
    assert rc == 0
    assert resolved_tools == ["go"]
    assert captured[0][0] == ["/usr/local/go/bin/go", "test", "./...", "-run=KEY=KEEP"]
    assert captured[0][1]["CMARK_REF_BIN"] == "/tmp/cmark-ref-docker"
    assert captured[0][1]["CGO_ENABLED"] == "0"

