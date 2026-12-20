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


def test_fusion_fails_closed_on_empty_payload_and_expands_go_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty payloads fail closed without calling providers; directory targets expand Go sources."""
    from titan_verify import fusion

    called = False

    def fail_if_called(*_a: Any, **_k: Any) -> Any:
        nonlocal called
        called = True
        raise AssertionError("Must not dispatch critics on empty payload")

    monkeypatch.setattr(fusion, "_query_axis_verifier", fail_if_called)
    empty_report = run_fusion_tournament(code_context="   \n")
    assert empty_report.approved is False
    assert not called

    empty_dir = tmp_path / "empty_go"
    empty_dir.mkdir()
    assert fusion.main([str(empty_dir), "--no-red-team"]) == 1
    assert not called

    go_dir = tmp_path / "zbench_mini"
    (go_dir / "internal" / "cmark").mkdir(parents=True)
    (go_dir / "vendor").mkdir()
    (go_dir / "go.mod").write_text("module mini\n\ngo 1.22\n", encoding="utf-8")
    (go_dir / "internal" / "cmark" / "blocks.go").write_text(
        "package cmark\n\nfunc Parse(x int) int { return x + 1 }\n", encoding="utf-8"
    )
    (go_dir / "vendor" / "skip.go").write_text("package skip\n", encoding="utf-8")

    captured_contexts: list[str] = []

    def fake_axis(_cands: Any, axis: str, _prompt: str, code_context: str) -> VerifierResult:
        captured_contexts.append(code_context)
        return VerifierResult("groq", axis, "openai/gpt-oss-120b", True)

    with patch("titan_verify.fusion._query_axis_verifier", side_effect=fake_axis):
        rc = fusion.main([str(go_dir), "--no-red-team"])
    assert rc == 0
    assert captured_contexts and "blocks.go" in captured_contexts[0]
    assert "skip.go" not in captured_contexts[0]


def test_fusion_resolves_relative_paths_for_titan_critic_and_5_provider_rotation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Relative target paths resolve to absolute paths before invoking titan-critic; all 5 providers rotate."""
    from titan_verify import fusion

    reset_circuit_breaker()
    # Exercise legacy fallback independently of the developer’s local mode file.
    monkeypatch.setattr(fusion, "MODE_MODELS_PATH", tmp_path / "absent.json")
    for var, val in (
        ("OPENROUTER_API_KEY", "sk-or-1"),
        ("NVIDIA_API_KEY", "nvapi-1"),
        ("COHERE_API_KEY", "cohere-1"),
        ("REQUESTY_API_KEY", "rqst-1"),
        ("GROQ_API_KEY", "gsk_1"),
    ):
        monkeypatch.setenv(var, val)

    proj = tmp_path / "repo"
    sub = proj / "internal" / "cmark"
    sub.mkdir(parents=True)
    (proj / "go.mod").write_text("module demo\n\ngo 1.22\n", encoding="utf-8")
    target = sub / "blocks.go"
    target.write_text("package cmark\n\nfunc Ok() int { return 1 }\n", encoding="utf-8")

    # Verify primary provider rotation covers all 5 configured providers across tasks.
    seen_primary_providers: list[str] = []

    def fake_axis(cands: list[Candidate], axis: str, _prompt: str, _code: str) -> VerifierResult:
        seen_primary_providers.append(cands[0].provider)
        return VerifierResult(cands[0].provider, axis, cands[0].model, True)

    def fake_rt(cands: list[Candidate], *_a: Any, **_k: Any) -> RedTeamResult:
        seen_primary_providers.append(cands[0].provider)
        return RedTeamResult(cands[0].provider, cands[0].model, "// ok", False, 0)

    seen_critic_cmds: list[tuple[list[str], Path | None, int]] = []

    def fake_subproc(cmd: list[str], cwd: Path | None = None, timeout_s: int = 30, **_kw: Any) -> Any:
        import subprocess

        seen_critic_cmds.append((cmd, cwd, timeout_s))
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="APPROVED: ZERO FLAWS", stderr="")

    monkeypatch.chdir(proj)
    with (
        patch("titan_verify.fusion._query_axis_verifier", side_effect=fake_axis),
        patch("titan_verify.fusion._run_red_team_attack", side_effect=fake_rt),
        patch("titan_verify.fusion._run_capped_subprocess", side_effect=fake_subproc),
    ):
        rc = fusion.main(["internal/cmark/blocks.go", "--gpu"])

    assert rc == 0
    assert set(seen_primary_providers) == {"openrouter", "nvidia-nim", "cohere", "requesty", "groq"}
    assert len(seen_critic_cmds) == 1
    cmd_args, _, gpu_timeout = seen_critic_cmds[0]
    assert gpu_timeout == 360
    assert str(target.resolve()) in cmd_args
    assert "internal/cmark/blocks.go" not in cmd_args


