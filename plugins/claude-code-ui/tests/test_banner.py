"""BetterGravity plugin configuration and offline render tests."""

import base64
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "antigravity_ui"))
import orion_web_gui as studio  # noqa: E402


@pytest.fixture
def target(tmp_path, monkeypatch):
    folder = tmp_path / "BetterGravity"
    folder.mkdir()
    monkeypatch.setattr(studio, "TITAN_DIR", tmp_path)
    monkeypatch.setattr(studio, "ULTRA_BANNER_FILE", tmp_path / "ultra_banner.json")
    monkeypatch.setattr(studio, "get_bettergravity_dir", lambda: folder)
    return folder


def test_upgrade_offline_card_and_removal(target):
    plugin = target / "plugins/orion-ultra-banner"
    plugin.mkdir(parents=True)
    (plugin / "manifest.json").write_text("{}")
    (plugin / "notes.txt").write_text("keep")
    settings = target / "settings.json"
    settings.write_text('{"plugins":{"enabled":["titan-mode-switcher","hyperdive-sidebar"]},"theme":"custom"}')
    picture = "data:image/png;base64," + base64.b64encode(b"test-data" * 8000).decode()
    assert studio.install_ultra_banner_plugin('<img onerror="alert()">', "A&B", picture, "violet")["ok"]
    studio.repair_ultra_banner()
    s = json.loads(settings.read_text())
    assert s == {
        "plugins": {"enabled": ["titan-mode-switcher", "hyperdive-sidebar", "orion-ultra-banner"]},
        "theme": "custom",
    }
    assert json.loads((plugin / "plugin.json").read_text())["main"] == "index.js"
    assert "<img onerror" not in (plugin / "index.js").read_text(encoding="utf8")
    subprocess.run(
        [
            "node",
            str(Path(__file__).with_name("banner_dom.cjs")),
            str(plugin / "index.js"),
            str(ROOT / studio.banner.SWITCHER),
        ],
        check=True,
        timeout=8,
    )
    assert studio.remove_ultra_banner_plugin()["ok"]
    assert (plugin / "notes.txt").read_text() == "keep"
    assert not (plugin / "index.js").exists() and "orion-ultra-banner" not in settings.read_text()
    assert not studio.read_ultra_banner()["enabled"]


def test_broken_settings_are_preserved(target):
    path = target / "settings.json"
    path.write_text('{"plugins":{}')
    assert not studio.install_ultra_banner_plugin("Example")["ok"]
    assert path.read_text() == '{"plugins":{}'
    assert not studio.ULTRA_BANNER_FILE.exists()


def test_avatar_limit_does_not_destroy_existing_profile(target):
    assert studio.install_ultra_banner_plugin("Example", pfp_data_url="data:image/png;base64,aW1n")["ok"]
    assert not studio.install_ultra_banner_plugin("Change", pfp_data_url="data:image/svg+xml;base64,AAAA")["ok"]
    assert studio.read_ultra_banner()["name"] == "Example"
    assert studio.find_pfp_file().read_bytes() == b"img"
