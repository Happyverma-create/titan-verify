"""Network-free tests for inference accounting, evidence quality and adaptive search."""

from __future__ import annotations

import concurrent.futures
import importlib
import json
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "antigravity_ui"))


def mod(name: str) -> Any:
    return importlib.import_module("orion_" + name)


@pytest.fixture(autouse=True)
def private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("redteam_mcp", "metacog_engine", "intelligence_mcp"):
        m = mod(name)
        for attr in ("MODE_MODELS_PATH", "DISCIPLINE_PATH", "MODE_MODELS_FILE", "HEALTH_FILE", "DISCOVERED_FILE"):
            if hasattr(m, attr):
                monkeypatch.setattr(m, attr, tmp_path / getattr(m, attr).name)
        monkeypatch.setattr(m, "TITAN_DIR", tmp_path)
    red = mod("redteam_mcp")
    red.MODE_MODELS_FILE.write_text(json.dumps({"intelligence": {"active_10": ["f::a", "f::b", "f::c"]}}))
    monkeypatch.setattr(red, "_HEALTH", {"blocked_models": {}, "blocked_providers": {}, "cooldown_models": {}})
    monkeypatch.setattr(
        red, "load_providers", lambda: {"f": {"style": "openai", "chat_url": "local", "api_key": "fake"}}
    )
    monkeypatch.setattr(red, "_HTTP", object())


def solve(*a: Any, **kw: Any) -> dict[str, Any]:
    return dict(mod("metacog_engine").adaptive_solve(*a, **kw))


def test_atomic_reservation() -> None:
    b = mod("budget")
    ledger = b.Ledger("balanced", {"max_requests": 3, "max_output_tokens": 900, "max_prompt_bytes": 600})

    def take(_: int) -> int:
        try:
            return int(ledger.reserve("f/a", 200, 300).cap)
        except b.Denied:
            return 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        assert sum(pool.map(take, range(30))) == 900
    s = ledger.snapshot()
    assert s["requests"] == 3 and s["prompt_bytes"] == 600 and s["output_reserved"] == 900
    assert s["usage_missing"] == 3 and s["reported_cost_usd"] is None