def test_fusion_reasoning_content_fallback_400_body_and_gpu_timeout_degradation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Extracts JSON from reasoning_content if content empty, logs 400 body, and degrades gracefully on GPU timeout."""
    import io
    import json
    import subprocess
    from urllib.error import HTTPError

    reset_circuit_breaker()
    c_bad = Candidate("openrouter", "https://example.com", "k1", "m1", 10)
    c_nim = Candidate("nvidia-nim", "https://example.com", "k2", "nvidia/nemotron-3.5-super-vl-120b-a12b", 60, max_tokens=8192)

    def fake_urlopen(req: Any, timeout: int | None = None) -> Any:
        payload = json.loads(req.data.decode("utf-8"))
        if payload["model"] == "m1":
            raise HTTPError(
                req.full_url,
                400,
                "Bad Request",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(b'{"error":"bad payload field"}'),
            )
        assert payload["max_tokens"] == 8192
        body = {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": "",
                        "reasoning_content": 'Analyzing...\n{"approved": true, "defects": []}',
                    },
                }
            ]
        }
        return io.BytesIO(json.dumps(body).encode("utf-8"))

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        used, content = _post_chat_with_failover([c_bad, c_nim], "sys", "usr", require_json=True)
    assert used.provider == "nvidia-nim"
    assert '"approved": true' in content

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    ok_axis = VerifierResult("groq", "invariants", "openai/gpt-oss-120b", True)
    passing_rt = RedTeamResult("groq", "openai/gpt-oss-120b", "assert True", False, 0)

    def timeout_gpu(*_a: Any, **_k: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd=["titan-critic"], timeout=360)

    with (
        patch("titan_verify.fusion._query_axis_verifier", return_value=ok_axis),
        patch("titan_verify.fusion._run_red_team_attack", return_value=passing_rt),
        patch("titan_verify.fusion._run_capped_subprocess", side_effect=timeout_gpu),
    ):
        report = run_fusion_tournament(
            code_context="def f(x): return x + 1",
            include_gpu_critic=True,
            gpu_timeout_s=360,
        )
    assert report.approved is True
    assert any(r.provider == "kaggle-gpu" and r.error and "timed out" in r.error.lower() for r in report.results)


def test_fusion_go_red_team_and_file_line_defect_grounding(tmp_path: Path) -> None:
    """Go targets generate Go tests (never Python) and filter nonexistent files / out-of-range lines."""
    from titan_verify import fusion

    reset_circuit_breaker()
    (tmp_path / "go.mod").write_text("module sample\n\ngo 1.22\n", encoding="utf-8")
    pkg = tmp_path / "internal" / "cmark"
    pkg.mkdir(parents=True)
    go_file = pkg / "blocks.go"
    go_file.write_text(
        "package cmark\n\nfunc Double(x int) int {\n\treturn x * 2\n}\n",
        encoding="utf-8",
    )

    seen_sys_prompts: list[str] = []
    cand = Candidate("groq", "https://example.com", "k1", "openai/gpt-oss-120b", 30)

    def fake_post(
        candidates: list[Candidate],
        system_prompt: str,
        user_prompt: str,
        **_kw: Any,
    ) -> tuple[Candidate, str]:
        seen_sys_prompts.append(system_prompt)
        return (
            cand,
            "```go\npackage cmark\n\nimport \"testing\"\n\n"
            "func TestRedTeamDouble(t *testing.T) {\n"
            "\tif Double(2) != 5 { t.Fatalf(\"intentional red-team demo\") }\n"
            "}\n```",
        )

    with patch("titan_verify.fusion._post_chat_with_failover", side_effect=fake_post):
        rt = fusion._run_red_team_attack(
            [cand],
            code_context=go_file.read_text(encoding="utf-8"),
            spec="Double returns 2*x",
            workdir=tmp_path,
            target_files=(go_file,),
            target_language="go",
        )

    assert any("Go test" in sp and "Do NOT use Python" in sp for sp in seen_sys_prompts)
    assert rt.triggered_failure is True
    assert "intentional red-team demo" in (rt.stdout + rt.stderr)

    # Defect grounding must keep valid file/line citations and demote nonexistent files or out-of-range lines.
    grounded, ungrounded = fusion.filter_symbol_grounded_defects(
        [
            "In `blocks.go:3`, `Double` lacks overflow check.",
            "In `cmark.go:10`, parser leaks state.",
            "In `blocks.go:999`, `Double` panics.",
            "At line 420, `Double` returns wrong value.",
        ],
        code_context=go_file.read_text(encoding="utf-8"),
        audited_files={"blocks.go": 5, "internal/cmark/blocks.go": 5},
    )
    assert grounded == ["In `blocks.go:3`, `Double` lacks overflow check."]
    assert len(ungrounded) == 3

    parsed = fusion.build_parser().parse_args(["blocks.go"])
    assert parsed.gpu_timeout == 360
    bounded = fusion._fit_user_prompt("line1\n" + ("x" * 20000), max_input_chars=14000)
    assert len(bounded) <= 14000
    assert "TRIMMED TO PROVIDER TOKEN BUDGET" in bounded

