"""SHA-256 gate receipts and @-mode-scoped Antigravity Stop hook."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess  # nosec B404
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

AT_MODES: tuple[str, ...] = ("@titan", "@titan-max", "@titan-gpu", "@intelligence")
REQUIRED_GATES: tuple[str, ...] = ("titan-check", "titan-mutate", "titan-critic")


SOURCE_SUFFIXES = frozenset(
    [
        ".py",
        ".pyi",
        ".go",
        ".cpp",
        ".cc",
        ".cxx",
        ".c",
        ".h",
        ".hpp",
        ".hxx",
        ".hh",
        ".rs",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mts",
        ".mjs",
        ".cjs",
        ".sql",
        ".zig",
        ".java",
        ".kt",
        ".cs",
        ".swift",
        ".sh",
        ".ps1",
        ".rb",
        ".php",
        ".vue",
        ".svelte",
        ".html",
        ".css",
        ".scss",
        ".toml",
        ".cmake",
        ".cu",
        ".cuh",
        ".lua",
        ".dart",
        ".scala",
        ".clj",
        ".fs",
        ".ex",
        ".exs",
        ".r",
        ".jl",
        ".hs",
        ".m",
        ".mm",
        ".asm",
        ".s",
        ".pl",
        ".proto",
        ".graphql",
    ]
)
BUILD_FILES = frozenset(
    (
        "CMakeLists.txt",
        "Makefile",
        "Dockerfile",
        "package.json",
        "tsconfig.json",
        "go.mod",
        "go.sum",
        "Cargo.lock",
        "package-lock.json",
        "compile_commands.json",
    )
)
EXCLUDED = frozenset(
    (
        ".git",
        ".venv",
        "venv",
        "target",
        "build",
        "__pycache__",
        ".titan-verify",
        "dist",
        "node_modules",
        "vendor",
        ".cache",
        ".tox",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".hypothesis",
    )
)


def _source(rel: Path) -> bool:
    return not any(part in EXCLUDED for part in rel.parts) and (
        rel.name in BUILD_FILES or rel.suffix.lower() in SOURCE_SUFFIXES
    )


def watched_sources(workspace: Path) -> list[Path]:
    """Collect staged, unstaged, deleted and untracked sources. NUL delimiters preserve spaces."""
    root = workspace.resolve()
    if (root / ".git").exists():
        try:
            status = subprocess.run(  # nosec B603 B607
                [
                    "git",
                    "--no-optional-locks",
                    "status",
                    "--porcelain=v1",
                    "-z",
                    "--untracked-files=all",
                    "--no-renames",
                    "--",
                    ".",
                ],
                capture_output=True,
                cwd=root,
                timeout=10,
                check=True,
            )
            files = [Path(os.fsdecode(line[3:])) for line in status.stdout.split(b"\0") if len(line) > 3]
            return sorted(
                root / rel for rel in files if _source(rel) and not rel.is_absolute() and ".." not in rel.parts
            )
        except (OSError, subprocess.SubprocessError):
            pass
    result: list[Path] = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in EXCLUDED and not d.endswith(".egg-info")]
        result.extend(Path(base) / f for f in names if _source(Path(f)))
    return sorted(result)


def _digest(path: Path) -> str:
    if path.is_symlink():
        return "link:" + hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()
    return sha256_file(path) if path.is_file() else "absent"


def _required(data: dict[str, Any]) -> tuple[str, ...]:
    modes = data.get("detected_modes") or []
    if "@intelligence" in modes:
        return ("titan-check", "titan-mutate", "titan-fusion")
    if modes == ["@titan"]:
        return ("titan-check", "titan-mutate")
    return REQUIRED_GATES


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def receipts_path(workspace: Path) -> Path:
    return workspace.resolve() / ".titan-verify" / "receipts.json"


def load_receipts(workspace: Path) -> dict[str, Any]:
    rp = receipts_path(workspace)
    if not rp.is_file():
        return {"session_at_mode": False, "entries": []}
    try:
        data = json.loads(rp.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("session_at_mode", False)
            data.setdefault("entries", [])
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"session_at_mode": False, "entries": []}


def save_receipts(workspace: Path, payload: dict[str, Any]) -> Path:
    rp = receipts_path(workspace)
    rp.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=rp.parent, delete=False, encoding="utf-8") as temp:
        temp.write(json.dumps(payload, indent=2) + "\n")
    os.replace(temp.name, rp)
    return rp


def set_at_mode_session(workspace: Path, active: bool, prompt: str = "") -> Path:
    data = load_receipts(workspace)
    detected = [m for m in AT_MODES if m in prompt]
    data["session_at_mode"] = bool(active or detected)
    data["detected_modes"] = detected
    data["updated_at"] = time.time()
    return save_receipts(workspace, data)


def record_gate_receipt(
    workspace: Path,
    gate: str,
    target_files: list[Path],
    passed: bool,
    detail: str = "",
) -> Path:
    data = load_receipts(workspace)
    hashes: dict[str, str] = {}
    for tf in target_files:
        path = workspace.resolve() / tf
        hashes[str(path.absolute())] = _digest(path)
    entries: list[dict[str, Any]] = list(data.get("entries", []))
    entries.append(
        {
            "gate": gate,
            "passed": passed,
            "detail": detail,
            "file_hashes": hashes,
            "timestamp": time.time(),
        }
    )
    data["entries"] = entries[-200:]
    return save_receipts(workspace, data)


def verify_receipts_for_files(
    workspace: Path,
    watched_files: list[Path],
    required_gates: tuple[str, ...] = REQUIRED_GATES,
) -> tuple[bool, list[str]]:
    data = load_receipts(workspace)
    if not data.get("session_at_mode"):
        return True, []

    current_hashes: dict[str, str] = {str(p.absolute()): _digest(p) for p in watched_files}
    if not current_hashes:
        return True, []

    entries: list[dict[str, Any]] = list(data.get("entries", []))
    missing: list[str] = []
    for gate in required_gates:
        ok = False
        for rec in reversed(entries):
            if rec.get("gate") != gate:
                continue
            if not rec.get("passed"):
                break
            rec_hashes: dict[str, str] = dict(rec.get("file_hashes") or {})
            if all(rec_hashes.get(fp) == digest for fp, digest in current_hashes.items()):
                ok = True
                break
        if not ok:
            missing.append(gate)
    return (len(missing) == 0), missing


def run_stop_hook(workspace: Path, hook_payload_raw: str | None = None) -> dict[str, Any]:
    prompt_text = ""
    if hook_payload_raw:
        try:
            parsed = json.loads(hook_payload_raw)
            if isinstance(parsed, dict):
                prompt_text = str(parsed.get("prompt") or parsed.get("message") or "")
        except json.JSONDecodeError:
            prompt_text = hook_payload_raw

    if any(m in prompt_text for m in AT_MODES):
        set_at_mode_session(workspace, active=True, prompt=prompt_text)

    data = load_receipts(workspace)
    # Normal base-model prompts without an active @-mode session never block
    if not data.get("session_at_mode"):
        return {"continue": True}

    files = watched_sources(workspace)
    ok, missing = verify_receipts_for_files(workspace, files, _required(data))
    if ok:
        return {"continue": True}
    return {
        "decision": "continue",
        "reason": (
            "Active @-mode gate receipt check failed for current file hashes; "
            f"missing/stale passing receipts for: {', '.join(missing)}."
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="titan-receipts",
        description="Manage SHA-256 gate receipts and @-mode-scoped Antigravity Stop hook.",
    )
    parser.add_argument("--workspace", type=Path, default=Path("."), help="Target workspace root.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_arm = sub.add_parser("arm", help="Arm @-mode session if prompt contains an @ mode.")
    p_arm.add_argument("--prompt-env", action="store_true", help="Read the host PROMPT without shell expansion.")
    p_arm.add_argument("--prompt", default="", help="Prompt or stdin text.")

    sub.add_parser("disarm", help="Clear @-mode enforcement for standard base-model turns.")

    p_rec = sub.add_parser("record", help="Record a passing or failing gate receipt.")
    p_rec.add_argument("--gate", required=True, help="Gate name (e.g. titan-check, titan-mutate, titan-critic).")
    p_rec.add_argument("--passed", action="store_true", help="Mark gate as passed.")
    p_rec.add_argument("--detail", default="", help="Optional summary detail.")
    p_rec.add_argument("files", nargs="*", type=Path, help="Files bound by SHA-256.")

    sub.add_parser("stop-hook", help="Evaluate Antigravity Stop hook JSON on stdin.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ws = args.workspace.resolve()
    if args.cmd == "arm":
        prompt = args.prompt or (os.environ.get("PROMPT", "") if args.prompt_env else "")
        if not args.prompt and not any(m in prompt for m in AT_MODES) and not sys.stdin.isatty():
            prompt = sys.stdin.read()
        set_at_mode_session(ws, active=any(m in prompt for m in AT_MODES), prompt=prompt)
        return 0
    if args.cmd == "disarm":
        set_at_mode_session(ws, active=False, prompt="")
        return 0
    if args.cmd == "record":
        record_gate_receipt(
            ws, gate=args.gate, target_files=list(args.files), passed=bool(args.passed), detail=args.detail
        )
        return 0
    if args.cmd == "stop-hook":
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        out = run_stop_hook(ws, raw)
        print(json.dumps(out))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
