"""Unit tests for Frixion v7 (@intelligence) Reasoning & Red-Team Fusion Engine."""

from pathlib import Path
from unittest.mock import patch

from titan_verify.fusion import (
    RedTeamResult,
    VerifierResult,
    build_premortem_checklist,
    resolve_route,
    run_fusion_tournament,
)


def test_intelligence_route_is_strict_superset() -> None:
    gpu_gates = set(resolve_route("@titan-gpu"))
    intel_gates = set(resolve_route("@intelligence"))
    assert gpu_gates.issubset(intel_gates)
    assert "gate4_red_team_execution" in intel_gates
    assert "gate4_arbiter_synthesis" in intel_gates


def test_premortem_adds_domain_checks() -> None:
    checks = build_premortem_checklist("Build a Docker image and parse SPARQL results")
    assert any("Docker" in c for c in checks)
    assert any("schema parsing" in c for c in checks)


def test_dual_provider_fusion_approves_zero_flaws(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    ok_axis = VerifierResult(provider="mock", axis="invariants", model="mock", approved=True)
    ok_rt = RedTeamResult(
        provider="mock", model="mock", reproducer_code="assert True", triggered_failure=False, exit_code=0
    )
    with (
        patch("titan_verify.fusion._query_axis_verifier", return_value=ok_axis) as m_axis,
        patch("titan_verify.fusion._run_red_team_attack", return_value=ok_rt) as m_rt,
    ):
        report = run_fusion_tournament(
            code_context="def add(a: int, b: int) -> int: return a + b",
            corpus_path=tmp_path / "training_corpus.jsonl",
        )
    assert m_axis.call_count == 6
    assert m_rt.call_count == 2
    assert report.approved is True
    assert report.proven_red_team_failures == []
    assert not (tmp_path / "training_corpus.jsonl").exists()


def test_proven_red_team_failure_blocks_approval_and_logs_corpus(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    ok_axis = VerifierResult(provider="nvidia-nim", axis="invariants", model="mock", approved=True)
    failing_rt = RedTeamResult(
        provider="nvidia-nim",
        model="moonshotai/kimi-k3.1-pro",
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
    assert len(report.proven_red_team_failures) == 1
    assert "zero division" in report.proven_red_team_failures[0]
    assert corpus.exists()
