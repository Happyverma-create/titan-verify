"""Offline regression exercises for the adaptive solver. No model credentials needed."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "antigravity_ui"))


def mod(name: str) -> Any:
    return importlib.import_module("orion_" + name)


@pytest.fixture(autouse=True)
def private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    e = mod("metacog_engine")
    monkeypatch.setattr(e, "DISCIPLINE_PATH", tmp_path / "discipline.json")
    monkeypatch.setattr(e, "_call_backend", lambda *a, **kw: pytest.fail("unexpected provider call"))


def solve(**kw: Any) -> dict[str, Any]:
    return dict(mod("metacog_engine").adaptive_solve(**kw))


def test_only_slot_goes_to_solution(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts = []

    def fake(prompt: str, *a: Any, **kw: Any) -> str:
        prompts.append(prompt)
        return "~~~python\nprint(1)\n~~~".replace("~~~", chr(96) * 3)

    monkeypatch.setattr(mod("metacog_engine"), "_call_backend", fake)
    r = solve(task="Implement and prove a function", kind="code", limits={"max_requests": 1})
    assert len(prompts) == 1 and "Produce one complete" in prompts[0]
    assert r["final_code"] and not r["verified"]


def test_search_prefers_reference_and_replays_holdout() -> None:
    good = "print(int(input())*2)"
    r = solve(
        task="Double",
        drafts=["print(2)", good],
        expected_outputs={"1": "2"},
        reference_code=good,
        diff_inputs=["3"],
        holdout_outputs={"11": "22"},
        repair_budget=0,
    )
    assert r["portfolio"]["chosen"] == 1 and r["verified"] and not r["usage"]["requests"]
    assert r["holdout"]["candidate"]["sha256"] == r["final_verification"]["sha256"]


def test_reference_only_portfolio() -> None:
    r = solve(
        task="Double",
        drafts=["print(2)", "print(0)", "print(int(input())*2)"],
        reference_code="x=int(input());print(x+x)",
        diff_inputs=["1", "93"],
    )
    assert r["verified"] and r["portfolio"]["chosen"] == 2 and r["usage"]["requests"] == 0


def test_portfolio_uses_harness() -> None:
    draft = "def double(x): return 2*x"
    r = solve(
        task="Double",
        drafts=["def double(x): return 2", draft],
        test_harness="from sol import double\nassert double(8)==16",
    )
    assert r["verified"] and r["portfolio"]["chosen"] == 1


@pytest.mark.parametrize("a,b", [(17, -23), (-11, 39), (3, 14)])
def test_coupled_parameter_repair(a: int, b: int) -> None:
    out = solve(
        task="Fix tariff",
        draft_code="v=int(input())\nprint(2*v+3)",
        expected_outputs={str(x): str(a * x + b) for x in [-4, 0, 1, 52]},
        holdout_outputs={"725": str(a * 725 + b)},
        repair_budget=4,
    )
    assert out["verified"] and not out["usage"]["requests"]
    assert out["repair"]["tested"] <= 4 and out["repair"]["method"] == "integer_parameters"
    assert out["holdout"]["candidate"]["sha256"] == out["final_verification"]["sha256"]


def test_parameter_solver_rejects_insufficient_or_inconsistent_evidence() -> None:
    code = "n=int(input());print(n*2+3)"
    for data in ({"1": "17", "2": "29"}, {"1": "1", "2": "4", "3": "9", "4": "16"}):
        assert not mod("repair").repair(code, data, 4)["verified"]
    assert mod("repair").repair(code, {"1": "15", "2": "24", "3": "33"}, 0)["tested"] == 0


def test_linked_source_discovery() -> None:
    s = {
        "notes": "The archiver runs under policy Aurora_7.",
        "spec": "Aurora_7 retains records for 31 days.",
        "noise": "The separate process runs normally.",
    }
    research = mod("research")
    r = research.retrieve("archiver", s)
    assert [v["source"] for v in r["evidence"]] == ["notes", "spec"]
    assert r["evidence"][1]["via"] == {"id": "E1", "term": "aurora_7"}
    assert r == research.retrieve("archiver", dict(reversed(list(s.items()))))
    assert len(research.retrieve("archiver", s, 1)["evidence"]) == 1
    assert not research.retrieve("unmatched", s)["evidence"]


def test_claim_level_checks() -> None:
    research = mod("research")
    r = research.retrieve("Paris Oslo", {"alpha": "Paris has 16 workers.", "beta": "Oslo has 32 workers."})
    a = research.audit("Paris has 32 workers [E1] [E2]. Unrelated cost 934.", r)
    assert a["attribution_flags"] and a["uncited_numbers"] == ["934"]
    assert not research.audit("Paris has 16 workers [E1]. Oslo has 32 workers [E2].", r)["attribution_flags"]
    assert research.audit("Paris has 16 workers [E1]. Oslo has 16 workers [E1].", r)["attribution_flags"]


def test_synthesis_cannot_launder_numbers(monkeypatch: pytest.MonkeyPatch) -> None:
    good = "Paris has 16 workers [E1]. Oslo has 32 workers [E2]."

    def fake(*a: Any, **kw: Any) -> str:
        return good if kw["slot_offset"] == 0 else "Paris has 32 workers [E1] [E2]."

    monkeypatch.setattr(mod("metacog_engine"), "_call_backend", fake)
    r = solve(
        task="Compare Paris and Oslo",
        kind="analysis",
        local_only=False,
        sources={"alpha": "Paris has 16 workers.", "beta": "Oslo has 32 workers."},
    )
    assert r["answer"] == good and not r["verified"]


def test_compact_source_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = []

    def fake(prompt: str, *a: Any, **kw: Any) -> str:
        sent.append(prompt)
        return "Queue depth 7 [E1]"

    monkeypatch.setattr(mod("metacog_engine"), "_call_backend", fake)
    src = {"a": "Queue depth 7.", "b": "Queue depth 8.", "z": "Queue " + "界" * 1800}
    out = solve(
        task="Queue depth?",
        kind="analysis",
        sources=src,
        context="low relevance " * 300,
        local_only=False,
        limits={"max_context_bytes": 512},
        max_rounds=1,
    )
    assert len(sent) == 1 and "Queue depth 7" in sent[0] and "Queue depth 8" in sent[0]
    assert "界" not in sent[0] and len(sent[0].encode()) < 850
    assert out["research"]["prompt_bytes"] <= 512
    assert out["research"]["omitted_ids"] == ["E3"]


def test_mcp_roundtrip_sources() -> None:
    r = json.loads(
        mod("intelligence_mcp").invoke(
            "adaptive_solve",
            {
                "task": "archiver",
                "sources": {"a": "archiver uses Orion_Q3", "b": "Orion_Q3 keeps 14 copies"},
                "background": False,
                "limits": {"max_requests": 0},
            },
        )
    )
    assert "14 copies" in r["answer"] and not r["usage"]["requests"] and not r["verified"]


def test_legacy_mcp_path_honors_budget_and_holdouts() -> None:
    server = mod("intelligence_mcp")
    schema = next(t for t in server.TOOLS if t["name"] == "metacog_dialectic_solve")["inputSchema"]["properties"]
    assert {"local_only", "drafts", "holdout_outputs", "limits"} <= schema.keys()
    res = json.loads(
        server.invoke(
            "metacog_dialectic_solve",
            {
                "task": "Fix offset",
                "draft_code": "print(int(input())+4)",
                "expected_outputs": {"0": "23", "1": "24", "2": "25"},
                "local_only": True,
                "limits": {"max_requests": 0},
                "holdout_outputs": {"99": "122"},
            },
        )
    )
    assert res["verified"] and res["holdout"]["candidate"]["passed"] == 1 and res["usage"]["requests"] == 0
    blocked = json.loads(
        server.invoke("metacog_dialectic_solve", {"task": "Implement binary search", "limits": {"max_requests": 0}})
    )
    assert blocked["status"] == "resource_limit" and blocked["usage"]["requests"] == 0


def test_local_lookup_precedes_context_trimming() -> None:
    text = "io_workers = 24\n" + ("standby logs\n" * 5000)
    out = solve(task="What is io_workers?", kind="analysis", context=text, limits={"max_context_bytes": 512})
    assert out["answer"] == "24" and out["lookup"]["line"] == 1 and not out["verified"]
    assert not out["usage"]["requests"] and out["model_calls"] == 0


def test_lookup_rejects_conflict_and_complex_questions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod("metacog_engine"), "_call_backend", lambda *a, **kw: "needs review")
    text = "retry_count = 5\n" + ("status\n" * 3000)
    for task, ctx in [
        ("What is retry_count?", text + "retry_count: 6"),
        ("Explain retry_count", text),
        ("Return retry_count", "retry_count = 10 / 2"),
        ("Find retry_count", "retry_count = 5 minutes"),
        ("What is retry_count?", "retry_count = 4\nretry_count is deprecated"),
    ]:
        result = solve(task=task, kind="analysis", context=ctx)
        assert result["answer"] == "needs review" and result["model_calls"] > 0


def test_offline_provider_limit_never_enters_backend() -> None:
    result = solve(
        task="Compare cache sizes", sources={"x": "Cache size 16 MB"}, local_only=False, limits={"max_requests": 0}
    )
    assert result["usage"]["blocked"] and result["model_calls"] == 0 and "16 MB" in result["answer"]
    assert not result["verified"]


def test_contradiction_requires_full_replay() -> None:
    outputs = {str(i): str(23 * i + 14) for i in range(15)}
    outputs["1"] = "90"
    result = mod("repair").repair("x=int(input()); print(x*3+2)", outputs, 3)
    assert not result["verified"] and result["tested"] <= 3
