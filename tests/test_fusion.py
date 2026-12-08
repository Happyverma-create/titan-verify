"""Unit tests for Frixion v7 (@intelligence) 7-Provider Failover & Red-Team Engine."""

from pathlib import Path
from unittest.mock import patch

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

    def fake_post(cand: Candidate, *_args, **_kwargs) -> str:
        if cand.provider == "groq":
            raise TimeoutError("429 / read timed out")
        return '{"approved": true, "defects": []}'

    with patch("titan_verify.fusion._post_chat_single", side_effect=fake_post):
        used, content = _post_chat_with_failover([c1, c2], "sys", "usr")
    assert used.provider == "gemini"
    assert '"approved": true' in content


def test_proven_red_team_failure_blocks_approval_and_logs_corpus(tmp_path: Path, monkeypatch) -> None:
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
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def fake_urlopen(*_args, **_kwargs):
        return FakeResp(json.dumps(responses.pop(0)).encode("utf-8"))

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        used, content = _post_chat_with_failover([c1, c2], "sys", "usr")
    assert used.provider == "cohere"
    assert '"approved": true' in content