@pytest.mark.parametrize(
    "limits",
    [
        {"max_requests": True},
        {"max_requests": -1},
        {"max_output_tokens": -3},
        {"max_prompt_bytes": 1.2},
        {"max_estimated_usd": 0.1},
        {"max_estimated_usd": float("nan"), "rates": {"*": [1, 2]}},
        {"rates": {"x": [-1, 2]}},
        {"rates": {"x": [1]}},
        {"rates": {"*": [1, float("inf")]}},
        {"max_toknes": 3},
        {"max_context_bytes": 1},
    ],
)
def test_limits_validate(limits: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        solve("question", limits=limits)


@pytest.mark.parametrize(
    ("data", "usage"),
    [
        ({"prompt_tokens": 120, "completion_tokens": 31}, (120, 31)),
        (
            {"input_tokens": 8, "output_tokens": 9, "cache_creation_input_tokens": 10, "cache_read_input_tokens": 12},
            (30, 9),
        ),
        ({"tokens": {"input_tokens": 14, "output_tokens": 2}}, (14, 2)),
        ({"billed_units": {"input_tokens": 40, "output_tokens": 0}}, (40, 0)),
        ({"input_tokens": False, "output_tokens": 4}, None),
        ({"prompt_tokens": 40}, None),
        ({"prompt_tokens": -1, "completion_tokens": 1}, None),
        ({}, None),
    ],
)
def test_usage_formats(data: dict[str, Any], usage: tuple[int, int] | None) -> None:
    assert mod("budget").counts(data) == usage


def test_retry_charged_and_missing_price_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    red = mod("redteam_mcp")
    caps = []

    def fail(*a: Any, **k: Any) -> str:
        caps.append(k["max_tokens"])
        raise RuntimeError("truncated_thinking")

    monkeypatch.setattr(red, "call_model", fail)
    result = solve("hello", limits={"max_requests": 1, "max_output_tokens": 512})
    assert len(caps) == 1 and caps[0] <= 512
    assert result["usage"]["requests"] == 1 and result["usage"]["blocked"] and not result["verified"]
    assert not any(red._HEALTH.values())
    opts = {"max_estimated_usd": 0.01, "rates": {"other/x": [0.1, 0.2]}}
    denied = solve("hello", limits=opts)
    assert not denied["usage"]["requests"] and len(caps) == 1
    assert "unpriced" in denied["usage"]["blocked"]


def test_small_budget_does_not_call_or_mark_health(monkeypatch: pytest.MonkeyPatch) -> None:
    red = mod("redteam_mcp")
    monkeypatch.setattr(red, "call_model", lambda *a, **k: pytest.fail("spent after limit"))
    for limits in (
        {"max_requests": 0},
        {"max_output_tokens": 0},
        {"max_prompt_bytes": 5},
        {"max_estimated_usd": 0.000001, "rates": {"*": [10, 20]}},
    ):
        r = solve("Compare algorithms and prove bounds", limits=limits)
        assert not r["usage"]["requests"] and r["usage"]["blocked"] and not r["verified"]
    assert not any(red._HEALTH.values())


def test_live_usage_and_parallel_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    class HTTP:
        def request(self, *a: Any, **kw: Any) -> Any:
            calls.append(json.loads(kw["body"]))

            class Response:
                status = 200
                data = json.dumps(
                    {
                        "choices": [{"message": {"content": "synthetic answer"}}],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                    }
                ).encode()

            return Response()

    monkeypatch.setattr(mod("redteam_mcp"), "_HTTP", HTTP())
    r = solve("Compare algorithms and prove bounds", limits={"max_requests": 2, "rates": {"*": [2, 5]}})
    assert len(calls) == r["usage"]["requests"] == 2
    assert r["usage"]["input_tokens"] == 200 and r["usage"]["output_tokens"] == 40
    assert r["usage"]["reported_cost_usd"] == pytest.approx(0.0006)
    assert not r["verified"] and r["answer"] == "synthetic answer"


def test_profiles_are_isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    gate = threading.Barrier(2, timeout=3)

    def respond(*a: Any, **kw: Any) -> str:
        gate.wait()
        return "reply"

    monkeypatch.setattr(mod("redteam_mcp"), "call_model", respond)

    def go(n: int) -> int:
        r = solve("what is a byte?", limits={"max_output_tokens": n})
        return int(r["usage"]["output_reserved"])

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as p:
        assert list(p.map(go, [170, 270])) == [170, 270]


def test_context_tail_constraints_and_unicode(tmp_path: Path) -> None:
    c = mod("context")
    target = tmp_path / "tail.py"
    target.write_text(
        "must preserve UTF-8\n"
        + "# unrelated detail\n" * 6000
        + "def reconcile_ledger(rows):\n    return sum(rows) # Ω\n"
    )
    text = c.files([str(target)])
    out, meta = c.pack("fix reconcile_ledger", text, 1200)
    assert meta["kept_bytes"] == len(out.encode()) <= 1200 < meta["original_bytes"]
    assert "must preserve" in out and "reconcile_ledger" in out and "sum(rows)" in out
    assert str(target) in out and "\ufffd" not in out
    assert c.pack("fix reconcile_ledger", text, 1200) == (out, meta)
    assert "6002:" in c.files([str(target) + ":6002-6003"])


def test_economy_verified_first_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def ok(*a: Any, **kw: Any) -> str:
        calls.append(a[3])
        return "~~~python\nprint(int(input())+1)\n~~~".replace("~~~", chr(96) * 3)

    monkeypatch.setattr(mod("redteam_mcp"), "call_model", ok)
    out = solve(
        "Implement and prove integer successor",
        efficiency="economy",
        expected_outputs={"1": "2"},
        holdout_outputs={"44114": "44115"},
    )
    assert out["verified"] and out["usage"]["requests"] == len(calls) == 1 and "44114" not in str(calls)


def test_verified_reuse_is_replayed_and_blind(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def ok(*a: Any, **kw: Any) -> str:
        calls.append(a[3])
        return "~~~python\nprint(int(input())+1)\n~~~".replace("~~~", chr(96) * 3)

    monkeypatch.setattr(mod("redteam_mcp"), "call_model", ok)
    opts = {"efficiency": "economy", "reuse_verified": True, "expected_outputs": {"20": "21"}, "kind": "code"}
    first = solve("successor cache test", holdout_outputs={"8765": "8766"}, **opts)
    again = solve("successor cache test", holdout_outputs={"8765": "9999"}, **opts)
    assert first["verified"] and not again["verified"]
    assert again["reuse"] == "replayed" and again["search_verified"] and len(calls) == 1
    assert again["usage"]["requests"] == 0 and "8765" not in str(calls)
    third = solve("successor cache test", context="changed requirements", **opts)
    assert third["verified"] and len(calls) == 2


def test_offline_excerpts_conflicts_and_no_inference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod("metacog_engine"), "_call_backend", lambda *a, **kw: pytest.fail("network"))
    result = solve("Queue depth?", sources={"a": "Queue depth 8.", "b": "Queue depth 16."})
    assert result["model_calls"] == result["usage"]["requests"] == 0 and not result["verified"]
    assert "[E1]" in result["answer"] and "[E2]" in result["answer"] and "conflict" in result["answer"].lower()


def test_portfolio_keeps_holdout_unseen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod("metacog_engine"), "_call_backend", lambda *a, **kw: pytest.fail("network"))
    opts = {
        "kind": "code",
        "expected_outputs": {"1": "2", "4": "5"},
        "drafts": ["print(0)", "print(int(input())+1)", "print(123)"],
    }
    result = solve("implement successor", holdout_outputs={"17": "18"}, **opts)
    assert result["verified"] and result["portfolio"]["chosen"] == 1
    assert not result["usage"]["requests"] and result["holdout"]["candidate"]["passed"] == 1
    bad = solve("implement successor", holdout_outputs={"17": "0"}, **opts)
    assert not bad["verified"] and bad["portfolio"]["chosen"] == 1


