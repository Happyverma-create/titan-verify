"""Local regression checks for conflict handling, provider failures and budget limits."""

import importlib
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "antigravity_ui"))
engine = importlib.import_module("orion_metacog_engine")
review = importlib.import_module("orion_deliberation")


def test_review_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "active_mode.json"
    monkeypatch.setattr(review, "ACTIVE", path)
    path.write_text('{"mode":"intelligence","effort":"max"}')
    assert review.focused("auto", "balanced")
    assert not review.focused("titan", "deep")
    assert not review.focused("intelligence", "economy")
    path.write_text("[]")
    assert not review.focused("auto", "balanced")


def test_disputed_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts = {}

    def fake(prompt: str, *args: Any, **kw: Any) -> str:
        index = kw["slot_offset"]
        prompts[index] = prompt
        return [
            "Queue depth 8 [E1].",
            "Queue depth 16 [E2].",
            "Queue depth 8 [E1]. Queue depth 16 [E2].",
            "Unknown [E1].",
        ][index]

    monkeypatch.setattr(engine, "_call_backend", fake)
    result = engine.adaptive_solve(
        "Queue depth?",
        kind="analysis",
        mode="intelligence",
        efficiency="deep",
        sources={"a": "Queue depth 8.", "b": "Queue depth 16."},
        local_only=False,
    )
    assert sorted(prompts) == [0, 1, 2, 3]
    assert "Recompute disputed" in prompts[2] and "Compare both source" in prompts[3]
    assert result["review"]["disagreements"] and not result["verified"]
    assert result["selected_proposal"] == 2 and result["citations"]["used"] == ["E1", "E2"]


def test_fault_and_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def fake(*args: Any, **kw: Any) -> str:
        calls.append(kw["slot_offset"])
        if kw["slot_offset"] != 1:
            raise TimeoutError()
        return "Surviving draft."

    monkeypatch.setattr(engine, "_call_backend", fake)
    for limit in (0, 1, 2, 3):
        calls.clear()
        result = engine.adaptive_solve(
            "Compare algorithms and prove bounds",
            kind="analysis",
            mode="intelligence",
            efficiency="deep",
            limits={"max_requests": limit},
        )
        assert sorted(calls) == list(range(limit))
        if limit >= 2:
            assert result["answer"] == "Surviving draft."


def test_failure_routing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = []
    monkeypatch.setattr(engine, "DISCIPLINE_PATH", tmp_path / "rules.json")

    def fake(prompt: str, *args: Any, **kw: Any) -> str:
        calls.append(prompt)
        return ("~~~python\nprint(int(input())+" + str(3 - len(calls)) + ")\n~~~").replace("~~~", chr(96) * 3)

    monkeypatch.setattr(engine, "_call_backend", fake)
    result = engine.adaptive_solve(
        "Implement the successor",
        mode="intelligence",
        kind="code",
        max_rounds=2,
        expected_outputs={"1": "2", "-5": "-4", "0": "1", "2245": "2246"},
        local_only=False,
        repair_budget=0,
        holdout_outputs={"99001": "99002"},
    )
    assert result["verified"] and "99001" not in str(calls)
    assert "-5" in calls[0] and "first divergence" in calls[1]
    failure = {"failure": {"name": "differential"}, "counterexample": "1", "got": "4"}
    assert review.diagnosis([failure, failure], "direct")[0] == "alternative_representation"
    assert review.diagnosis([{"failure": {"name": "build"}}], "direct")[0] == "invariants"
    assert (
        review.diagnosis([{"failure": {"name": "release_run", "error": "timeout"}}], "direct")[0] == "incremental_state"
    )


def test_coverage_and_scope() -> None:
    report = review.compare(
        "Queue depth and timeout",
        ["Queue depth and timeout [E1].", "Queue depth [E1]."],
        {
            "evidence": [{"id": "E1", "quote": "Queue depth and timeout"}],
            "omitted_ids": ["E2"],
            "conflicts": [{"ids": ["E1", "E2"]}],
        },
        [{"used": ["E1"]}] * 2,
    )
    assert not report["source_conflicts"] and review.choose(report, True) == 0
    assert not review.compare("Depth", ["Queue depth 8.", "Stack depth 16."], None, [])["disagreements"]
