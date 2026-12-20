from __future__ import annotations

import math

from hypothesis import given, settings
from hypothesis import strategies as st

from titan_verify.orion_routing import eligible, resolve_groups


@given(st.lists(st.integers(min_value=0, max_value=30), min_size=1, max_size=80), st.integers(1, 10))
@settings(max_examples=500, deadline=None)
def test_route_membership(ids: list[int], limit: int) -> None:
    names = [str(x) for x in ids]
    entry = {
        "active_10": names,
        "standby": names[::-1] + ["reserve"],
        "routes": dict.fromkeys(names + ["reserve"], "p"),
        "slot_limit": limit,
    }
    a, b = resolve_groups(entry, {"p", "wrong"}, dict.fromkeys(names, "wrong"))
    assert a + b == [("p", x) for x in dict.fromkeys(names + ["reserve"])]
    assert len(a) == min(limit, len(set(names)))


def test_coupled_maxima() -> None:
    for i in range(500):
        entry = {
            "primary": "m",
            "active_10": ["m"] * 10,
            "critics": ["q::n"] * 10,
            "standby": ["p::a"] * 100,
            "routes": {"m": "p"},
            "slot_limit": 10,
        }
        assert resolve_groups(entry, {"q", "p"}, {}) == ([("p", "m"), ("q", "n")], [("p", "a")])
        assert not eligible("groq", "x", "cpp", 1000000 + i)
        assert not eligible("q", "aya-vision-32b", "cpp", 1)


def test_unavailable_route_never_leaks() -> None:
    assert resolve_groups({"active_10": ["x"], "routes": {"x": "p"}}, {"q"}, {"x": "q"}) == ([], [])
    assert resolve_groups({"models": ["foo::a", "foo::a"], "pool": ["foo::b"]}, {"foo"}, {}) == (
        [("foo", "a"), ("foo", "b")],
        [],
    )
    assert not eligible("p", "model", "math", 100, {"max_input_bytes": 99})
    assert eligible("p", "model", "math", 99, {"max_input_bytes": 99})
    assert not eligible("p", "model", "cpp", 100, {"context_length": 0})
    assert not eligible("p", "model", "cpp", 100, {"max_input_bytes": math.nan})


def test_caps_and_context_edges() -> None:
    from titan_verify.orion_routing import slot_count

    assert slot_count({"slot_limit": 11}) == 10
    assert slot_count({"slot_limit": -1}) == 1
    assert slot_count({}) == slot_count([]) == slot_count({"slot_limit": "non-numeric"}) == 10
    assert eligible("p", "m", "cpp", 0, {"max_input_bytes": 0, "context_length": 4096})
    assert not eligible("p", "m", "cpp", -1)
    assert eligible("p", "m", "cpp", 3, {"context_length": 4097})
    assert not eligible("p", "m", "cpp", 4, {"context_length": 4097})
    assert eligible("groq", "m", "cpp", 24576)
    assert not eligible("groq", "m", "cpp", 24577)
    assert eligible("other", "m", "cpp", 24577)
    assert eligible("other", "m", "general", 1, {"code": False})
    assert not eligible("other", "m", "cpp", 1, {"code": False})


def test_feedback_and_legacy_refs() -> None:
    from titan_verify.orion_routing import ranked, usage_domain, wire_model

    pairs = [("p", "a"), ("q", "b")]
    state = {"models": {"p/a": {"domains": {"cpp": {"trials": 3, "reward_sum": 0}}}}}
    assert ranked(pairs, state, "cpp") == pairs[::-1]
    assert ranked(pairs, state, "cpp", 4) == pairs
    assert ranked(pairs, state, "other") == pairs
    assert resolve_groups(["p:a", "q/b", "p|a"], {"p", "q"}, {}) == (pairs, [])
    assert resolve_groups({"primary": {"id": "a", "provider": "p"}, "critics": ["b"]}, {"p", "q"}, {"b": "q"}) == (
        pairs,
        [],
    )
    assert usage_domain("Audit test.cpp") == "cpp"
    assert usage_domain("Proof") == "math"
    assert wire_model("google_gemini", "google/g") == "g"
    assert wire_model("deepseek", "deepseek/id") == "id"
    assert wire_model("openrouter", "google/g") == "google/g"


def test_nested_names_and_perfect_rewards() -> None:
    from titan_verify.orion_routing import ranked

    assert resolve_groups(["p::a::b", "q:a/b:free", "q::a::b"], {"p", "q"}, {}) == (
        [("p", "a::b"), ("q", "a/b:free"), ("q", "a::b")],
        [],
    )
    pairs = [("p", "a"), ("q", "b")]
    for n, total, order in [(3, 3, pairs[::-1]), (5, 3, pairs[::-1]), (4, 2, pairs), (4, 5, pairs)]:
        state = {"models": {"q/b": {"domains": {"cpp": {"trials": n, "reward_sum": total}}}}}
        assert ranked(pairs, state, "cpp") == order
    assert not eligible("p", "m", "cpp", 6, {"context_length": 4097})
    assert not eligible("p", "m", "cpp", 2, {"context_length": 4096})
    assert eligible("p", "m", "cpp", 1, {"context_length": 4097})
    assert eligible("p", "m", "cpp", 2**30)
    assert not eligible("p", "m", "cpp", 2**31 + 1)


def test_reserved_output_cannot_exceed_context() -> None:
    assert eligible("p", "m", "cpp", 3, output_tokens=2**31 - 1)
    assert not eligible("p", "m", "cpp", 4, output_tokens=2**31 - 1)
