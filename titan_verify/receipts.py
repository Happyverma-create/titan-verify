"""SHA-256 gate receipts and @-mode-scoped Antigravity Stop hook."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

AT_MODES: tuple[str, ...] = ("@titan", "@titan-max", "@titan-gpu", "@intelligence")
REQUIRED_GATES: tuple[str, ...] = ("titan-check", "titan-mutate", "titan-critic")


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
    rp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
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
        if tf.is_file():
            hashes[str(tf.resolve())] = sha256_file(tf)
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

    current_hashes: dict[str, str] = {
        str(p.resolve()): sha256_file(p) for p in watched_files if p.is_file()
    }
    if not current_hashes:
        return True, []

    entries: list[dict[str, Any]] = list(data.get("entries", []))
    missing: list[str] = []
    for gate in required_gates:
        ok = False
        for rec in reversed(entries):
            if rec.get("gate") != gate or not rec.get("passed"):
                continue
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

    py_files = [
        p
        for p in sorted(workspace.rglob("*.py"))
        if ".venv" not in p.parts and ".titan-verify" not in p.parts
    ]
    ok, missing = verify_receipts_for_files(workspace, py_files)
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
        prompt = args.prompt
        if not prompt and not sys.stdin.isatty():
            prompt = sys.stdin.read()
        set_at_mode_session(ws, active=any(m in prompt for m in AT_MODES), prompt=prompt)
        return 0
    if args.cmd == "disarm":
        set_at_mode_session(ws, active=False, prompt="")
        return 0
    if args.cmd == "record":
        record_gate_receipt(ws, gate=args.gate, target_files=list(args.files), passed=bool(args.passed), detail=args.detail)
        return 0
    if args.cmd == "stop-hook":
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        out = run_stop_hook(ws, raw)
        print(json.dumps(out))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
