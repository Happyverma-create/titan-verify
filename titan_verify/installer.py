"""Cross-platform installer for Titan-Verify (Crysta v6.2) rules, MCP configs, and bridge scripts."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import stat
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from titan_verify.rules import CRYSTA_V6_RULES, build_mcp_servers, render_cursor_mdc

VALID_TARGETS: tuple[str, ...] = ("claude", "antigravity", "cursor")


@dataclass(frozen=True)
class PlatformInfo:
    """Detected host platform characteristics anchored to ``Path.home()``."""

    os_name: str
    system: str
    home: Path
    npx_command: str
    kaggle_dir: Path
    bridge_dir: Path

    @property
    def platform_label(self) -> str:
        """Normalized lowercase platform identifier: windows, macos, or linux."""
        if self.os_name == "nt" or self.system.lower() == "windows":
            return "windows"
        if self.system == "Darwin":
            return "macos"
        return "linux"


@dataclass(frozen=True)
class FileChange:
    """Record of a planned or applied file update."""

    path: Path
    status: str  # "created", "updated", "unchanged"
    backup_path: Path | None = None


@dataclass(frozen=True)
class InstallReport:
    """Summary of an installation run."""

    platform_info: PlatformInfo
    targets: tuple[str, ...]
    changes: tuple[FileChange, ...]
    dry_run: bool


def detect_platform(
    home: Path | None = None,
    os_name: str | None = None,
    system: str | None = None,
    bridge_dir: Path | None = None,
) -> PlatformInfo:
    """Detect Windows (nt), macOS (Darwin), or Linux paths and ``npx`` executable."""
    resolved_home = Path.home() if home is None else Path(home)
    resolved_os_name = os.name if os_name is None else os_name
    if system is not None:
        resolved_system = system
    elif resolved_os_name == "nt":
        resolved_system = "Windows"
    else:
        resolved_system = platform.system()

    npx_name = "npx.cmd" if resolved_os_name == "nt" else "npx"
    npx_command = shutil.which(npx_name) or npx_name

    env_kaggle_dir = os.environ.get("KAGGLE_CONFIG_DIR")
    kaggle_dir = (
        Path(env_kaggle_dir)
        if env_kaggle_dir and home is None
        else resolved_home / ".kaggle"
    )
    resolved_bridge_dir = (
        bridge_dir if bridge_dir is not None else resolved_home / "kaggle_bridge"
    )

    return PlatformInfo(
        os_name=resolved_os_name,
        system=resolved_system,
        home=resolved_home,
        npx_command=npx_command,
        kaggle_dir=kaggle_dir,
        bridge_dir=resolved_bridge_dir,
    )


def resolve_targets(targets: Sequence[str] | str, home: Path) -> tuple[str, ...]:
    """Resolve ``auto``, ``all``, or explicit target names into a deduplicated tuple."""
    raw_items: list[str]
    if isinstance(targets, str):
        raw_items = [part.strip().lower() for part in targets.split(",") if part.strip()]
    else:
        raw_items = [
            part.strip().lower()
            for item in targets
            for part in item.split(",")
            if part.strip()
        ]

    if not raw_items or raw_items == ["auto"]:
        detected = tuple(
            target
            for target, marker in (
                ("claude", home / ".claude"),
                ("antigravity", home / ".gemini"),
                ("cursor", home / ".cursor"),
            )
            if marker.exists()
        )
        return detected if detected else VALID_TARGETS

    if "all" in raw_items:
        return VALID_TARGETS

    resolved: list[str] = []
    for item in raw_items:
        if item not in VALID_TARGETS:
            valid_str = ", ".join((*VALID_TARGETS, "auto", "all"))
            raise ValueError(f"Unknown target {item!r}. Expected one of: {valid_str}")
        if item not in resolved:
            resolved.append(item)
    return tuple(resolved)


def _atomic_write_text(path: Path, content: str, preserve_mode: int | None = None) -> None:
    """Atomically write UTF-8 text via temp file + ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            handle.write(content)
            tmp_path = Path(handle.name)
        if preserve_mode is not None:
            os.chmod(tmp_path, preserve_mode)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def write_text_with_backup(
    path: Path,
    content: str,
    dry_run: bool = False,
    executable: bool = False,
) -> FileChange:
    """Write ``content`` to ``path``, creating a ``.bak`` copy before overwriting."""
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        if existing == content:
            return FileChange(path=path, status="unchanged", backup_path=None)

        backup_path = path.with_name(f"{path.name}.bak")
        if not dry_run:
            shutil.copy2(path, backup_path)
            mode = stat.S_IMODE(path.stat().st_mode)
            if executable and os.name != "nt":
                mode |= stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
            _atomic_write_text(path, content, preserve_mode=mode)
        return FileChange(path=path, status="updated", backup_path=backup_path)

    if not dry_run:
        created_mode: int | None = 0o755 if (executable and os.name != "nt") else None
        _atomic_write_text(path, content, preserve_mode=created_mode)
    return FileChange(path=path, status="created", backup_path=None)


