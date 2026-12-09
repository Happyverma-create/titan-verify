"""Tests for SHA-256 gate receipts and @-mode-scoped Stop hook."""

from __future__ import annotations

import json
from pathlib import Path

from titan_verify.receipts import record_gate_receipt, run_stop_hook, set_at_mode_session


def test_base_model_turn_does_not_block_stop_hook(tmp_path: Path) -> None:
    target = tmp_path / "app.py"
    target.write_text("x = 1\n", encoding="utf-8")
    out = run_stop_hook(tmp_path, json.dumps({"prompt": "Summarize this file"}))
    assert out == {"continue": True}


def test_at_mode_requires_fresh_sha256_receipts_and_invalidates_on_edit(tmp_path: Path) -> None:
    target = tmp_path / "app.py"
    target.write_text("x = 1\n", encoding="utf-8")
    set_at_mode_session(tmp_path, active=True, prompt="@intelligence harden app.py")

    blocked = run_stop_hook(tmp_path, "")
    assert blocked.get("decision") == "continue"

    for gate in ("titan-check", "titan-mutate", "titan-critic"):
        record_gate_receipt(tmp_path, gate=gate, target_files=[target], passed=True)

    assert run_stop_hook(tmp_path, "") == {"continue": True}

    # Editing target invalidates prior receipts
    target.write_text("x = 2\n", encoding="utf-8")
    stale = run_stop_hook(tmp_path, "")
    assert stale.get("decision") == "continue"