def test_result_is_checked_before_slow_peer_finishes(monkeypatch: pytest.MonkeyPatch) -> None:
    red = mod("redteam_mcp")
    started = threading.Event()
    finish = threading.Event()
    released = threading.Event()

    def run(provider: str, mid: str, *a: Any, **k: Any) -> str:
        if mid == "a":
            started.set()
            finish.wait(4)
            released.set()
            return "wrong"
        assert started.wait(1)
        return "~~~python\nprint(int(input())+1)\n~~~".replace("~~~", chr(96) * 3)

    monkeypatch.setattr(red, "call_model", run)
    try:
        out = solve("Implement integer successor and prove bounds", efficiency="deep", expected_outputs={"1": "2"})
        assert out["verified"] and not released.is_set()
        assert out["usage"]["requests"] == 2
        statuses = {r["model"]: r["status"] for r in out["usage"]["attempts"]}
        assert statuses == {"f/a": "pending", "f/b": "ok"}
        assert out["usage"]["reported_cost_usd"] is None
    finally:
        finish.set()
        assert released.wait(2)


def test_stages_retry_failover_and_exact_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    caps = []

    def fake(*a: Any, **kw: Any) -> str:
        caps.append(kw["max_tokens"])
        if len(caps) == 1:
            raise RuntimeError("truncated_output")
        if len(caps) == 2:
            raise RuntimeError("HTTP 503")
        return "ok"

    monkeypatch.setattr(mod("redteam_mcp"), "call_model", fake)
    x = solve("What is a byte?", efficiency="economy", limits={"max_output_tokens": 1800, "max_requests": 3})
    assert caps == [512, 1024, 264] and x["answer"] == "ok"
    assert x["usage"]["output_reserved"] == 1800 and x["usage"]["usage_missing"] == 3


