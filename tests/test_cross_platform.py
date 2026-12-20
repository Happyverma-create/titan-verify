"""Cross-platform installer tests mocking Windows, macOS, and Linux paths."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from titan_verify import installer
from titan_verify.rules import RULES_VERSION, TITAN_END_MARKER, TITAN_START_MARKER, VINCE_V8_RULES, VINCE_V8_SKILLS


def test_windows_nt_detection_and_npx_cmd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mock Windows (nt): uses Path.home(), shutil.which('npx.cmd'), and writes all targets."""
    fake_home = tmp_path / "Users" / "dev_user"
    fake_home.mkdir(parents=True)
    win_npx = r"C:\Program Files\nodejs\npx.cmd"

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(
        shutil,
        "which",
        lambda cmd: win_npx if cmd == "npx.cmd" else None,
    )

    info = installer.detect_platform(os_name="nt", system="Windows")
    assert info.os_name == "nt"
    assert info.platform_label == "windows"
    assert info.home == fake_home
    assert info.npx_command == win_npx

    # Verify implicit os.name == "nt" branch without breaking pathlib.Path.
    monkeypatch.setattr(installer, "os", SimpleNamespace(name="nt", environ=os.environ))
    implicit_info = installer.detect_platform(system="Windows")
    assert implicit_info.os_name == "nt"
    assert implicit_info.npx_command == win_npx
    monkeypatch.setattr(installer, "os", os)

    report = installer.install_all(targets="all", os_name="nt", system="Windows")
    assert report.targets == ("claude", "antigravity", "codex", "cursor")

    claude_md = fake_home / ".claude" / "CLAUDE.md"
    claude_json = fake_home / ".claude.json"
    claude_settings = fake_home / ".claude" / "settings.json"
    claude_hook = fake_home / ".claude" / "hooks" / "titan_stop_hook.py"
    gemini_root = fake_home / ".gemini" / "GEMINI.md"
    gemini_cfg = fake_home / ".gemini" / "config" / "GEMINI.md"
    gemini_mcp = fake_home / ".gemini" / "config" / "mcp_config.json"
    gemini_hooks = fake_home / ".gemini" / "config" / "hooks.json"
    codex_md = fake_home / ".codex" / "AGENTS.md"
    codex_hooks = fake_home / ".codex" / "hooks.json"
    codex_hook = fake_home / ".codex" / "hooks" / "titan_stop_hook.py"
    cursor_mdc = fake_home / ".cursor" / "rules" / "titan-verify.mdc"
    cursor_mcp = fake_home / ".cursor" / "mcp.json"

    for expected_file in (
        claude_md,
        claude_json,
        claude_settings,
        claude_hook,
        gemini_root,
        gemini_cfg,
        gemini_mcp,
        gemini_hooks,
        codex_md,
        codex_hooks,
        codex_hook,
        cursor_mdc,
        cursor_mcp,
        fake_home / "kaggle_bridge" / "run_on_kaggle.py",
        fake_home / "kaggle_bridge" / "kaggle_critic.py",
        fake_home / "kaggle_bridge" / "dom_probe.js",
    ):
        assert expected_file.is_file(), f"Missing installed file: {expected_file}"

    assert "alwaysApply: true" in cursor_mdc.read_text(encoding="utf-8")
    claude_text = claude_md.read_text(encoding="utf-8")
    assert RULES_VERSION == "vince-v8"
    assert TITAN_START_MARKER in claude_text
    assert TITAN_END_MARKER in claude_text
    assert "@titan-max" in claude_text
    assert "@titan-gpu" in claude_text
    assert "<crysta_spec>" in claude_text
    assert "titan-map" in claude_text
    assert "titan-check" in claude_text
    assert "titan-mutate" in claude_text
    assert "titan-critic --gpu-ensemble" in claude_text
    assert "titan-corpus record" in claude_text
    assert "titan-train --auto" in claude_text
    assert "dom_probe.js" in claude_text
    assert "titan-receipts --workspace . arm" in claude_text
    assert "nvidia/nemotron-3.5-lightning:free" not in claude_text
    assert "Auto-decide environment setup" in claude_text
    assert VINCE_V8_RULES.strip() in gemini_root.read_text(encoding="utf-8")
    assert VINCE_V8_RULES.strip() in gemini_cfg.read_text(encoding="utf-8")
    assert VINCE_V8_RULES.strip() in codex_md.read_text(encoding="utf-8")
    assert len(VINCE_V8_SKILLS) == 9
    assert 'python "' in json.loads(codex_hooks.read_text(encoding="utf-8"))["hooks"]["Stop"][0]["hooks"][0]["command"]

    for mcp_file in (claude_json, gemini_mcp, cursor_mcp):
        parsed = json.loads(mcp_file.read_text(encoding="utf-8"))
        assert parsed["mcpServers"]["playwright"]["command"] == win_npx
        assert parsed["mcpServers"]["context7"]["command"] == win_npx
        assert parsed["mcpServers"]["memory"]["command"] == win_npx
        assert parsed["mcpServers"]["fetch"]["command"] == win_npx


