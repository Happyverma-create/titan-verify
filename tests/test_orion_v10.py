"""Offline regression fixtures. No provider keys, calls or real archive writes."""

from __future__ import annotations

import importlib
import json
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from titan_verify import fusion, local_runner, receipts

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "antigravity_ui"))


def mod(name: str) -> Any:
    return importlib.import_module("orion_" + name)


@pytest.fixture(autouse=True)
def private_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "redteam_mcp",
        "metacog_engine",
        "intelligence_mcp",
        "apex_v6_engine",
        "hyperion_engine",
        "evolve_engine",
    ):
        m = mod(name)
        for attr in (
            "TITAN_DIR",
            "EVO_ROOT",
            "MODE_MODELS_FILE",
            "MODE_MODELS_PATH",
            "DISCIPLINE_PATH",
            "BANDIT_PATH",
            "HEALTH_FILE",
            "DISCOVERED_FILE",
            "LEDGER_PATH",
        ):
            if hasattr(m, attr):
                monkeypatch.setattr(m, attr, tmp_path if attr == "TITAN_DIR" else tmp_path / getattr(m, attr).name)
    red = mod("redteam_mcp")
    monkeypatch.setattr(red, "load_providers", lambda: {"p": {}, "q": {}, "groq": {}})
    monkeypatch.setattr(red, "_HEALTH", {"blocked_models": {}, "blocked_providers": {}, "cooldown_models": {}})
    monkeypatch.setattr(red, "call_model", lambda *args, **kw: pytest.fail("unexpected model call"))


def test_routes_and_tiers_are_shared_without_rewriting_config() -> None:
    red = mod("redteam_mcp")
    cfg = {
        "modes": {
            "intelligence": {
                "primary": "foo/m",
                "active_10": ["foo/m", "q::n"],
                "critics": ["p::o"],
                "standby": ["p::s", "q::t"],
                "routes": {"foo/m": "q"},
            },
            "titan": ["p::fast"],
        }
    }
    raw = json.dumps(cfg)
    red.MODE_MODELS_FILE.write_text(raw)
    red.DISCOVERED_FILE.write_text(json.dumps({"p": ["foo/m", "not-chosen"]}))
    _, active, standby = red.get_mode_pools("intelligence")
    assert active == [("q", "foo/m"), ("q", "n"), ("p", "o")]
    assert standby == [("p", "s"), ("q", "t")]
    for name in ("hyperion_engine", "apex_v6_engine", "evolve_engine"):
        assert mod(name)._detect_tiers()["pools"] == {"intelligence": 3, "titan": 1}
    assert mod("intelligence_mcp")._detect_router_tiers()["scout_mode"] == "titan"
    mod("hyperion_engine").record_bandit_reward(["p/o"], 1, "cpp")
    mod("apex_v6_engine").bandit_sync_routing(False, 1)
    assert red.MODE_MODELS_FILE.read_text() == raw
    assert not red.get_mode_pools("unknown")[1]


def test_no_payload_or_vision_spill() -> None:
    red = mod("redteam_mcp")
    red.MODE_MODELS_FILE.write_text(
        json.dumps(
            {"intelligence": {"active_10": ["groq::one", "p::aya-vision-32b", "q::two"], "standby": ["p::three"]}}
        )
    )
    _, a, b = red.get_mode_pools("intelligence", domain="cpp", payload_bytes=30000)
    assert a + b == [("q", "two"), ("p", "three")]
    for err in ("HTTP 413 too large", "HTTP 400 context length", "truncated_thinking"):
        red._mark_health("q", "two", False, err)
    assert not any(red._HEALTH.values())


def test_retries_truncation_once_and_preserves_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    red = mod("redteam_mcp")
    red.MODE_MODELS_FILE.write_text(json.dumps({"intelligence": ["p::one"]}))
    calls = []

    def request(*args: Any, **kwargs: Any) -> str:
        calls.append((kwargs["max_tokens"], kwargs["system_prompt"]))
        if len(calls) == 1:
            raise RuntimeError("truncated_thinking")
        return "answer"

    monkeypatch.setattr(red, "call_model", request)
    out = mod("apex_v6_engine")._call_llm("code", "intelligence", system_prompt="role")
    assert calls == [(4096, "role"), (8192, "role")]
    assert out[1:] == (["p/one"], ["answer"])