def test_partial_usage_holds_estimate_and_limit() -> None:
    b = mod("budget")
    ledger = b.Ledger("economy", {"rates": {"f/a": [1, 2]}, "max_estimated_usd": 0.001})
    with b.scope(ledger):
        with b.attempt("f/a", 136, 512) as cap:
            assert cap == 400
        with pytest.raises(b.Denied), b.attempt("f/a", 20, 500):
            pytest.fail("incomplete counters should keep the first reservation")
        assert ledger.snapshot()["reported_cost_usd"] is None
    b2 = b.Ledger("economy", {"rates": {"*": [1, 2]}, "max_estimated_usd": 0.001})
    with b.scope(b2):
        with b.attempt("f/a", 136, 512):
            b.observe({"input_tokens": 100, "output_tokens": 10})
        with b.attempt("f/a", 136, 512) as next_cap:
            assert next_cap == 340
            b.observe({"input_tokens": 500, "output_tokens": 300})
        assert b2.snapshot()["estimated_limit_exceeded"]
        with pytest.raises(b.Denied):
            b2.reserve("f/a", 1, 128)
        b2.snapshot(final=True)
        with pytest.raises(b.Denied):
            b2.reserve("f/a", 1, 128)


def test_cache_eviction_expiration_and_summary_privacy() -> None:
    adapt = mod("adaptive")
    cache = adapt.VerifiedCache(capacity=2, ttl=10)
    cache.put("a", "first")
    cache.put("b", "second")
    assert cache.get("a") == "first"
    cache.put("c", "third")
    assert cache.get("b") is None
    expired = adapt.VerifiedCache(ttl=0)
    expired.put("key", "private-secret-marker")
    assert expired.get("key") is None
    solve("private-secret-marker", kind="analysis", local_only=True)
    server = mod("intelligence_mcp")
    payload = server.invoke("orion_usage", {})
    assert "private-secret-marker" not in payload and json.loads(payload)["zero_request_solves"] > 0
    tool = next(t for t in server.TOOLS if t["name"] == "adaptive_solve")
    assert {"limits", "efficiency", "drafts", "reuse_verified", "compact"} <= tool["inputSchema"]["properties"].keys()


def test_portfolio_cannot_stop_at_prefix() -> None:
    examples = {str(i): str(i) for i in range(12)}
    partial = "v=int(input()); print(v if v!=4 else 0)"
    correct = "print(input())"
    out = solve("implement", drafts=[partial, partial, correct], expected_outputs=examples)
    assert out["verified"] and out["portfolio"]["chosen"] == 2 and out["portfolio"]["distinct"] == 2


def test_conflicting_claims_and_polarity(monkeypatch: pytest.MonkeyPatch) -> None:
    sources = {"a": "Cache enabled.", "b": "Cache disabled."}
    research = mod("research")
    report = research.retrieve("Cache", sources)
    assert research.audit("Cache disabled [E1]", report)["polarity_flags"] == ["E1"]
    both = "Cache enabled [E1]. Cache disabled [E2]."
    assert not research.audit(both, report)["one_sided_conflicts"]

    def fake(*a: Any, **kw: Any) -> str:
        return both if kw["slot_offset"] == 1 else "Cache disabled [E1]"

    monkeypatch.setattr(mod("metacog_engine"), "_call_backend", fake)
    out = solve("Cache?", sources=sources, kind="analysis", efficiency="economy", local_only=False)
    assert out["answer"] == both and out["model_calls"] == 3 and not out["verified"]