@pytest.mark.parametrize(
    ("system_name", "expected_label", "npx_path"),
    [
        ("Darwin", "macos", "/opt/homebrew/bin/npx"),
        ("Linux", "linux", "/usr/bin/npx"),
    ],
)
def test_macos_and_linux_detection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    system_name: str,
    expected_label: str,
    npx_path: str,
) -> None:
    """Mock macOS (Darwin) and Linux paths via Path.home() and shutil.which('npx')."""
    fake_home = tmp_path / "home" / "dev_user"
    fake_home.mkdir(parents=True)

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    # Keep pathlib on the host OS while simulating the target platform.
    monkeypatch.setattr(platform, "system", lambda: system_name)
    monkeypatch.setattr(
        shutil,
        "which",
        lambda cmd: npx_path if cmd == "npx" else None,
    )

    info = installer.detect_platform(os_name="posix")
    assert info.os_name == "posix"
    assert info.system == system_name
    assert info.platform_label == expected_label
    assert info.npx_command == npx_path

    installer.install_all(targets="all", os_name="posix")
    parsed = json.loads((fake_home / ".gemini" / "config" / "mcp_config.json").read_text(encoding="utf-8"))
    assert parsed["mcpServers"]["playwright"]["command"] == npx_path


def test_bak_backups_preserve_previous_content_and_merge_safely(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Existing files get .bak backups before overwrite; JSON merges preserve user keys."""
    fake_home = tmp_path / "home"
    gemini_dir = fake_home / ".gemini" / "config"
    gemini_dir.mkdir(parents=True)
    claude_dir = fake_home / ".claude"
    claude_dir.mkdir(parents=True)

    old_rules = "# old v5 rules\n"
    (fake_home / ".gemini" / "GEMINI.md").write_text(old_rules, encoding="utf-8")
    (gemini_dir / "GEMINI.md").write_text(old_rules, encoding="utf-8")

    old_claude_json = {
        "userPreference": "keep-me",
        "mcpServers": {
            "custom-db": {"command": "db-mcp", "args": []},
            "fetch": {"command": "/custom/npx", "args": ["-y", "custom-fetch"]},
        },
    }
    (fake_home / ".claude.json").write_text(json.dumps(old_claude_json), encoding="utf-8")

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    monkeypatch.setattr(shutil, "which", lambda cmd: "/usr/bin/npx")

    report = installer.install_all(targets=("antigravity", "claude"))
    assert any(c.status == "updated" for c in report.changes)

    bak_root = fake_home / ".gemini" / "GEMINI.md.bak"
    bak_cfg = gemini_dir / "GEMINI.md.bak"
    bak_claude_json = fake_home / ".claude.json.bak"
    assert bak_root.read_text(encoding="utf-8") == old_rules
    assert bak_cfg.read_text(encoding="utf-8") == old_rules
    assert (fake_home / ".gemini" / "GEMINI.md").read_text(encoding="utf-8").startswith(old_rules)
    assert (gemini_dir / "GEMINI.md").read_text(encoding="utf-8").startswith(old_rules)
    assert json.loads(bak_claude_json.read_text(encoding="utf-8")) == old_claude_json

    merged_claude = json.loads((fake_home / ".claude.json").read_text(encoding="utf-8"))
    assert merged_claude["userPreference"] == "keep-me"
    assert merged_claude["mcpServers"]["custom-db"] == {"command": "db-mcp", "args": []}
    assert merged_claude["mcpServers"]["fetch"]["command"] == "/custom/npx"
    assert "playwright" in merged_claude["mcpServers"]

    # Second run is idempotent and does not overwrite existing .bak files.
    (fake_home / ".gemini" / "GEMINI.md.bak").write_text("sentinel-bak", encoding="utf-8")
    second_report = installer.install_all(targets=("antigravity", "claude"))
    assert all(c.status == "unchanged" for c in second_report.changes)
    assert (fake_home / ".gemini" / "GEMINI.md.bak").read_text(encoding="utf-8") == "sentinel-bak"


def test_auto_target_detection_and_atomic_prevalidation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auto mode updates only detected tools and validates JSON before writing any files."""
    fake_home = tmp_path / "home"
    (fake_home / ".gemini").mkdir(parents=True)
    (fake_home / ".gemini" / "GEMINI.md").write_text("before", encoding="utf-8")
    (fake_home / ".cursor").mkdir(parents=True)
    (fake_home / ".cursor" / "mcp.json").write_text("{broken-json", encoding="utf-8")

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    assert installer.resolve_targets("auto", fake_home) == ("antigravity", "cursor")

    with pytest.raises(json.JSONDecodeError):
        installer.install_all(targets="auto")

    assert (fake_home / ".gemini" / "GEMINI.md").read_text(encoding="utf-8") == "before"
    assert not (fake_home / ".gemini" / "GEMINI.md.bak").exists()
    assert not (fake_home / ".claude").exists()


def test_dry_run_and_root_install_py_cli(tmp_path: Path) -> None:
    """install.py runs cleanly in dry-run mode without touching target directory."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    repo_root = Path(__file__).resolve().parent.parent
    install_script = repo_root / "install.py"

    proc = subprocess.run(
        [
            sys.executable,
            str(install_script),
            "--home",
            str(fake_home),
            "--targets",
            "antigravity",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "[DRY-RUN]" in proc.stdout
    assert not (fake_home / ".gemini").exists()
    assert not (fake_home / "kaggle_bridge").exists()
