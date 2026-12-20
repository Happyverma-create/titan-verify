"""Local regression checks for the native, search and evidence pipelines."""

from __future__ import annotations

import importlib
import itertools
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "antigravity_ui"))


def module(short: str) -> Any:
    return importlib.import_module("orion_" + short)


@pytest.fixture(autouse=True)
def private_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    eng = module("metacog_engine")
    monkeypatch.setattr(eng, "TITAN_DIR", tmp_path)
    monkeypatch.setattr(eng, "DISCIPLINE_PATH", tmp_path / "discipline.json")


native = pytest.mark.skipif(
    not ((shutil.which("g++") or shutil.which("clang++")) and shutil.which("rustc")),
    reason="C++20 and Rust needed for native cross-checks",
)


@native
@pytest.mark.parametrize(
    ("kind", "stdin", "expected"),
    [
        ("lis_length", "5\n1 1 2 -1 3\n", "3"),
        ("lis_length", "0\n\n", "0"),
        ("knapsack01", "3 4\n2 6\n2 6\n4 9\n", "12"),
        ("knapsack01", "2 0\n0 7\n0 -1\n", "7"),
        ("shortest_paths", "5 4 1\n1 2 99\n1 2 0\n2 3 8\n3 1 5\n", "-1 0 0 8 -1"),
        ("shortest_paths", "3 2 0\n0 1 1000000000\n1 2 1000000000\n", "0 1000000000 2000000000"),
        ("matching", "2 2 4\n0 0\n0 1\n1 0\n1 0\n", "2"),
        ("matching", "1 1 0\n", "0"),
        ("range_add_sum", "3 4\n0 0 3 4\n1 0 3\n0 1 2 -5\n1 1 2\n", "12\n-1"),
    ],
)
def test_exact(kind: str, stdin: str, expected: str) -> None:
    got = module("challenge").answers(kind, [stdin])
    assert got[stdin] == expected


@pytest.mark.parametrize(
    ("kind", "stdin"),
    [
        ("lis_length", "1 4 9"),
        ("lis_length", "0x1 0"),
        ("lis_length", "-1"),
        ("knapsack01", "1 2 -1 3"),
        ("shortest_paths", "2 1 0 0 2 4"),
        ("shortest_paths", "2 1 0 0 1 -4"),
        ("matching", "1 1 1 0 -1"),
        ("range_add_sum", "5 1 1 0 6"),
        ("range_add_sum", "1 1 0 0 1 4"),
    ],
)
def test_validation(kind: str, stdin: str) -> None:
    with pytest.raises(ValueError):
        module("challenge").answers(kind, [stdin])


@native
def test_suites_replay() -> None:
    ch = module("challenge")
    for kind in ch.CONTRACTS:
        spec = {"kind": kind, "seed": -7, "count": 8, "holdout_count": 9}
        train, blind, meta = ch.suite(spec)
        assert (train, blind, meta) == ch.suite(spec)
        assert len(train) == 8 and len(blind) == 9 and not set(train).intersection(blind)
        assert len(meta["sha256"]) == 64
        assert len(meta["engines"]) == 2
        assert not set(tuple(x.split()) for x in train).intersection(tuple(x.split()) for x in blind)


@native
def test_plan_constraints() -> None:
    solve = module("challenge").solve_constraints
    weights = {"early": 8, "accurate": 13, "cache": -2}
    clauses = [["!early", "!accurate"], ["!accurate", "cache"]]
    plan = solve(weights, clauses)
    assert plan["selected"] == ["accurate", "cache"] and plan["objective"] == 11
    assert solve({"x": 3}, [["x"], ["!x"]])["status"] == "infeasible"
    assert solve({"x": 3, "y": 3}, [["!x", "!y"]])["selected"] == ["x"]
    with pytest.raises(ValueError):
        solve({"x": 1}, [["!bad"]])


@native
def test_exhaustive_subset_cross_check() -> None:
    solve = module("challenge").solve_constraints
    clauses = [["a", "b"], ["!a", "c"], ["!c", "!b"]]
    for ws in itertools.product([-2, 0, 5], repeat=3):
        result = solve(dict(zip("abc", ws, strict=True)), clauses)
        possible = [
            (sum(x * w for x, w in zip((a, b, c), ws, strict=True)), -(a + 2 * b + 4 * c))
            for a, b, c in itertools.product(range(2), repeat=3)
            if (a or b) and (not a or c) and not (c and b)
        ]
        assert (result["objective"], -result["mask"]) == max(possible)


def test_refuse_split_brain(monkeypatch: pytest.MonkeyPatch) -> None:
    ch = module("challenge")
    monkeypatch.setattr(ch, "_run_pair", lambda *a: (["3"], ["4"]))
    with pytest.raises(ArithmeticError):
        ch.answers("lis_length", ["2 1 2"])


