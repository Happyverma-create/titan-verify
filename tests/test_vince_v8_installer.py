"""TDD tests for VINCE V8 (0.8.0) rules, 9 skills, multi-agent installer, and blocking Stop hooks."""

from __future__ import annotations

import json
import os
import py_compile
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import titan_verify
from titan_verify import installer, rules

EXPECTED_SKILLS: tuple[str, ...] = (
    "intelligence",
    "titan",
    "titan-max",
    "titan-gpu",
    "redteam",
    "mutate",
    "diff-audit",
    "heal",
    "ship",
)


def test_rules_vince_v8_9_skills_contract() -> None:
    """Single source of truth defines VINCE V8 rules and all 9 bounded SKILL.md specs."""
    assert rules.RULES_VERSION == "vince-v8"
    assert len(rules.VINCE_V8_SKILLS) == 9
    assert tuple(skill.name for skill in rules.VINCE_V8_SKILLS) == EXPECTED_SKILLS

    for skill in rules.VINCE_V8_SKILLS:
        rendered = rules.render_skill_md(skill)
        assert rendered.startswith("---\n")
        assert f"name: {skill.name}\n" in rendered
        assert f"description: {skill.description}\n" in rendered
        assert "1. " in rendered
        assert len(rendered.split()) < 1500
        assert "shell=True" not in rendered


def test_merge_fenced_rules_preserves_user_content_and_rejects_malformed_markers() -> None:
    """Fenced rule merges preserve surrounding text and fail closed on malformed markers."""
    fresh = rules.merge_fenced_rules(None)
    assert fresh.startswith(rules.TITAN_START_MARKER)
    assert fresh.rstrip().endswith(rules.TITAN_END_MARKER)

    with_user = (
        "# User Header\nKeep me.\n\n"
        f"{rules.TITAN_START_MARKER}\nold rules\n{rules.TITAN_END_MARKER}\n\n"
        "# User Footer\nKeep me too.\n"
    )
    updated = rules.merge_fenced_rules(with_user)
    assert updated.startswith("# User Header\nKeep me.\n")
    assert "# User Footer\nKeep me too.\n" in updated
    assert "old rules" not in updated
    assert updated.count(rules.TITAN_START_MARKER) == 1
    assert updated.count(rules.TITAN_END_MARKER) == 1

    plain_user = "# My personal rules\nAlways keep tests green.\n"
    appended = rules.merge_fenced_rules(plain_user)
    assert appended.startswith("# My personal rules\nAlways keep tests green.\n")
    assert rules.TITAN_START_MARKER in appended
    assert rules.TITAN_END_MARKER in appended

    # Adjacent empty fenced block (end_idx == start_idx + len(START)) is valid.
    adjacent = rules.merge_fenced_rules(f"{rules.TITAN_START_MARKER}{rules.TITAN_END_MARKER}")
    assert "VINCE V8" in adjacent

    # Negative boundary checks: partial, inverted, or duplicate (count=2) markers must raise ValueError.
    with pytest.raises(ValueError):
        rules.merge_fenced_rules(f"{rules.TITAN_START_MARKER}\nunclosed")
    with pytest.raises(ValueError):
        rules.merge_fenced_rules(f"{rules.TITAN_END_MARKER}\n{rules.TITAN_START_MARKER}")
    with pytest.raises(ValueError):
        rules.merge_fenced_rules(
            f"{rules.TITAN_START_MARKER}\na\n{rules.TITAN_END_MARKER}\n"
            f"{rules.TITAN_START_MARKER}\nb\n{rules.TITAN_END_MARKER}\n"
        )