def prepare_mcp_json(
    path: Path,
    servers: dict[str, dict[str, Any]],
    overwrite_existing: bool = False,
) -> str:
    """Load and merge ``mcpServers`` in memory before any disk writes occur."""
    data: dict[str, Any] = {}
    if path.exists():
        raw = path.read_text(encoding="utf-8").strip()
        if raw:
            loaded = json.loads(raw)
            if not isinstance(loaded, dict):
                raise ValueError(f"Expected JSON object in {path}")
            data = loaded

    existing_servers = data.get("mcpServers")
    if existing_servers is None:
        merged_servers: dict[str, Any] = {}
    elif isinstance(existing_servers, dict):
        merged_servers = dict(existing_servers)
    else:
        raise ValueError(f"Expected 'mcpServers' JSON object in {path}")

    for server_name, server_cfg in servers.items():
        if overwrite_existing or server_name not in merged_servers:
            merged_servers[server_name] = server_cfg

    data["mcpServers"] = merged_servers
    return json.dumps(data, indent=2) + "\n"


def get_target_paths(home: Path, target: str) -> dict[str, Any]:
    """Return rule and MCP paths for a supported client."""
    if target == "claude":
        return {
            "rules": [home / ".claude" / "CLAUDE.md"],
            "mcp": home / ".claude.json",
            "rule_content": CRYSTA_V6_RULES,
        }
    if target == "antigravity":
        return {
            "rules": [
                home / ".gemini" / "GEMINI.md",
                home / ".gemini" / "config" / "GEMINI.md",
            ],
            "mcp": home / ".gemini" / "config" / "mcp_config.json",
            "rule_content": CRYSTA_V6_RULES,
        }
    if target == "cursor":
        return {
            "rules": [home / ".cursor" / "rules" / "titan-verify.mdc"],
            "mcp": home / ".cursor" / "mcp.json",
            "rule_content": render_cursor_mdc(CRYSTA_V6_RULES),
        }
    raise ValueError(f"Unsupported target: {target!r}")


def install_all(
    targets: Sequence[str] | str = "auto",
    home: Path | None = None,
    os_name: str | None = None,
    system: str | None = None,
    bridge_dir: Path | None = None,
    install_mcp: bool = True,
    install_bridge: bool = True,
    overwrite_mcp: bool = False,
    dry_run: bool = False,
) -> InstallReport:
    """Install Crysta v6 rules, MCP definitions, and bridge assets."""
    info = detect_platform(home=home, os_name=os_name, system=system, bridge_dir=bridge_dir)
    selected = resolve_targets(targets, info.home)
    servers = build_mcp_servers(info.npx_command)

    # Validate and stage all writes in memory before touching disk so partial failures never desync configs.
    planned_writes: list[tuple[Path, str, bool]] = []
    for target in selected:
        spec = get_target_paths(info.home, target)
        rule_content: str = spec["rule_content"]
        for rule_path in spec["rules"]:
            planned_writes.append((rule_path, rule_content, False))
        if install_mcp:
            mcp_path: Path = spec["mcp"]
            merged_json = prepare_mcp_json(
                mcp_path,
                servers=servers,
                overwrite_existing=overwrite_mcp,
            )
            planned_writes.append((mcp_path, merged_json, False))

    if install_bridge:
        pkg_dir = Path(__file__).resolve().parent
        bridge_assets = (
            ("run_on_kaggle.py", True),
            ("kaggle_critic.py", True),
            ("dom_probe.js", False),
        )
        for asset_name, is_exec in bridge_assets:
            src = pkg_dir / asset_name
            dst = info.bridge_dir / asset_name
            planned_writes.append((dst, src.read_text(encoding="utf-8"), is_exec))

    changes = tuple(
        write_text_with_backup(path, content, dry_run=dry_run, executable=is_exec)
        for path, content, is_exec in planned_writes
    )
    return InstallReport(
        platform_info=info,
        targets=selected,
        changes=changes,
        dry_run=dry_run,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for ``titan-install`` / ``install.py``."""
    parser = argparse.ArgumentParser(
        description="Cross-platform installer for Titan-Verify (Crysta v6.2) rules and bridge scripts."
    )
    parser.add_argument(
        "--targets",
        default="auto",
        help="Comma-separated targets: auto, all, claude, antigravity, cursor (default: auto).",
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=None,
        help="Override home directory (defaults to Path.home()).",
    )
    parser.add_argument(
        "--bridge-dir",
        type=Path,
        default=None,
        help="Directory to install standalone bridge scripts (default: ~/kaggle_bridge).",
    )
    parser.add_argument(
        "--skip-mcp",
        action="store_true",
        help="Skip merging MCP servers into tool configuration JSON files.",
    )
    parser.add_argument(
        "--skip-bridge",
        action="store_true",
        help="Skip installing bridge scripts and dom_probe.js into bridge-dir.",
    )
    parser.add_argument(
        "--overwrite-mcp",
        action="store_true",
        help="Overwrite existing playwright/context7/memory/fetch MCP server entries.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show planned file changes and .bak backups without modifying disk.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for Titan-Verify cross-platform installation."""
    args = build_parser().parse_args(argv)
    report = install_all(
        targets=args.targets,
        home=args.home,
        bridge_dir=args.bridge_dir,
        install_mcp=not args.skip_mcp,
        install_bridge=not args.skip_bridge,
        overwrite_mcp=args.overwrite_mcp,
        dry_run=args.dry_run,
    )
    info = report.platform_info
    mode_tag = "[DRY-RUN] " if report.dry_run else ""
    print(
        f"{mode_tag}Platform: {info.platform_label} "
        f"(os.name={info.os_name}, system={info.system}, npx={info.npx_command})"
    )
    print(f"{mode_tag}Targets: {', '.join(report.targets)}")
    for change in report.changes:
        bak_note = f" (backup: {change.backup_path})" if change.backup_path else ""
        print(f"  - {change.status.upper()}: {change.path}{bak_note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