def test_bounded_quorum(monkeypatch: pytest.MonkeyPatch) -> None:
    red = mod("redteam_mcp")
    red.MODE_MODELS_FILE.write_text(json.dumps({"intelligence": [f"p::{i}" for i in range(10)]}))
    slow = threading.Event()

    def call(provider: str, model: str, *args: Any, **kwargs: Any) -> str:
        if int(model) > 5:
            slow.wait(2)
        return "ok"

    monkeypatch.setattr(red, "call_model", call)
    monkeypatch.setattr(red, "QUORUM_AFTER", 0.025)
    t = time.monotonic()
    try:
        msg = red.run_redteam_panel("check")
        assert "6/10" in msg and time.monotonic() - t < 1.5
    finally:
        slow.set()


def test_fusion_uses_explicit_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "mode_models.json"
    cfg.write_text(json.dumps({"intelligence": {"active_10": ["foo/m"], "routes": {"foo/m": "nvidia_nim"}}}))
    monkeypatch.setattr(fusion, "MODE_MODELS_PATH", cfg)
    monkeypatch.setattr(fusion, "_resolve_provider_key", lambda *args: "fixture")
    monkeypatch.setattr(fusion, "_load_keyfile", lambda: {})
    assert [(c.provider, c.model) for c in fusion._active_candidates()] == [("nvidia-nim", "foo/m")]


def test_nonblocking_status_and_errors() -> None:
    jobs = mod("runtime").JobStore(max_workers=1, capacity=2)
    event = threading.Event()
    try:
        jid = jobs.start(lambda: event.wait(2))["job_id"]
        assert jobs.poll(jid)["state"] in {"running", "queued"}
        other = jobs.start(lambda: 1 / 0)["job_id"]
        with pytest.raises(RuntimeError):
            jobs.start(lambda: "overflow")
        event.set()
        for _ in range(100):
            if jobs.poll(other)["state"] == "failed":
                break
            time.sleep(0.005)
        assert jobs.poll(jid)["result"] is True
        assert jobs.poll(other)["state"] == "failed"
        with pytest.raises(KeyError):
            jobs.poll("unknown")
    finally:
        event.set()


def test_no_vacuous_proof_and_oracle_crash() -> None:
    verify = mod("metacog_engine").adversarial_verify_artifact
    assert not verify("pass")["ok"]
    assert not verify("print(1)", reference_code="print(1)")["ok"]
    assert not verify("print(1)", reference_code="raise RuntimeError()", diff_inputs=["1"])["ok"]
    assert not verify("print(1)", diff_inputs=["1"])["verified"]
    r = verify("print(1)", reference_code="print(2)", diff_inputs=["edge"])
    assert not r["ok"] and r["counterexample"] == "edge"


@pytest.mark.skipif(not shutil.which("g++"), reason="compiler unavailable")
def test_cpp_sanitizer_and_oracle() -> None:
    verify = mod("metacog_engine").adversarial_verify_artifact
    src = "#include <iostream>\nint main(){int x;std::cin>>x;std::cout<<x+1;}"
    assert verify(src, "cpp", reference_code=src, diff_inputs=["1", "2"])["verified"]
    assert not verify(src, "cpp", reference_code="oops", diff_inputs=["1"])["ok"]
    assert not verify(src, "cpp", diff_inputs=["2147483647"])["ok"]