def test_two_step_repair() -> None:
    rep = module("repair")
    code = "a,b=map(int,input().split())\nprint(min(a,b),a-b)"
    tests = {"2 3": "3 5", "-5 2": "2 -3", "0 0": "0 0", "3 3": "3 6", "5 0": "5 5"}
    single = rep.repair(code, tests, 12, max_depth=1)
    assert not single["verified"]
    result = rep.repair(code, tests, 12)
    assert result["verified"] and len(result["edits"]) == 2
    assert result["tested"] <= 12 and result["model_calls"] == 0
    assert result["baseline_passed"] == 1
    assert "max" in result["final_code"] and "+" in result["final_code"]
    assert rep.repair(result["final_code"], tests, 12)["tested"] == 0


def test_fail_closed_and_isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = module("metacog_engine")
    monkeypatch.setattr(eng, "_call_backend", lambda *a, **k: pytest.fail("contacted provider"))
    out = eng.adaptive_solve(
        "Implement increment",
        draft_code="print(int(input())-1)",
        local_only=True,
        expected_outputs={"0": "1", "2": "3"},
        holdout_outputs={"9": "999"},
        repair_budget=4,
    )
    assert out["status"] == "failed_holdout" and not out["verified"]
    assert out["model_calls"] == 0 and out["search_verified"]
    assert "999" not in out["final_code"]
    with pytest.raises(ValueError, match="disjoint"):
        eng.adaptive_solve(
            "Solve", draft_code="print(1)", local_only=True, expected_outputs={"a": "1"}, holdout_outputs={"a": "1"}
        )
    result = eng.adaptive_solve(
        "Write code", draft_code="print(1)", local_only=True, expected_outputs={"x": "2"}, repair_budget=3
    )
    assert not result["verified"] and result["model_calls"] == 0
    with pytest.raises(ValueError):
        eng.adaptive_solve("Write code", kind="code", local_only=True)
    with pytest.raises(ValueError):
        module("repair").repair("print(1)", {}, 4)


def test_source_trace_and_conflict() -> None:
    research = module("research")
    sources = {
        "notes": "# Revision A\nThe solver uses 42 threads.\nUnrelated details.",
        "review": "The solver uses 16 threads.\nThe solver uses 16 threads.",
    }
    r = research.retrieve("How many threads does the solver use?", sources)
    assert len(r["evidence"]) == 2 and r["conflicts"]
    for hit in r["evidence"]:
        assert hit["quote"] == sources[hit["source"]].splitlines()[hit["line"] - 1]
    assert research.audit("Found [E1] and [E99]", r)["unknown"] == ["E99"]
    assert not research.retrieve("unobtainium", sources)["evidence"]


