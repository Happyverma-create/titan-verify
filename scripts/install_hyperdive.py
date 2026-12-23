"""Install the personal sidebar card, never place a credential in the source tree."""

import argparse
import json
import os
import runpy
from pathlib import Path

from register_mcp import ROOT, replace_with_backup


def install(target: Path, enable: bool = True) -> None:
    source = ROOT / "plugins" / "hyperdive-sidebar"
    target = target.expanduser().resolve()
    if target.is_relative_to(ROOT):
        raise ValueError("Choose a BetterGravity directory outside the repository")
    dest = target / "plugins" / "hyperdive-sidebar"
    for path in (dest / "index.js", dest / "plugin.json", target / "settings.json"):
        if not path.resolve().is_relative_to(target) or path.is_symlink():
            raise ValueError("Unexpected link in plugin path")
    settings = target / "settings.json"
    if enable:
        cfg = json.loads(settings.read_text(encoding="utf-8-sig")) if settings.exists() else {}
        enabled = cfg.setdefault("plugins", {}).setdefault("enabled", [])
        if not isinstance(enabled, list):
            raise ValueError("Enable HyperDive in BetterGravity settings manually")
        if "hyperdive-sidebar" not in enabled:
            enabled.append("hyperdive-sidebar")
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        dest.chmod(0o700)
    token = runpy.run_path(str(ROOT / "scripts" / "hyperdive-launcher.py"))["_load_or_create_token"]()
    js = (source / "index.js").read_text(encoding="utf8")
    if js.count("__LOCAL_LAUNCHER_TOKEN__") != 1:
        raise ValueError("Unexpected sidebar template")
    replace_with_backup(dest / "index.js", js.replace("__LOCAL_LAUNCHER_TOKEN__", token).encode())
    if os.name != "nt":
        (dest / "index.js").chmod(0o600)
    replace_with_backup(dest / "plugin.json", (source / "plugin.json").read_bytes())
    if enable:
        replace_with_backup(settings, (json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").encode())
    print("HyperDive sidebar installed. Restart BetterGravity to load the card.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    default = Path(os.environ["APPDATA"]) if os.name == "nt" else Path.home() / ".config"
    parser.add_argument("--destination", type=Path, default=default / "BetterGravity")
    parser.add_argument("--no-enable", action="store_true")
    args = parser.parse_args()
    install(args.destination, not args.no_enable)