def test_adaptive_path_and_exact_artifact(monkeypatch: pytest.MonkeyPatch) -> None:
    m = mod("metacog_engine")
    assert m.assess_and_plan_thinking("What is a byte?")["tier"] == 0
    assert m.assess_and_plan_thinking("Prove termination.")["tier"] >= 2
    plan = m.assess_and_plan_thinking("Optimize the AHC014 C++ heuristic on a grid.")
    assert len(set(plan["strategies"])) >= 3
    prompts = []

    def call(prompt: str, *args: Any, **kw: Any) -> str:
        prompts.append(prompt)
        return chr(96) * 3 + "python\nprint(int(input())+1)\n" + chr(96) * 3

    monkeypatch.setattr(m, "_call_backend", call)
    r = m.dialectic_self_interrogate(
        "Implement integer successor",
        draft_code="print(0)",
        reference_code="print(int(input())+1)",
        diff_inputs=["4", "-1"],
    )
    assert r["verified"] and r["final_verification"]["verified"]
    assert "input()" in r["final_code"] and prompts and len(prompts) <= 3
    assert any("4" in line for line in prompts)
    assert not m.dialectic_self_interrogate("Implement integer successor", draft_code="print(1)")["verified"]


def test_replay_requires_authoritative_evidence(tmp_path: Path) -> None:
    f = tmp_path / "main.py"
    f.write_text("print(int(input())+1)")
    claims = [
        {"line": 1, "stdin": "4", "claim": "off by one", "expected": "invented"},
        {"line": 1, "stdin": "5", "claim": "bug"},
        {"line": 99, "stdin": "5", "claim": "wrong source"},
        {"line": 1, "stdin": "6", "claim": "untrusted", "expected": "6"},
    ]
    result = mod("evidence").replay(f, claims, {"4": "5", "5": "5"})
    assert [x["claim"] for x in result["confirmed"]] == ["bug"]
    assert len(result["rejected"]) == 3


def test_invalid_evaluator_results() -> None:
    parse = mod("evolve_engine")._parse_eval_output
    for rc, score in [(1, "8"), (0, "NaN"), (0, "Infinity"), (0, "true"), (0, '"garbage"')]:
        assert not parse('ORION_EVAL_JSON:{"valid":true,"score":' + score + "}", "", rc)["valid"]


def test_paired_gate_rejects_noisy_win_and_parity_change() -> None:
    compare = mod("evolve_engine").paired_gate
    a = {"case_scores": {"0": 1, "1": 2, "2": 3}, "parity": "a"}
    b = {"case_scores": {"0": 0, "1": 1, "2": 200}, "parity": "a"}
    assert not compare(a, b)["ok"]
    assert not compare(a, {"case_scores": {"1": 5}})["ok"]
    b["case_scores"] = {"2": 4, "1": 3, "0": 2}
    assert compare(a, b)["ok"]
    b["parity"] = "b"
    assert not compare(a, b)["ok"]


def test_runner_and_receipts(tmp_path: Path) -> None:
    f = tmp_path / "main.cpp"
    f.write_text("#include <bit>\nint main(){return std::countr_zero(1u);}")
    (tmp_path / "CMakeLists.txt").write_text("set(CMAKE_CXX_STANDARD 23)")
    assert "-std=c++23" in local_runner.cpp_flags(tmp_path, f)
    receipts.set_at_mode_session(tmp_path, True, "@intelligence")
    for gate in ("titan-check", "titan-mutate", "titan-fusion"):
        receipts.record_gate_receipt(tmp_path, gate, [f, tmp_path / "CMakeLists.txt"], True)
    assert receipts.run_stop_hook(tmp_path) == {"continue": True}
    f.write_text("int main(){return 1;}")
    assert "reason" in receipts.run_stop_hook(tmp_path)


def test_no_test_script_is_lost(tmp_path: Path) -> None:
    f = tmp_path / "test_main.py"
    f.write_text('if __name__=="__main__":\n    raise SystemExit(4)')
    plan = local_runner._plan_stack_commands(tmp_path, local_runner.detect_stacks(tmp_path))
    assert any(str(f) in args for _, _, _, args in plan)


def test_measured_coverage(tmp_path: Path) -> None:
    (tmp_path / "one.py").write_text("import two\ndef foo(): return two.bar()")
    (tmp_path / "two.py").write_text("def bar(): return 1")
    (tmp_path / "coverage.json").write_text(json.dumps({"files": {"one.py": {"summary": {"percent_covered": 42}}}}))
    context = mod("system_forge").repo_context(str(tmp_path), ["one.py"])
    assert "two" in context and "42" in context and "foo" in context