def test_compact_keeps_code_and_reports() -> None:
    opts = {"draft_code": "print(2)", "expected_outputs": {"1": "2"}, "holdout_outputs": {"3": "2"}, "local_only": True}
    small = solve("Implement constant", compact=True, **opts)
    large = solve("Implement constant", compact=False, **opts)
    assert small["verified"] and small["final_code"] == large["final_code"]
    assert small["holdout"]["suite_sha256"] == large["holdout"]["suite_sha256"]
    assert len(json.dumps(small)) < len(json.dumps(large))


def test_python_cases_are_isolated_with_stable_order() -> None:
    ev = mod("evidence")
    # Independent stdin examples must not influence one another via working files.
    code = "from pathlib import Path\np=Path('state')\nprint('leak' if p.exists() else input())\np.write_text('x')"
    cases = {str(i): str(i) for i in range(10)}
    assert ev.verify(code, expected_outputs=cases)["verified"]
    assert ev.compare({"code": code}, cases)["verified"]
    wrong = {"a": "a", "b": "c", "d": "e"}
    result = ev.verify("print(input())", expected_outputs=wrong)
    assert result["cases_passed"] == 1 and result["counterexample"] == "b"


def test_parallel_execution_error_is_not_a_pass() -> None:
    ev = mod("evidence")
    bad = ev.verify("raise ValueError('error')", expected_outputs={"0": "", "1": ""})
    assert not bad["verified"] and not bad["ok"] and bad["counterexample"] == "0"
    slow = ev.compare({"code": "while True: pass"}, {"0": "2", "1": "3"}, timeout=0.1)
    assert slow["candidate"]["status"] == "inconclusive" and not slow["verified"]


def test_packed_result_byte_ceiling_for_multibyte_input() -> None:
    c = mod("context")
    source = "first constraint must survive\n" + ("界" * 10000) + "target_value = 17"
    out, details = c.pack("target_value", source, 720)
    assert details["compressed"] and len(out.encode()) <= 720 and "target_value" in out
    assert len(c.distill(source, 1024).encode()) <= 1024


def test_standalone_panel_limits_and_legacy_output(monkeypatch: pytest.MonkeyPatch) -> None:
    red = mod("redteam_mcp")
    calls = []

    def ok(*a: Any, **kw: Any) -> str:
        calls.append((a[1], kw["max_tokens"]))
        return "ok"

    monkeypatch.setattr(red, "call_model", ok)

    def rpc(**kw: Any) -> str:
        response = red.handle_rpc(
            {
                "method": "tools/call",
                "id": 1,
                "params": {
                    "name": "run_redteam",
                    "arguments": {"prompt": "audit", "max_models": 3, "background": False, **kw},
                },
            }
        )
        return str(response["result"]["content"][0]["text"])

    assert "3/3" in rpc() and len(calls) == 3
    calls.clear()
    panel = json.loads(rpc(efficiency="economy", limits={"max_requests": 1}))
    assert len(calls) == panel["usage"]["requests"] == 1
    assert calls[0][1] == 1024
    assert panel["usage"]["blocked"]["max_requests"] == 2


