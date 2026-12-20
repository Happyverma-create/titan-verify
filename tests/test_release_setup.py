"""Check install behavior without touching a developer's home or provider pool."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def launch(home: Path, *args: str, ok: bool = True) -> str:
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / "Roaming"), PYTHONUTF8="1")
    p = subprocess.run(
        [sys.executable, "-B", str(ROOT / "scripts" / "setup_orion.py"), *args],
        cwd=home,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
    )
    assert (p.returncode == 0) is ok, p.stderr + p.stdout
    return p.stdout + p.stderr


def test_config_preserves_local_settings(tmp_path: Path) -> None:
    config = tmp_path / "My Editor" / "mcp_config.json"
    config.parent.mkdir()
    tv = tmp_path / ".titan-verify"
    tv.mkdir()
    pool = tv / "mode_models.json"
    pool.write_bytes(b'{"titan": ["existing/model"]}\n')
    original = {"extra": 7, "mcpServers": {"other": {}, "orion-intelligence": {"env": {"KEEP": "yes"}}}}
    raw = json.dumps(original).encode("utf-8-sig")
    config.write_bytes(raw)
    launch(tmp_path, "register", "--config", str(config))
    updated = json.loads(config.read_text(encoding="utf-8"))
    assert updated["extra"] == 7
    servers = updated["mcpServers"]
    assert set(servers) == {"orion-intelligence", "orion-redteam", "other"}
    assert servers["orion-intelligence"]["env"] == {"KEEP": "yes"}
    for name in ("orion-intelligence", "orion-redteam"):
        assert Path(servers[name]["command"]).samefile(sys.executable)
        assert Path(servers[name]["args"][-1]).is_file()
    launch(tmp_path, "register", "--config", str(config))
    assert [p.read_bytes() for p in config.parent.glob("*.bak")] == [raw]
    assert pool.read_bytes() == b'{"titan": ["existing/model"]}\n'
    launch(tmp_path, "register", "--config", str(config), "--media")
    assert "extra-media" in json.loads(config.read_bytes())["mcpServers"]


def test_invalid_config_is_untouched(tmp_path: Path) -> None:
    config = tmp_path / ".gemini/config/mcp_config.json"
    config.parent.mkdir(parents=True)
    for raw in (b"{", b"[]", b'{"mcpServers":0}', b'{"mcpServers":{"orion-redteam":null}}'):
        config.write_bytes(raw)
        launch(tmp_path, "register", ok=False)
        assert config.read_bytes() == raw


def test_plugin_backup_and_reinstall(tmp_path: Path) -> None:
    target = tmp_path / "BetterGravity custom"
    plugin = target / "plugins/titan-mode-switcher"
    plugin.mkdir(parents=True)
    (plugin / "index.js").write_bytes(b"original")
    (plugin / "local.txt").write_bytes(b"personal")
    for _ in range(2):
        launch(tmp_path, "plugin", "--destination", str(target))
    assert (plugin / "local.txt").read_bytes() == b"personal"
    assert (plugin / "index.js").read_bytes() == (
        ROOT / "plugins/claude-code-ui/plugins/titan-mode-switcher/index.js"
    ).read_bytes()
    assert [p.read_bytes() for p in plugin.glob("*.bak")] == [b"original"]
    assert (target / "themes/claude-light.css").is_file()
    assert (target / "themes/claude-dark.css").is_file()


def test_clean_install_smoke(tmp_path: Path) -> None:
    out = launch(tmp_path, "check")
    assert "42 tools" in out and "3 tools" in out and "0 provider requests" in out
    assert not (tmp_path / ".titan-verify").exists()
    assert not (tmp_path / ".gemini").exists()


def test_portable_pre_invocation_hook(tmp_path: Path) -> None:
    from titan_verify.installer import ANTIGRAVITY_PRE_HOOK_CMD
    from titan_verify.receipts import run_stop_hook

    assert ANTIGRAVITY_PRE_HOOK_CMD == "titan-receipts --workspace . arm --prompt-env"
    (tmp_path / "task.py").write_text("pass\n", encoding="utf-8")
    for prompt, via_stdin in [('@titan verify "my file.py"', ""), ("$P$G", "@titan check")]:
        subprocess.run(
            [sys.executable, "-B", "-m", "titan_verify.receipts", "--workspace", str(tmp_path), "arm", "--prompt-env"],
            env=dict(os.environ, PROMPT=prompt), cwd=ROOT, input=via_stdin, text=True, check=True, timeout=10,
        )
        assert run_stop_hook(tmp_path, "").get("decision") == "continue"