def test_evolution_promotion_and_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ev = mod("evolve_engine")
    evaluator = tmp_path / "measure.py"
    evaluator.write_text(
        "import json,sys\nx=int(open(sys.argv[1]).read().split('#')[-1])\n"
        "print(json.dumps(dict(valid=True,score=x,case_scores={str(i):i+x for i in range(4)},iterations=123)))"
    )
    cmd = f'{sys.executable} "{evaluator}" "{{src}}"'
    arc = ev.init_run(
        "local",
        "Timings",
        cmd,
        language="python",
        seed_code="print(1) #1",
        workdir=str(tmp_path),
        parity_cmd=f'{sys.executable} "{{src}}"',
        profile_cmd=f'{sys.executable} -c "print(14)"',
        islands=[{"name": "one", "strategy": "simple"}],
    )
    assert arc["best"]["score"] == 1 and "14" in arc["best"]["metrics"]["profile"]
    text = chr(96) * 3

    def propose(*args: Any, **kw: Any) -> str:
        assert "iterations" in args[0]
        return f"### [1] fixture/one\n{text}python\nprint(2) #3\n{text}"

    monkeypatch.setattr(ev, "_call_llm", propose)
    ev.step_evolution("local")
    assert ev.load_archive("local")["best"]["score"] == 1
    monkeypatch.setattr(ev, "_call_llm", lambda *a, **k: f"### [1] fixture/one\n{text}python\nprint(1) #2\n{text}")
    ev.step_evolution("local")
    assert ev.load_archive("local")["best"]["score"] == 2
    with pytest.raises(FileExistsError):
        ev.init_run("local", "Timings", cmd)
    assert ev.load_archive("local")["best"]["score"] == 2


def test_automatic_geometry_and_generation() -> None:
    e = mod("evidence")
    a, b = e.generated_cases({"kind": "rectangle", "count": 512, "seed": 1234})
    assert len(a) > 300 and set(b.values()) == {"0", "1"}
    assert b == e.generated_cases({"kind": "rectangle", "count": 512, "seed": 1234})[1]
    assert e.verify("input(); print(sum(map(int,input().split())))", fuzz={"kind": "array_sum", "count": 5})["verified"]
    assert not e.verify("print(0)", fuzz={"kind": "rectangle"})["verified"]


def test_registry_and_replay_filter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    m = mod("intelligence_mcp")
    assert set(m.DISPATCH) == {t["name"] for t in m.TOOLS}
    f = tmp_path / "test.py"
    f.write_text("print(1)")
    raw = "### [1] p/one\n" + json.dumps(
        {
            "claims": [
                {"line": 1, "stdin": "case", "claim": "bad output"},
                {"line": 1, "stdin": "ok", "claim": "invented"},
            ]
        }
    )
    monkeypatch.setattr(m, "_call_redteam_parallel", lambda jobs: [raw] * len(jobs))
    report = json.loads(
        m.tool_deep_debate_audit({"file_paths": [str(f)], "expected_outputs": {"case": "2", "ok": "1"}})
    )
    assert len(report["reproduced_failures"]) == 1 and report["rejected"] == 2
    assert "invented" not in str(report)
    vals = json.loads(mod("hyperion_engine").BANDIT_PATH.read_text())
    assert vals["models"]["p/one"]["reward_sum"] == 1


def test_quick_adaptation_and_strategy_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    mc = mod("metacog_engine")
    calls = []

    def simple(*args: Any, **kw: Any) -> str:
        calls.append(args)
        return "answer"

    monkeypatch.setattr(mc, "_call_backend", simple)
    assert mc.adaptive_solve("What is an array?")["model_calls"] == 1
    assert len(calls) == 1
    task = "Prove this lemma using formal math"
    old = mc.assess_and_plan_thinking(task)
    key = old["primary_domain"] + ":" + old["strategies"][-1]
    mc.record_discipline_lesson(old["primary_domain"], "", "", "" + key, True)
    assert mc.assess_and_plan_thinking(task)["strategies"][0] == old["strategies"][-1]
    assert mc.adaptive_solve(task)["model_calls"] == 3