def test_local_analysis_and_simulated_citation(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = module("metacog_engine")
    prompts = []

    def fake(prompt: str, *a: Any, **k: Any) -> str:
        prompts.append(prompt)
        return "Concurrency [E1] and [E42]"

    monkeypatch.setattr(eng, "_call_backend", fake)
    args = {"sources": {"bench": "Concurrency is 16."}, "kind": "analysis"}
    local = eng.adaptive_solve("Concurrency?", local_only=True, **args)
    assert not prompts and local["research"]["evidence"] and not local["verified"]
    result = eng.adaptive_solve("Concurrency?", local_only=False, **args)
    assert "[E1]" in prompts[0] and "Concurrency is 16." in prompts[0]
    assert result["citations"]["unknown"] == ["E42"] and not result["verified"]


@native
def test_mcp_tools() -> None:
    server = module("intelligence_mcp")
    assert {"challenge_cases", "solve_constraints", "repair_program", "research_evidence"} <= set(server.DISPATCH)
    out = json.loads(
        server.invoke(
            "adaptive_solve",
            {
                "task": "Return strict LIS length",
                "background": False,
                "local_only": True,
                "challenge": {"kind": "lis_length", "count": 6, "holdout_count": 8},
                "draft_code": "import bisect\ninput()\nt=[]\nfor v in map(int,input().split()):\n i=bisect.bisect_right(t,v)\n t[i:i+1]=[v]\nprint(len(t))",
            },
        )
    )
    assert out["verified"] and out["holdout"]["candidate"]["passed"] == 8
    assert out["model_calls"] == 0 and out["repair"]["tested"] > 0
    assert "bisect_left" in out["final_code"]


def test_synthesis_with_frozen_holdout() -> None:
    synth = module("synthesis").synthesize
    examples = {f"{a} {b}": str(abs(a - b)) for a, b in [(2, 1), (4, 9), (0, 0), (-9, 2), (2, 7)]}
    got = synth(examples, holdout_outputs={"20 -10": "30", "-5 -7": "2"})
    assert got["verified"] and got["model_calls"] == 0
    assert got["holdout"]["candidate"]["passed"] == 2
    assert got["considered"] > got["unique"]
    fail = synth(examples, holdout_outputs={"20 -10": "31"})
    assert not fail["verified"] and fail["final_code"] == got["final_code"]
    with pytest.raises(ValueError):
        synth(examples, holdout_outputs={"2 01": "1"})
    with pytest.raises(ValueError):
        synth({"1": "1", "1 2": "2"})


def test_ambiguous_synthesis_and_bounds() -> None:
    synth = module("synthesis").synthesize
    got = synth({"1 1": "1", "2 2": "2"}, max_cost=3)
    assert got["disagreement"] and got["alternatives"]
    assert not synth({"2": "713", "3": "1024"}, max_cost=1)["verified"]
    with pytest.raises(ValueError):
        synth({"x": "4"})


def test_must_replay_harness_after_edit() -> None:
    result = module("metacog_engine").adaptive_solve(
        "Implement",
        draft_code="print(int(input())-1)",
        expected_outputs={"1": "2"},
        test_harness="raise ValueError('must fail')",
        repair_budget=4,
    )
    assert not result["verified"] and result["model_calls"] == 0
    assert result["repair"]["status"] == "rejected_by_full_checks"


@native
def test_challenge_alias_and_limits() -> None:
    solve = module("metacog_engine").adaptive_solve
    with pytest.raises(ValueError, match="disjoint"):
        solve(
            "Implement", draft_code="print(0)", challenge={"kind": "lis_length"}, holdout_outputs={"04 01 1 1 1": "1"}
        )
    for bad in (True, -1, 129, 0):
        with pytest.raises(ValueError):
            module("challenge").suite({"kind": "knapsack01", "count": bad})
    with pytest.raises(ValueError):
        module("challenge").answers("lis_length", ["0", "00"])


def test_source_checks() -> None:
    research = module("research")
    output = research.retrieve("Cache", {"a": "Cache enabled", "b": "Cache disabled"})
    assert output["conflicts"][0]["reason"] == "polarity"
    flags = research.audit("Cache is 128 MB [E1]", output)
    assert flags["unmatched_numbers"][0]["numbers"] == ["128"]
    with pytest.raises(ValueError):
        research.retrieve("cache", {"a": "x" * 2001})


def test_default_local_does_not_call_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = module("metacog_engine")
    monkeypatch.setattr(engine, "_call_backend", lambda *a, **k: pytest.fail("egress"))
    assert engine.adaptive_solve("query", sources={"doc": "query"})["model_calls"] == 0
    result = engine.adaptive_solve("Implement", draft_code="print(8)", expected_outputs={"a": "2"}, repair_budget=4)
    assert not result["verified"] and result["model_calls"] == 0
    with pytest.raises(ValueError):
        engine.adaptive_solve("Implement", local_only="false")


def test_research_selector_rejects_phantom_citations(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = module("metacog_engine")

    def answer(prompt: str, *a: Any, **kwargs: Any) -> str:
        if kwargs["slot_offset"] == 0:
            return "Cache is 32 MB [E1]"
        return "Cache is 900 MB [E42]"

    monkeypatch.setattr(eng, "_call_backend", answer)
    result = eng.adaptive_solve(
        "Cache?", kind="analysis", local_only=False, sources={"a": "Cache is 32 MB", "b": "Cache is 64 MB"}
    )
    assert result["model_calls"] == 3 and result["answer"] == "Cache is 32 MB [E1]"
    assert not result["verified"] and result["research"]["conflicts"]


def test_synthesis_dispatch_and_caps() -> None:
    eng = module("metacog_engine")
    with pytest.raises(ValueError):
        eng.adaptive_solve("sum", synthesis={}, draft_code="pass", expected_outputs={"5": "1"})
    data = {"8 2": "10", "4 9": "13", "-5 3": "-2"}
    out = eng.adaptive_solve("sum", synthesis={}, expected_outputs=data, holdout_outputs={"100 1": "101"})
    assert out["verified"] and out["model_calls"] == 0
    assert module("synthesis").synthesize({"5": "10324"}, state_budget=16)["considered"] <= 16


@native
def test_extreme_native_cases() -> None:
    ch = module("challenge")
    for k, stdin, result in [
        ("range_add_sum", "256 256\n" + "0 0 256 1000000000\n" * 255 + "1 0 256\n", str(256 * 255 * 10**9)),
        ("knapsack01", "18 512\n" + "0 1000000000\n" * 18, str(18 * 10**9)),
        ("lis_length", "256\n" + " ".join(map(str, range(256))), "256"),
        ("matching", "32 32 256\n" + "".join(f"{i} {i}\n" for i in range(32)) * 8, "32"),
        (
            "shortest_paths",
            "64 63 0\n" + "".join(f"{i} {i + 1} 1000000000\n" for i in range(63)),
            " ".join(str(i * 10**9) for i in range(64)),
        ),
    ]:
        assert ch.answers(k, [stdin])[stdin] == result
    w = {f"v{i}": 10**9 for i in range(20)}
    assert ch.solve_constraints(w, [["!v0", "!v19"]])["objective"] == 19 * 10**9


def test_malformed_program_and_deadline() -> None:
    r = module("repair")
    with pytest.raises(SyntaxError):
        r.repair("if 123", {"0": "2"})
    timeout = r.repair("while True: pass", {"1": "2"}, timeout=0.06)
    assert not timeout["verified"]
    assert not r.repair("raise RuntimeError()", {"a": "2"}, budget=0)["verified"]


@native
def test_explicit_challenge_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = module("metacog_engine")
    monkeypatch.setattr(eng, "_call_backend", lambda *a, **k: pytest.fail("called a provider"))
    with pytest.raises(ValueError, match="Conflicting"):
        eng.adaptive_solve(
            "Implement", draft_code="print(1)", challenge={"kind": "lis_length"}, expected_outputs={"0\n\n": "1"}
        )
    with pytest.raises(ValueError):
        eng.adaptive_solve(
            "Implement",
            draft_code="print(1)",
            challenge={"kind": "lis_length", "holdout_count": 3},
            holdout_outputs={"1 7": "1"},
        )


def test_automatic_draft_edit_precedes_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = module("metacog_engine")
    monkeypatch.setattr(eng, "_call_backend", lambda *a, **k: pytest.fail("paid attempt after local success"))
    result = eng.adaptive_solve(
        "Implement increment",
        draft_code="print(int(input())-1)",
        expected_outputs={"0": "1", "-19": "-18"},
        holdout_outputs={"999": "1000"},
    )
    assert result["verified"] and result["model_calls"] == 0
    assert result["repair"]["status"] == "repaired"
    assert result["final_verification"]["sha256"] == result["holdout"]["candidate"]["sha256"]


def test_simulated_generated_repair(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = module("metacog_engine")
    prompts = []

    def fake(prompt: str, *a: Any, **kwargs: Any) -> str:
        prompts.append(prompt)
        return "~~~python\nprint(int(input())-1)\n~~~".replace("~~~", chr(96) * 3)

    monkeypatch.setattr(eng, "_call_backend", fake)
    result = eng.adaptive_solve(
        "Implement increment",
        expected_outputs={"1": "2", "9": "10"},
        holdout_outputs={"446678": "446679"},
        local_only=False,
        repair_budget=6,
        max_rounds=1,
    )
    assert result["verified"] and result["model_calls"] == 1
    assert "446678" not in str(prompts) and result["repair"]["status"] == "repaired"


def test_synthesis_input_domain_edges() -> None:
    read = module("synthesis")._examples
    points = {str(i): str(2 * i) for i in range(64)}
    assert len(read(points)) == 64
    assert read({"1 2 3 4": "10"}) == {(1, 2, 3, 4): 10}
    for invalid in ({**points, "64": "128"}, {"1 2 3 4 5": "15"}, {"0": "00"}, {"1": "1", "01": "2"}, {"": "1"}):
        with pytest.raises(ValueError):
            read(invalid)


def test_synthesis_commutative_layer() -> None:
    syn = module("synthesis")
    atom = syn.Formula
    layers: list[list[Any]] = [[], [atom("a", (2,)), atom("b", (3,))], [], []]
    # Even a single point must suffice to infer the variable arity.
    seeds = list(syn._generate(1, layers, [(2, 3)]))
    assert [v.values for v in seeds[:2]] == [(2,), (3,)]
    # A generator may be consumed into its own output layer. Never use that
    # partial result or a negative index to form a larger expression.
    layers[3] = [atom("snapshot", (12,))]
    layer = list(syn._generate(3, layers, [(2, 3)]))
    assert all("snapshot" not in v.text for v in layer)
    additions = [t.text for t in layer if " + " in t.text]
    assert sorted(additions) == ["(a + a)", "(a + b)", "(b + b)"]
    assert {t.values for t in layer if " - " in t.text} == {(0,), (1,), (-1,)}
    layers[1] = [atom("a", (10**9,))]
    assert all(abs(term.values[0]) < 10**18 for term in syn._generate(3, layers, [(1,)]))


def test_synthesis_cost_and_order() -> None:
    syn = module("synthesis")
    assert syn.synthesize({"3": "4"}, max_cost=1)["status"] == "no_fit"
    points = {"-3": "9", "5": "25", "4": "16"}
    result = syn.synthesize(points, max_cost=3)
    assert result["verified"] and result["cost"] == 3
    assert result["formula"] == "(x[0] * x[0])"
    with pytest.raises(ValueError):
        syn.synthesize(points, holdout_outputs={"3 4": "12"})