def test_cli_titan_install_all_creates_rules_27_skills_and_hooks(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """titan-install --targets all --skip-mcp installs rules, 27 skills, and hooks across agents."""
    fake_home = tmp_path / "User With Spaces"
    fake_home.mkdir()
    bridge_dir = tmp_path / "bridge"

    rc = installer.main(
        [
            "--targets",
            "all",
            "--skip-mcp",
            "--home",
            str(fake_home),
            "--bridge-dir",
            str(bridge_dir),
        ]
    )
    assert rc == 0
    stdout = capsys.readouterr().out
    assert "/reload-skills" in stdout
    assert "/hooks" in stdout
    assert "9" in stdout

    for rule_path in (
        fake_home / ".gemini" / "GEMINI.md",
        fake_home / ".gemini" / "config" / "GEMINI.md",
        fake_home / ".claude" / "CLAUDE.md",
        fake_home / ".codex" / "AGENTS.md",
    ):
        text = rule_path.read_text(encoding="utf-8")
        assert rules.TITAN_START_MARKER in text
        assert rules.TITAN_END_MARKER in text
        assert "VINCE V8" in text

    skill_roots = (
        fake_home / ".gemini" / "config" / "skills",
        fake_home / ".claude" / "skills",
        fake_home / ".codex" / "skills",
    )
    installed_skills = [
        root / name / "SKILL.md"
        for root in skill_roots
        for name in EXPECTED_SKILLS
    ]
    assert len(installed_skills) == 27
    for skill_file in installed_skills:
        assert skill_file.is_file(), f"Missing skill file: {skill_file}"

    for hook_path in (
        fake_home / ".claude" / "hooks" / "titan_stop_hook.py",
        fake_home / ".codex" / "hooks" / "titan_stop_hook.py",
    ):
        assert hook_path.is_file()
        assert hook_path.stat().st_mode & stat.S_IXUSR
        if os.name != "nt":
            assert stat.S_IMODE(hook_path.stat().st_mode) == 0o755
        py_compile.compile(str(hook_path), doraise=True)

    claude_settings_raw = (fake_home / ".claude" / "settings.json").read_text(encoding="utf-8")
    assert '\n  "hooks":' in claude_settings_raw
    claude_settings = json.loads(claude_settings_raw)
    assert "Stop" in claude_settings["hooks"]
    claude_stop = claude_settings["hooks"]["Stop"]
    assert isinstance(claude_stop, list) and len(claude_stop) == 1
    assert "matcher" not in claude_stop[0]
    assert claude_stop[0]["hooks"][0]["type"] == "command"
    assert "titan_stop_hook.py" in claude_stop[0]["hooks"][0]["command"]
    assert f'"{fake_home / ".claude" / "hooks" / "titan_stop_hook.py"}"' in claude_stop[0]["hooks"][0]["command"]

    codex_hooks_raw = (fake_home / ".codex" / "hooks.json").read_text(encoding="utf-8")
    assert '\n  "hooks":' in codex_hooks_raw
    codex_hooks = json.loads(codex_hooks_raw)
    assert "Stop" in codex_hooks["hooks"]
    codex_stop = codex_hooks["hooks"]["Stop"]
    assert isinstance(codex_stop, list) and len(codex_stop) == 1
    assert "matcher" not in codex_stop[0]
    assert codex_stop[0]["hooks"][0]["type"] == "command"
    assert f'"{fake_home / ".codex" / "hooks" / "titan_stop_hook.py"}"' in codex_stop[0]["hooks"][0]["command"]
    assert not (fake_home / ".codex" / "config.toml").exists()

    ag_hooks_raw = (fake_home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8")
    assert '\n  "PreInvocation":' in ag_hooks_raw
    antigravity_hooks = json.loads(ag_hooks_raw)
    assert "PreInvocation" in antigravity_hooks
    assert "Stop" in antigravity_hooks


def test_titan_install_idempotent_and_preserves_existing_content(tmp_path: Path) -> None:
    """Re-running titan-install is idempotent and preserves user rules, settings, and hooks."""
    fake_home = tmp_path / "home"
    (fake_home / ".gemini" / "config").mkdir(parents=True)
    (fake_home / ".claude").mkdir(parents=True)
    (fake_home / ".codex").mkdir(parents=True)

    (fake_home / ".gemini" / "GEMINI.md").write_text("# User Gemini Root\n", encoding="utf-8")
    (fake_home / ".gemini" / "config" / "GEMINI.md").write_text("# User Gemini Config\n", encoding="utf-8")
    (fake_home / ".claude" / "CLAUDE.md").write_text("# User Claude Rules\n", encoding="utf-8")
    (fake_home / ".codex" / "AGENTS.md").write_text("# User Codex Rules\n", encoding="utf-8")
    (fake_home / ".codex" / "config.toml").write_text('model = "gpt-5"\n', encoding="utf-8")

    existing_claude_settings = {
        "theme": "dark",
        "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo pre"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "echo custom-claude-stop"}]}],
        },
    }
    (fake_home / ".claude" / "settings.json").write_text(
        json.dumps(existing_claude_settings), encoding="utf-8"
    )

    existing_codex_hooks = {
        "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "echo custom-codex-stop"}]}],
        }
    }
    (fake_home / ".codex" / "hooks.json").write_text(
        json.dumps(existing_codex_hooks), encoding="utf-8"
    )

    existing_ag_hooks = {
        "CustomEvent": [{"type": "command", "command": "echo custom-ag"}],
        "Stop": [{"type": "command", "command": "echo user-ag-stop"}],
    }
    (fake_home / ".gemini" / "config" / "hooks.json").write_text(
        json.dumps(existing_ag_hooks), encoding="utf-8"
    )

    # Pre-existing non-executable stop hook file gets chmod +x on update.
    hook_file = fake_home / ".claude" / "hooks" / "titan_stop_hook.py"
    hook_file.parent.mkdir(parents=True, exist_ok=True)
    hook_file.write_text("# stale hook\n", encoding="utf-8")
    os.chmod(hook_file, 0o644)

    first = installer.install_all(
        targets="all",
        home=fake_home,
        bridge_dir=tmp_path / "bridge",
        install_mcp=False,
    )
    assert any(c.status in ("created", "updated") for c in first.changes)

    assert (fake_home / ".gemini" / "GEMINI.md").read_text(encoding="utf-8").startswith("# User Gemini Root\n")
    assert (fake_home / ".gemini" / "config" / "GEMINI.md").read_text(encoding="utf-8").startswith("# User Gemini Config\n")
    assert (fake_home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8").startswith("# User Claude Rules\n")
    assert (fake_home / ".codex" / "AGENTS.md").read_text(encoding="utf-8").startswith("# User Codex Rules\n")
    assert (fake_home / ".codex" / "config.toml").read_text(encoding="utf-8") == 'model = "gpt-5"\n'
    assert hook_file.stat().st_mode & stat.S_IXUSR

    merged_claude = json.loads((fake_home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert merged_claude["theme"] == "dark"
    assert len(merged_claude["hooks"]["PreToolUse"]) == 1
    assert len(merged_claude["hooks"]["Stop"]) == 2
    assert merged_claude["hooks"]["Stop"][0]["hooks"][0]["command"] == "echo custom-claude-stop"

    merged_codex = json.loads((fake_home / ".codex" / "hooks.json").read_text(encoding="utf-8"))
    assert len(merged_codex["hooks"]["Stop"]) == 2
    assert merged_codex["hooks"]["Stop"][0]["hooks"][0]["command"] == "echo custom-codex-stop"

    merged_ag = json.loads((fake_home / ".gemini" / "config" / "hooks.json").read_text(encoding="utf-8"))
    assert merged_ag["CustomEvent"] == existing_ag_hooks["CustomEvent"]
    assert len(merged_ag["Stop"]) == 2

    # Also verify MCP JSON uses 2-space indentation when enabled.
    claude_mcp_json = installer.prepare_mcp_json(
        fake_home / ".claude.json",
        servers={"playwright": {"command": "npx", "args": []}},
    )
    assert '\n  "mcpServers":' in claude_mcp_json

    second = installer.install_all(
        targets="all",
        home=fake_home,
        bridge_dir=tmp_path / "bridge",
        install_mcp=False,
    )
    assert all(c.status == "unchanged" for c in second.changes)


def test_stop_hook_script_exit_codes_and_diagnostics(tmp_path: Path) -> None:
    """titan_stop_hook.py exits 0 on continue/stop_hook_active/missing binary and 2 + stderr on block."""
    hook_script = tmp_path / "titan_stop_hook.py"
    hook_script.write_text(rules.render_stop_hook_script(), encoding="utf-8")
    os.chmod(hook_script, 0o755)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    empty_bin = tmp_path / "empty_bin"
    empty_bin.mkdir()

    fake_receipts = bin_dir / "titan-receipts"
    fake_receipts.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "print(os.environ.get('FAKE_RECEIPTS_JSON', '{\"continue\": true}'))\n",
        encoding="utf-8",
    )
    os.chmod(fake_receipts, 0o755)

    # 1. stop_hook_active=true short-circuits to exit 0 even if receipts would block.
    env_block = {**os.environ, "PATH": str(bin_dir), "FAKE_RECEIPTS_JSON": '{"continue": false, "reason": "blocked"}'}
    p_active = subprocess.run(
        [sys.executable, str(hook_script)],
        input=json.dumps({"stop_hook_active": True}),
        capture_output=True,
        text=True,
        env=env_block,
        check=False,
    )
    assert p_active.returncode == 0

    # 2. Missing titan-receipts exits 0 gracefully.
    env_absent = {**os.environ, "PATH": str(empty_bin)}
    p_absent = subprocess.run(
        [sys.executable, str(hook_script)],
        input=json.dumps({"stop_hook_active": False}),
        capture_output=True,
        text=True,
        env=env_absent,
        check=False,
    )
    assert p_absent.returncode == 0

    # 3. {"continue": true} exits 0.
    env_ok = {**os.environ, "PATH": str(bin_dir), "FAKE_RECEIPTS_JSON": '{"continue": true}'}
    p_ok = subprocess.run(
        [sys.executable, str(hook_script)],
        input=json.dumps({"stop_hook_active": False}),
        capture_output=True,
        text=True,
        env=env_ok,
        check=False,
    )
    assert p_ok.returncode == 0

    # 4. {"continue": false} / missing continue exits 2 with stderr diagnostics.
    env_fail = {
        **os.environ,
        "PATH": str(bin_dir),
        "FAKE_RECEIPTS_JSON": '{"continue": false, "decision": "continue", "reason": "missing titan-check receipt"}',
    }
    p_fail = subprocess.run(
        [sys.executable, str(hook_script)],
        input=json.dumps({"stop_hook_active": False}),
        capture_output=True,
        text=True,
        env=env_fail,
        check=False,
    )
    assert p_fail.returncode == 2
    assert "missing titan-check receipt" in p_fail.stderr


def test_orion_release_and_readme_parity() -> None:
    """Package version, pyproject.toml, and README.md match VINCE V8 (12.0.1)."""
    repo_root = Path(__file__).resolve().parent.parent
    assert titan_verify.__version__ == "12.0.1"
    pyproject_text = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    assert 'version = "12.0.1"' in pyproject_text
    readme_text = (repo_root / "README.md").read_text(encoding="utf-8")
    assert "VINCE V8" in readme_text
    assert "12.0.1" in readme_text
    for name in EXPECTED_SKILLS:
        assert name in readme_text
    assert "/reload-skills" in readme_text
    assert "/hooks" in readme_text


def test_legacy_crysta_rules_upgrade_and_corrupt_hooks_abort_before_writes(tmp_path: Path) -> None:
    """Legacy bare Crysta rules upgrade cleanly to fenced VINCE V8; corrupt JSON aborts atomically."""
    fake_home = tmp_path / "home"
    (fake_home / ".gemini" / "config").mkdir(parents=True)
    (fake_home / ".claude").mkdir(parents=True)
    (fake_home / ".codex").mkdir(parents=True)

    legacy_crysta = (
        "# TITAN-VERIFY (CRYSTA v6.2) VERIFICATION PROTOCOL (@titan / @titan-max / @titan-gpu)\n\n"
        "## KEYWORD ROUTER (CHECK FIRST ON EVERY MESSAGE)\n"
        "1. Test legacy body.\n"
        "- Confirm with zero missing or stale receipts.\n"
    )
    (fake_home / ".gemini" / "GEMINI.md").write_text(legacy_crysta, encoding="utf-8")
    (fake_home / ".claude" / "settings.json").write_text("{corrupt-json", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        installer.install_all(targets="all", home=fake_home, bridge_dir=tmp_path / "bridge", install_mcp=False)

    # Atomic pre-validation must leave GEMINI.md untouched when settings.json fails to parse.
    assert (fake_home / ".gemini" / "GEMINI.md").read_text(encoding="utf-8") == legacy_crysta
    assert not (fake_home / ".gemini" / "GEMINI.md.bak").exists()

    (fake_home / ".claude" / "settings.json").write_text('{"theme": "auto"}\n', encoding="utf-8")
    installer.install_all(
        targets="antigravity,claude,codex",
        home=fake_home,
        bridge_dir=tmp_path / "bridge",
        install_mcp=False,
    )
    upgraded = (fake_home / ".gemini" / "GEMINI.md").read_text(encoding="utf-8")
    assert "CRYSTA v6.2" not in upgraded
    assert upgraded.startswith(rules.TITAN_START_MARKER)
    assert upgraded.rstrip().endswith(rules.TITAN_END_MARKER)
    assert (fake_home / ".gemini" / "GEMINI.md.bak").read_text(encoding="utf-8") == legacy_crysta
    assert not (fake_home / ".cursor").exists()


def test_stop_hook_with_real_titan_receipts_and_malformed_stdin(tmp_path: Path) -> None:
    """Stop hook integrates end-to-end with real titan-receipts CLI and handles malformed stdin."""
    from titan_verify.receipts import record_gate_receipt, set_at_mode_session

    hook_script = tmp_path / "titan_stop_hook.py"
    hook_script.write_text(rules.render_stop_hook_script(), encoding="utf-8")
    os.chmod(hook_script, 0o755)

    ws = tmp_path / "ws"
    ws.mkdir()
    target = ws / "module.py"
    target.write_text("VALUE = 1\n", encoding="utf-8")

    bin_dir = tmp_path / "real_bin"
    bin_dir.mkdir()
    receipts_exe = bin_dir / "titan-receipts"
    repo_root = Path(__file__).resolve().parent.parent
    receipts_exe.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.path.insert(0, {str(repo_root)!r})\n"
        "from titan_verify.receipts import main\n"
        "raise SystemExit(main())\n",
        encoding="utf-8",
    )
    os.chmod(receipts_exe, 0o755)

    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}

    # Standard non-@ session with malformed stdin JSON passes cleanly.
    p_std = subprocess.run(
        [sys.executable, str(hook_script)],
        input="{not-json",
        cwd=ws,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert p_std.returncode == 0

    # Arm @titan-max without receipts -> blocked with exit 2.
    set_at_mode_session(ws, active=True, prompt="@titan-max verify module.py")
    p_blocked = subprocess.run(
        [sys.executable, str(hook_script)],
        input=json.dumps({"cwd": str(ws), "stop_hook_active": False}),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert p_blocked.returncode == 2
    assert "receipt" in p_blocked.stderr.lower()

    # Record required gate receipts -> passes with exit 0.
    for gate in ("titan-check", "titan-mutate", "titan-critic"):
        record_gate_receipt(ws, gate=gate, target_files=[target], passed=True)

    p_pass = subprocess.run(
        [sys.executable, str(hook_script)],
        input=json.dumps({"cwd": str(ws), "stop_hook_active": False}),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert p_pass.returncode == 0