def test_solver_protocol_must_match_execution() -> None:
    formal = mod("apex_v6_engine")
    for code in (
        "print('FORMAL_VERDICT: MAYBE')",
        "print('FORMAL_VERDICT: PROVED_UNSAT')",
        "print('FORMAL_VERDICT: PROVED_EXACT');raise ValueError()",
    ):
        assert formal.run_formal_script(code)["status"] != "PROVED"
    if formal.check_formal_libs()["z3"]:
        code = "import z3\ns=z3.Solver()\nx=z3.Int('x')\ns.add(x>x)\ns.check()\nprint('FORMAL_VERDICT: PROVED_UNSAT')"
        assert formal.run_formal_script(code)["status"] == "PROVED"
        assert formal.run_formal_script(code.replace("x>x", "x==x"))["status"] != "PROVED"
    assert mod("hyperion_engine").run_symbolic_probe("pass")["verdict"] == "INCONCLUSIVE"


def test_no_judge_can_promote_failed_code(monkeypatch: pytest.MonkeyPatch) -> None:
    m = mod("intelligence_mcp")
    tick = chr(96) * 3
    replies = [f"{tick}python\nvalue={x}\n{tick}" for x in (1, 2)]
    monkeypatch.setattr(m, "_call_redteam_parallel", lambda *args, **kw: replies)
    monkeypatch.setattr(m, "_call_redteam", lambda *args, **kw: "value=99")
    out = m.tool_best_of_n_tournament(
        {"task": "Write code", "num_candidates": 2, "test_code": "from candidate import value\nassert value==1"}
    )
    assert "value=1" in out and "value=99" not in out
    assert "No candidate passed" in m.tool_best_of_n_tournament(
        {"task": "Write code", "num_candidates": 2, "test_code": "assert False"}
    )


def test_git_watches_staged_untracked_and_deleted(tmp_path: Path) -> None:
    import subprocess

    if not shutil.which("git"):
        pytest.skip("git required")

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    old = tmp_path / "untouched.py"
    changed = tmp_path / "main file.cpp"
    gone = tmp_path / "deleted.rs"
    for f in (old, changed, gone):
        f.write_text("1")
    git("add", ".")
    git("-c", "user.email=test@example.invalid", "-c", "user.name=test", "commit", "-m", "fixture")
    gone.unlink()
    changed.write_text("2")
    git("add", changed.name)
    extra = tmp_path / "new.ts"
    extra.write_text("new")
    assert set(receipts.watched_sources(tmp_path)) == {gone, changed, extra}
    receipts.set_at_mode_session(tmp_path, True, "@intelligence")
    for g in ("titan-check", "titan-mutate", "titan-critic"):
        receipts.record_gate_receipt(tmp_path, g, [gone, changed, extra], True)
    assert "titan-fusion" in receipts.run_stop_hook(tmp_path)["reason"]
    receipts.record_gate_receipt(tmp_path, "titan-fusion", [gone, changed, extra], True)
    assert receipts.run_stop_hook(tmp_path) == {"continue": True}
    extra.write_text("edit")
    assert "reason" in receipts.run_stop_hook(tmp_path)


def test_multifile_no_partial_publish(tmp_path: Path) -> None:
    forge = mod("system_forge")
    src = tmp_path / "one.py"
    src.write_text("a=0\n")
    patch = "<<<FILE: one.py>>>\na=2\n<<<END_FILE>>>\n<<<FILE: two.py>>>\nb=3\n<<<END_FILE>>>"
    for cmd in ("false", "echo changed >one.py"):
        assert not forge.transactional_apply_and_verify(str(tmp_path), patch, cmd)["committed"]
        assert src.read_text() == "a=0\n" and not (tmp_path / "two.py").exists()
    assert not forge.transactional_apply_and_verify(str(tmp_path), patch.replace("one.py", "../one.py"), "true")[
        "committed"
    ]


