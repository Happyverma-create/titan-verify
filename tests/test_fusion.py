"""Unit tests for Frixion v7 (@intelligence) 7-Provider Failover & Red-Team Engine."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from titan_verify.fusion import (
    Candidate,
    RedTeamResult,
    VerifierResult,
    _post_chat_with_failover,
    build_premortem_checklist,
    reset_circuit_breaker,
    resolve_route,
    run_fusion_tournament,
)


def test_intelligence_route_is_strict_superset() -> None:
    assert set(resolve_route("@titan-gpu")).issubset(set(resolve_route("@intelligence")))


def test_premortem_adds_domain_checks() -> None:
    checks = build_premortem_checklist("Build a Docker image and parse SPARQL results")
    assert any("Docker" in c for c in checks)
    assert any("schema parsing" in c for c in checks)


def test_circuit_breaker_switches_on_rate_limit_or_timeout() -> None:
    reset_circuit_breaker()
    c1 = Candidate("groq", "[https://example.com](https://example.com)", "k1", "m1", 10)
    c2 = Candidate("gemini", "[https://example.com](https://example.com)", "k2", "m2", 10)

    def fake_post(cand: Candidate, *_args: Any, **_kwargs: Any) -> str:
        if cand.provider == "groq":
            raise TimeoutError("429 / read timed out")
        return '{"approved": true, "defects": []}'

    with patch("titan_verify.fusion._post_chat_single", side_effect=fake_post):
        used, content = _post_chat_with_failover([c1, c2], "sys", "usr")
    assert used.provider == "gemini"
    assert '"approved": true' in content


def test_proven_red_team_failure_blocks_approval_and_logs_corpus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reset_circuit_breaker()
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    ok_axis = VerifierResult(provider="nvidia-nim", axis="invariants", model="mock", approved=True)
    failing_rt = RedTeamResult(
        provider="nvidia-nim",
        model="mistral-large-4",
        reproducer_code="assert False, 'zero division'",
        triggered_failure=True,
        exit_code=1,
        stderr="AssertionError: zero division",
    )
    corpus = tmp_path / "training_corpus.jsonl"
    with (
        patch("titan_verify.fusion._query_axis_verifier", return_value=ok_axis),
        patch("titan_verify.fusion._run_red_team_attack", return_value=failing_rt),
        patch("titan_verify.fusion._run_arbiter_synthesis", return_value="1. Guard denominator == 0"),
    ):
        report = run_fusion_tournament(code_context="def div(a, b): return a / b", corpus_path=corpus)
    assert report.approved is False
    assert "zero division" in report.proven_red_team_failures[0]
    assert corpus.exists()


def test_rules_include_intelligence_mode() -> None:
    rules_text = Path("titan_verify/rules.py").read_text(encoding="utf-8")
    assert "@intelligence" in rules_text
    assert "titan-fusion" in rules_text


def test_keyfile_loader_reads_saved_keys(tmp_path: Path) -> None:
    from titan_verify.fusion import _load_keyfile

    kf = tmp_path / "keys.env"
    kf.write_text('NVIDIA_API_KEY="nvapi-abc"\n# comment\nGROQ_API_KEY=gsk_123\n', encoding="utf-8")
    loaded = _load_keyfile(kf)
    assert loaded["NVIDIA_API_KEY"] == "nvapi-abc"
    assert loaded["GROQ_API_KEY"] == "gsk_123"


def test_null_content_triggers_failover() -> None:
    import io
    import json

    reset_circuit_breaker()
    c1 = Candidate("nvidia-nim", "https://example.com", "k1", "m1", 10)
    c2 = Candidate("cohere", "https://example.com", "k2", "m2", 10)
    responses = [
        {"choices": [{"finish_reason": "length", "message": {"content": None}}]},
        {"choices": [{"finish_reason": "stop", "message": {"content": '{"approved": true, "defects": []}'}}]},
    ]

    class FakeResp(io.BytesIO):
        pass

    def fake_urlopen(*_args: Any, **_kwargs: Any) -> FakeResp:
        return FakeResp(json.dumps(responses.pop(0)).encode("utf-8"))

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        used, content = _post_chat_with_failover([c1, c2], "sys", "usr")
    assert used.provider == "cohere"
    assert '"approved": true' in content


def test_red_team_imports_target_module_via_pythonpath(tmp_path: Path) -> None:
    from titan_verify.fusion import _run_red_team_attack

    reset_circuit_breaker()
    (tmp_path / "calc.py").write_text("def div(a: int, b: int) -> float:\n    return a / b\n", encoding="utf-8")
    cand = Candidate("openrouter", "https://example.com", "k1", "m1", 10)
    reproducer = "```python\nfrom target_code import div\nassert div(10, 0) == 0\n```"
    with patch("titan_verify.fusion._post_chat_with_failover", return_value=(cand, reproducer)):
        res = _run_red_team_attack([cand], "def div(a, b): return a / b", "div by zero", workdir=tmp_path, target_module="calc")
    assert res.triggered_failure is True
    assert "from calc import div" in res.reproducer_code
    assert "ZeroDivisionError" in res.stderr


def test_lone_uncorroborated_dissent_becomes_advisory_under_supermajority(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_circuit_breaker()
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    verdicts = iter([
        VerifierResult(provider="p1", axis="a1", model="m1", approved=True),
        VerifierResult(provider="p2", axis="a2", model="m2", approved=True),
        VerifierResult(provider="p3", axis="a3", model="m3", approved=False, defects=["speculative overflow claim"]),
    ])
    passing_rt = RedTeamResult(provider="p1", model="m1", reproducer_code="assert True", triggered_failure=False, exit_code=0)
    with (
        patch("titan_verify.fusion._query_axis_verifier", side_effect=lambda *a, **k: next(verdicts)),
        patch("titan_verify.fusion._run_red_team_attack", return_value=passing_rt),
        patch("titan_verify.fusion._run_arbiter_synthesis", return_value="APPROVED: ZERO FLAWS"),
    ):
        report = run_fusion_tournament(code_context="def f(x): return x + 1")
    assert report.approved is True
    assert report.ranked_defects == []
    assert report.advisory_notes == ["speculative overflow claim"]


def test_quorum_blocks_approval_when_majority_axes_error(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_circuit_breaker()
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    verdicts = iter([
        VerifierResult(provider="openrouter", axis="runtime", model="m1", approved=True),
        VerifierResult(provider="failover-exhausted", axis="invariants", model="none", approved=False, error="timeout"),
        VerifierResult(provider="failover-exhausted", axis="boundaries", model="none", approved=False, error="timeout"),
    ])
    passing_rt = RedTeamResult(provider="openrouter", model="m1", reproducer_code="assert True", triggered_failure=False, exit_code=0)
    with (
        patch("titan_verify.fusion._query_axis_verifier", side_effect=lambda *a, **k: next(verdicts)),
        patch("titan_verify.fusion._run_red_team_attack", return_value=passing_rt),
        patch("titan_verify.fusion._run_arbiter_synthesis", return_value="APPROVED"),
    ):
        report = run_fusion_tournament(code_context="def f(x): return x + 1")
    assert report.approved is False
