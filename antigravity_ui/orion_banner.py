"""One banner renderer for the bundled switcher and the offline BetterGravity plugin."""

from __future__ import annotations

import base64
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

PLUGIN = "orion-ultra-banner"
SWITCHER = Path("plugins/claude-code-ui/plugins/titan-mode-switcher/index.js")
BEGIN = "/* ORION_ULTRA_BANNER_START */"
END = "/* ORION_ULTRA_BANNER_END */"
SEED = "/* PROFILE_SEED */ null"
LOCK = threading.RLock()
MAX_IMAGE = 5 * 1024 * 1024
MANIFEST = {
    "name": "Claude Code Ultra Banner",
    "description": "Show your local Claude Code Ultra profile above Settings.",
    "version": "15.1.0",
    "main": "index.js",
}
MIME = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp"}


def render(root: Path, profile: dict[str, Any], photo: Path | None) -> str:
    raw = (root / SWITCHER).read_text(encoding="utf8")
    block = raw[raw.index(BEGIN) : raw.index(END) + len(END)]
    if block.count(SEED) != 1:
        raise ValueError("Banner renderer is missing its profile slot")
    # Never include other settings, the launcher token or arbitrary profile fields.
    seed = {k: profile.get(k) for k in ("enabled", "name", "badge", "theme", "updated_at", "pfp_url")}
    if photo and not photo.is_symlink() and photo.stat().st_size <= MAX_IMAGE and photo.suffix in MIME:
        seed["avatar"] = "data:image/" + MIME[photo.suffix] + ";base64," + base64.b64encode(photo.read_bytes()).decode()
    encoded = json.dumps(seed, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    return block.replace(SEED, encoded) + "\n"


def replace(path: Path, data: bytes) -> None:
    if path.is_symlink():
        raise ValueError("Unexpected link in banner path")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def settings(folder: Path, enabled: bool) -> tuple[Path, bytes | None]:
    path = folder / "settings.json"
    if path.is_symlink():
        raise ValueError("Unexpected linked settings file")
    cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    if not isinstance(cfg, dict) or not isinstance(cfg.get("plugins", {}), dict):
        raise ValueError("Unexpected BetterGravity settings format")
    plugins = cfg.setdefault("plugins", {})
    ids = plugins.setdefault("enabled", [])
    if not isinstance(ids, list):
        raise ValueError("Expected a list of enabled plugins")
    if ids.count(PLUGIN) == int(enabled):
        return path, None
    plugins["enabled"] = [i for i in ids if i != PLUGIN] + ([PLUGIN] if enabled else [])
    return path, (json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").encode()


def apply(root: Path, folder: Path, profile: dict[str, Any] | None, photo: Path | None = None) -> None:
    with LOCK:
        dest = folder / "plugins" / PLUGIN
        if dest.is_symlink() or not dest.resolve().is_relative_to(folder.resolve()):
            raise ValueError("Invalid plugin directory")
        path, data = settings(folder, profile is not None)
        if profile is not None:
            js = render(root, profile, photo)
            replace(dest / "index.js", js.encode())
            metadata = (json.dumps(MANIFEST, indent=2) + "\n").encode()
            replace(dest / "plugin.json", metadata)
            replace(dest / "manifest.json", metadata)
        if data is not None:
            if path.exists():
                replace(path.with_name("settings.before-banner.bak"), path.read_bytes())
            replace(path, data)
        if profile is None:
            for name in ("index.js", "plugin.json", "manifest.json"):
                (dest / name).unlink(missing_ok=True)
            if dest.is_dir() and not any(dest.iterdir()):
                dest.rmdir()