def test_guard_against_identical_v6_wall_time_noise() -> None:
    compare = mod("evolve_engine").paired_gate
    base = {"case_scores": dict(enumerate([3894, 3862, 3865, 3575]))}
    rerun = {"case_scores": dict(enumerate([3897, 3874, 3833, 3633]))}
    assert not compare(base, rerun)["ok"]
    gain = {"case_scores": dict(enumerate([3900, 3900, 3900, 3900]))}
    assert compare(base, gain)["ok"]
    assert not compare({**base, "artifact_sha256": "x"}, {**gain, "artifact_sha256": "x"})["ok"]


def test_no_oracle_probe_is_advisory(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = mod("metacog_engine")
    outputs = iter([json.dumps({"examples": [{"stdin": "4", "stdout": "5"}]}), "~~~python\nprint(int(input())+1)\n~~~"])
    monkeypatch.setattr(engine, "_call_backend", lambda *a, **kw: next(outputs).replace("~~~", chr(96) * 3))
    result = engine.adaptive_solve("Implement a successor reading stdin", kind="code", max_rounds=2)
    assert not result["verified"]
    assert result["final_verification"]["suggested_cases_passed"] == 1
    assert result["model_calls"] == 2


def test_parallel_prompt_roles_do_not_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    import concurrent.futures

    red = mod("redteam_mcp")
    red.MODE_MODELS_FILE.write_text(json.dumps({"intelligence": ["p::a", "q::b"]}))

    def echo(*args: Any, **kwargs: Any) -> str:
        return str(kwargs["system_prompt"]) + " " + str(args[1])

    monkeypatch.setattr(red, "call_model", echo)

    def panel(i: int) -> str:
        return str(mod("runtime").panel("question", "intelligence", 1, f"role{i}", slot_offset=i % 2))

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        contents = list(pool.map(panel, range(12)))
    assert all(line.endswith(f"role{i} " + ("b" if i % 2 else "a")) for i, line in enumerate(contents))


def test_auto_multislot_preserves_explicit_mode() -> None:
    cfg = {"intelligence": {"active_10": ["p::a", "p::b", "p::c", "p::d"]}, "titan": ["p::fast"]}
    m = mod("intelligence_mcp")
    m.MODE_MODELS_PATH.write_text(json.dumps(cfg))
    for name in ("apex_v6_engine", "evolve_engine", "hyperion_engine", "intelligence_mcp"):
        resolve = m._resolve_tier_mode if name == "intelligence_mcp" else mod(name)._resolve_mode
        assert resolve("auto", "scout", 1) == "titan"
        assert resolve("auto", "scout", 2) == "intelligence"
        assert resolve("auto", "scout", 10) == "intelligence"
        assert resolve("titan", "scout", 4) == "titan"
        assert resolve("auto", "commander", 1) == "intelligence"


def test_high_confidence_oracles_cannot_be_overridden() -> None:
    m = mod("intelligence_mcp")
    with pytest.raises(ValueError, match="Conflicting"):
        m.tool_deep_debate_audit(
            {
                "file_paths": [__file__],
                "fuzz": {"kind": "array_sum", "count": 1},
                "expected_outputs": {"1\n-20\n": "wrong"},
            }
        )


def test_truncated_retry_is_bounded_even_with_small_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    red = mod("redteam_mcp")
    red.MODE_MODELS_FILE.write_text(json.dumps({"intelligence": ["p::one"]}))
    budgets = []

    def truncated(*args: Any, **kwargs: Any) -> str:
        budgets.append(kwargs["max_tokens"])
        raise RuntimeError("truncated_thinking")

    monkeypatch.setattr(red, "call_model", truncated)
    red.run_redteam_panel("Check", max_tokens=512)
    assert budgets == [512, 1024]


def test_tex_requires_suite_to_reject_a_broken_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    ap = mod("apex_v6_engine")
    monkeypatch.setenv("ORION_FIXTURE_SECRET", "private")
    cases = [
        {"id": "empty", "code": "print('TEX_PASS')"},
        {
            "id": "real",
            "code": "import candidate, os\nassert 'ORION_FIXTURE_SECRET' not in os.environ\nassert candidate.x==3\nprint('TEX_PASS')",
        },
    ]
    result = ap.run_tex_matrix([{"id": "a", "code": "x=3"}, {"id": "b", "code": "x=0"}], cases)
    assert result["tests"][0]["passes"] == 0 and result["tests"][0]["kind"] == "failed_control"
    assert result["tests"][1]["passes"] == 1
    scores = {row["id"]: row["weighted_score"] for row in result["candidates"]}
    assert scores == {"a": 100.0, "b": 0.0}


def test_fusion_limits_apply_to_actual_payload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    modes = tmp_path / "mode_models.json"
    modes.write_text(
        json.dumps(
            {
                "intelligence": {
                    "active_10": ["groq::a", "groq::b", "groq::c"],
                    "limits": {"a": {"max_input_bytes": 3}, "b": {"context_length": 4100}},
                }
            }
        )
    )
    monkeypatch.setattr(fusion, "MODE_MODELS_PATH", modes)
    monkeypatch.setattr(fusion, "_resolve_provider_key", lambda *args: "fixture")
    pool = fusion._configured_candidates({})[0]
    assert len(pool) == 3
    monkeypatch.setattr(fusion, "_post_chat_single", lambda *_a, **_kw: "ok")
    for row in pool:
        if row.model != "c":
            with pytest.raises(RuntimeError):
                fusion._post_chat_with_failover([row], "sys", "123456789ab", max_tokens=4096)
        else:
            assert fusion._post_chat_with_failover([row], "sys", "123456789ab", max_tokens=4096)[1] == "ok"


def test_verifier_argument_boundaries(tmp_path: Path) -> None:
    ev = mod("evolve_engine")
    src = tmp_path / "my file $1.cpp"
    binary = tmp_path / "out file"
    assert ev._render('tool --name="{src}" "{bin}"', binary, src) == ["tool", "--name=" + str(src), str(binary)]
    assert ev._render('python -c "a=1; print(a)"', binary, src) == ["python", "-c", "a=1; print(a)"]
    with pytest.raises(ValueError):
        ev._render("false | true", binary, src)


@pytest.mark.skipif(not shutil.which("g++"), reason="compiler unavailable")
def test_cpp_suite_uses_executable_not_pass_marker() -> None:
    ap = mod("apex_v6_engine")
    case = "import subprocess,sys\np=subprocess.run([sys.argv[1]],capture_output=True)\nassert p.returncode==0 and p.stdout==b'42'\nprint('TEX_PASS')"
    result = ap.run_tex_matrix(
        [{"id": "a", "code": "#include <iostream>\nint main(){std::cout<<42;}"}],
        [{"id": "dummy", "code": "print('TEX_PASS')"}, {"id": "check", "code": case}],
        language="cpp",
    )
    assert result["matrix"] == [[0], [1]]


def test_offsets_do_not_prefer_standby_over_eligible_active() -> None:
    red = mod("redteam_mcp")
    red.MODE_MODELS_FILE.write_text(
        json.dumps({"intelligence": {"active_10": ["p::one", "groq::two"], "standby": ["q::reserve"]}})
    )
    _, active, reserve = red.get_mode_pools("intelligence", 1, domain="cpp", payload_bytes=30000, offset=1)
    assert active == [("p", "one")] and reserve == [("q", "reserve")]


def test_blind_comparison_counts_and_rejects_missing_answers() -> None:
    compare = mod("evidence").compare
    cases = {"1": "2", "2": "3", "3": "4", "4": "5"}
    primary = {"code": "n=int(input()); print(n+1 if n%2 else 0)"}
    report = compare(primary, cases, {"prior": {"outputs": {"1": "2", "2": "3", "3": "0", "4": "0"}}})
    assert report["comparisons"]["prior"] == {"wins": 1, "losses": 1, "both_pass": 1, "both_fail": 1}
    assert not report["verified"] and report["candidate"]["passed"] == 2
    assert report["suite_sha256"] == compare(primary, dict(reversed(list(cases.items()))))["suite_sha256"]
    with pytest.raises(ValueError):
        compare(primary, cases, {"missing": {"outputs": {"1": "2"}}})
    broken = compare(primary, cases, {"broken": {"code": "("}})
    assert broken["comparisons"]["broken"] == {"status": "inconclusive"}


def test_blind_check_is_not_a_repair_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = mod("metacog_engine")
    prompts = []

    def get(prompt: str, *args: Any, **kwargs: Any) -> str:
        prompts.append(prompt)
        return "~~~python\nprint(2)\n~~~".replace("~~~", chr(96) * 3)

    monkeypatch.setattr(engine, "_call_backend", get)
    result = engine.adaptive_solve(
        "Implement a successor",
        kind="code",
        expected_outputs={"1": "2"},
        holdout_outputs={"99372311": "99372312"},
        challengers={"old": {"outputs": {"99372311": "99372312"}}},
    )
    assert result["status"] == "failed_holdout" and not result["verified"]
    assert result["holdout"]["comparisons"]["old"]["losses"] == 1
    assert len(prompts) == 1 and "99372311" not in str(prompts) and "99372312" not in str(prompts)
    assert "99372312" not in json.dumps(result["holdout"])
    with pytest.raises(ValueError, match="disjoint"):
        engine.adaptive_solve("Implement", expected_outputs={"1": "2"}, holdout_outputs={"1": "2"})
    assert len(prompts) == 1


def test_complex_analysis_uses_independent_parallel_slots(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = mod("metacog_engine")
    barrier = threading.Barrier(2, timeout=1.5)

    def get(prompt: str, *args: Any, **kwargs: Any) -> str:
        slot = kwargs["slot_offset"]
        if slot < 2:
            assert "fixture-" not in prompt
            barrier.wait()
            return f"fixture-{slot}"
        assert "fixture-0" in prompt and "fixture-1" in prompt
        return "synthesis"

    monkeypatch.setattr(engine, "_call_backend", get)
    r = engine.adaptive_solve("Compare algorithms and prove bounds")
    assert r["answer"] == "synthesis" and r["model_calls"] == 3


def test_hard_code_uses_parallel_designs_then_counterexample_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = mod("metacog_engine")
    barrier = threading.Barrier(2, timeout=1.5)

    def get(prompt: str, *args: Any, **kwargs: Any) -> str:
        slot = kwargs["slot_offset"]
        if slot < 2:
            barrier.wait()
            return f"~~~python\nprint({slot})\n~~~".replace("~~~", chr(96) * 3)
        assert "counterexample" in prompt and "42" in prompt
        return "~~~python\nprint(int(input())+1)\n~~~".replace("~~~", chr(96) * 3)

    monkeypatch.setattr(engine, "_call_backend", get)
    r = engine.adaptive_solve(
        "Implement and prove correctness of integer successor",
        expected_outputs={"42": "43"},
        holdout_outputs={"100": "101"},
    )
    assert r["verified"] and r["model_calls"] == 3
    assert r["holdout"]["candidate"]["sha256"] == r["final_verification"]["sha256"]


@pytest.mark.skipif(not shutil.which("g++"), reason="compiler unavailable")
def test_portable_cpp_oracle_and_wrong_answer() -> None:
    verify = mod("metacog_engine").adversarial_verify_artifact
    source = "#include <iostream>\nint main(){int x;std::cin>>x;std::cout<<x+1;}"
    valid = verify(source, "cpp", expected_outputs={"1": "2"}, sanitize=False)
    assert valid["verified"], valid
    invalid = verify(source, "cpp", expected_outputs={"1": "99"}, sanitize=False)
    assert not invalid["verified"], invalid


def test_bounded_local_tool_handles_spaces_and_invalid_commands(tmp_path: Path) -> None:
    runner = mod("commands")
    output = runner.run([sys.executable, "-c", "import sys;print(sys.argv[1])", "one & two"],
                        cwd=tmp_path, text=True, capture_output=True, timeout=10)
    assert output.returncode == 0 and output.stdout.strip() == "one & two"
    with pytest.raises(ValueError):
        runner.run([sys.executable], timeout=float("inf"))
    with pytest.raises(FileNotFoundError):
        runner.run([str(tmp_path / "missing binary")])
    with pytest.raises(ValueError):
        runner.arguments("first && second")