def test_small_public_examples_reach_model_and_holdout_never_does(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = mod("metacog_engine")
    calls = []

    def fake(prompt: str, *a: Any, **k: Any) -> str:
        calls.append(prompt)
        return "~~~python\nprint(int(input())+1)\n~~~".replace("~~~", chr(96) * 3)

    monkeypatch.setattr(engine, "_call_backend", fake)
    out = solve(
        "Implement increment",
        efficiency="economy",
        expected_outputs={"1094197": "1094198"},
        holdout_outputs={"938290": "938291"},
    )
    assert out["verified"] and "1094197" in calls[0] and "1094198" in calls[0]
    assert "938290" not in str(calls) and "938291" not in str(calls)


def test_no_agreement_shortcut_on_conflicting_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    called = []

    def fake(*a: Any, **kw: Any) -> str:
        called.append(kw["slot_offset"])
        return "Cache enabled [E1]"

    monkeypatch.setattr(mod("metacog_engine"), "_call_backend", fake)
    result = solve(
        "Cache?",
        kind="analysis",
        local_only=False,
        efficiency="economy",
        sources={"a": "Cache enabled.", "b": "Cache disabled."},
    )
    assert len(called) == 3 and not result["consensus_shortcut"] and not result["verified"]
    assert result["citations"]["one_sided_conflicts"]


def test_budget_meta_no_health_penalty_for_refused_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    red = mod("redteam_mcp")
    monkeypatch.setattr(red, "call_model", lambda *a, **kw: pytest.fail("egress"))
    out = solve("Implement successor", efficiency="balanced", limits={"max_requests": 0}, expected_outputs={"0": "1"})
    assert out["status"] == "resource_limit" and not out["verified"] and not out["usage"]["requests"]
    assert not any(red._HEALTH.values())


def test_economy_contract_and_aggregate_edges(monkeypatch: pytest.MonkeyPatch) -> None:
    from collections import deque

    b = mod("budget")
    monkeypatch.setattr(b, "HISTORY", deque(maxlen=128))
    free = b.Ledger("economy", {"rates": {"*": [0, 0]}, "max_estimated_usd": 0})
    assert free.limits["max_context_bytes"] == 6000 and free.limits["max_requests"] == 3
    assert free.sizes == {"direct": 512, "examples": 512, "analysis": 1024, "synthesis": 1536, "code": 2048}
    b.remember(free.snapshot())
    assert b.summary()["zero_request_solves"] == 1
    ticket = free.reserve("fixture", 100, 512)
    assert free.slots(9) == 2 and free.snapshot()["blocked"]["max_requests"] == 7
    ticket.observed = (24, 0)
    free.settle(ticket, True)
    free.settle(ticket, False)
    assert free.snapshot()["reported_cost_usd"] == 0
    assert free.snapshot()["attempts"][0]["status"] == "ok"
    b.remember(free.snapshot())
    b.remember(free.snapshot())
    assert b.summary()["zero_request_solves"] == 1 and b.summary()["solves"] == 3


def test_rate_and_counter_boundaries() -> None:
    b = mod("budget")
    for v in (0, 1e-12, 1_000_000):
        b.Ledger("balanced", {"rates": {"f/a": [v, v]}, "max_estimated_usd": v})
    for v in (1e-13, 1_000_001, -1, True):
        with pytest.raises(ValueError):
            b.Ledger("balanced", {"rates": {"f/a": [v, v]}})
    assert b.counts({"prompt_tokens": 10**10, "completion_tokens": 0}) == (10**10, 0)
    assert b.counts({"prompt_tokens": 10**10 + 1, "completion_tokens": 0}) is None
    for key, (lo, hi) in b.CAPS.items():
        for val in (lo, hi):
            assert b.Ledger("balanced", {key: val}).limits[key] == val
        for val in (lo - 1, hi + 1):
            with pytest.raises(ValueError):
                b.Ledger("balanced", {key: val})


def test_http_endpoints_and_redirects_stay_on_origin() -> None:
    import io
    from http.client import HTTPMessage
    from urllib.request import Request

    http = mod("http")
    for target in ("file:///not-an-endpoint", "https://user@host.invalid/", "ftp://files.invalid/"):
        with pytest.raises(ValueError):
            http.open_http(target, timeout=1)
    req = Request("https://example.invalid/start", headers={"Authorization": "fixture"})
    redirect = http.SameOrigin().redirect_request
    assert redirect(req, io.BytesIO(), 302, "", HTTPMessage(), "https://example.invalid:443/next")
    for url in ("http://example.invalid/", "https://other.invalid/", "https://example.invalid:444/"):
        with pytest.raises(ValueError):
            redirect(req, io.BytesIO(), 302, "", HTTPMessage(), url)
