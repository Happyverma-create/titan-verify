# ruff: noqa: E402
"""All provider responses are in-memory fixtures. The Studio HTTP handler is real."""

import io
import json
import os
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "hyperdive_cu"), str(ROOT / "antigravity_ui")]
import mccarthy_gateway as gateway
import orion_web_gui as studio
from hyperdive_router import SmartModelRouter
from mccarthy_cathy_ranker import AXES, MATRIX, CathyRanker, cas, thinking
from mccarthy_provider_bridge import ProviderBridge


@pytest.mark.parametrize("lane", MATRIX)
def test_exact_weights(lane):
    weights = MATRIX[lane][1]
    assert sum(weights) == 100
    assert cas(lane, dict.fromkeys(AXES, 100), 1.111, 2.222) == 96.667
    for a, w in zip(AXES, weights, strict=True):
        scores = dict.fromkeys(AXES, 0)
        scores[a] = 100
        assert cas(lane, scores) == w
    assert cas(lane, dict.fromkeys(AXES, 4), 5) == 0


@pytest.mark.parametrize("bad", [100.00000002, -0.001, float("nan"), float("inf")])
def test_out_of_range(bad):
    with pytest.raises(ValueError):
        cas("balanced", dict.fromkeys(AXES, bad))


@pytest.mark.parametrize(
    ("mode", "signals", "expected"),
    [
        ("default", {"local": True}, "NONE"),
        ("def", {}, "MINIMAL"),
        ("cdp", {"dom": True}, "NONE"),
        ("pure30hz", {"compound": True}, "LOW"),
        ("hyper", {"accessible": True}, "NONE"),
        ("brain: auto", {"steps": 3}, "MEDIUM"),
        ("brain: fast", {"rung": 3}, "HIGH"),
        ("brain: deep", {}, "HIGH"),
        ("precision", {"ambiguous": True}, "MEDIUM"),
        ("liveverify", {"contradiction": True}, "MAX"),
        ("voice_live", {"jitter": 61}, "LOW"),
        ("low-bandwidth", {"destructive": True, "local": True}, "MAX"),
        ("fast", {"degraded": True}, "MAX"),
    ],
)
def test_ladder(mode, signals, expected):
    assert thinking(mode, **signals) == expected


def test_provider_and_family_diversity():
    rank = CathyRanker()
    rows = [
        dict(provider=p, model=m, capabilities=["vision"])
        for p, m in [
            ("google_gemini", "gemini-flash"),
            ("openrouter", "google/gemini-flash"),
            ("a", "gpt-mini"),
            ("a", "claude"),
            ("b", "gpt-4o"),
            ("c", "claude"),
            ("d", "pixtral"),
            ("e", "qwen-vl"),
        ]
    ]
    result = rank.rank("fast", rows, capabilities=["vision"])
    assert len({p for p, m in result}) == 4
    slots = [e for e in rank.snapshot()["ranking"] if "slot" in e]
    assert len({e["upstream"] for e in slots}) == 4
    assert rank.rank("fast", rows, capabilities=["voice"]) == []


def test_observation_decay_cooldown_and_export():
    t = [8.0]
    rank = CathyRanker(clock=lambda: t[0])
    entries = [dict(provider="p", model="m")]
    rank.observe("p", "m", ms=100)
    rank.observe("p", "m", ms=500)
    rank.verification(False, grounded=False)
    rank.rank("fast", entries)
    row = json.loads(rank.export())["ranking"][0]
    assert (row["ema_ms"], row["p95_ms"], row["jitter_ms"]) == (200, 500, 80)
    assert row["network_penalty"] > 0 and row["axes"]["ground"] == row["axes"]["tool"] == 0
    rank.observe("p", "m", ok=False, cooldown=6.0)
    assert not rank.rank("fast", entries)
    t[0] += 6.0
    assert rank.rank("fast", entries) == [("p", "m")]
    assert "| p | m |" in rank.export("markdown")
    rank.local("verify")
    assert rank.snapshot()["thinking"] == "NONE"


def fixture_store():
    catalog = [dict(id=p, base=f"https://{p}.invalid/v1", style="openai") for p in ("a", "b")]
    store = {
        p: dict(api_key="fixture-only", verified=True, models=[m]) for p, m in (("a", "gemini-flash"), ("b", "gpt-4o"))
    }
    return catalog, store


def test_metadata_and_health_filters():
    catalog, store = fixture_store()
    store["a"]["models"] += ["bad\npath", "text-embedding-3", "gemini-flash"]
    rows = gateway.inventory(catalog, store, {"b"})
    assert len(rows) == 1 and set(rows[0]) == {"provider", "model", "capabilities"}
    assert not gateway.inventory(catalog, store, {"b"}, {"blocked_providers": {"a": 1e12}})
    store["a"]["enabled"] = False
    store["b"]["verified"] = False
    assert not gateway.inventory(catalog, store, set())
    assert len(studio.get_all_providers()) >= 70


def test_block_unlisted_model_or_remote_image():
    catalog, store = fixture_store()
    rows = gateway.inventory(catalog, store, set())
    body = dict(provider="a", model="arbitrary", messages=[{"role": "user", "content": "hi"}])
    with pytest.raises(ValueError):
        gateway.forward(body, rows, store, catalog, transport=None)
    body.update(
        model="gemini-flash",
        messages=[{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "https://invalid/"}}]}],
    )
    with pytest.raises(ValueError):
        gateway.forward(body, rows, store, catalog, transport=None)


def test_live_studio_simulated_upstream_and_cooldown(tmp_path, monkeypatch):
    catalog, store = fixture_store()
    calls = []

    def send(req, timeout):
        assert req.get_header("Authorization") == "Bearer fixture-only"
        model = json.loads(req.data)["model"]
        calls.append(model)
        if len(calls) == 1:
            raise HTTPError(req.full_url, 503, "busy", {}, None)
        return io.BytesIO(
            json.dumps(
                {"choices": [{"message": {"content": '{"found":true,"x":0,"y":1000}', "secret": "filtered"}}]}
            ).encode()
        )

    original = gateway.forward
    monkeypatch.setattr(gateway, "forward", lambda *args: original(*args, transport=send))
    monkeypatch.setattr(studio, "get_all_providers", lambda: catalog)
    monkeypatch.setattr(studio, "read_providers_store", lambda: store)
    monkeypatch.setattr(studio, "TITAN_DIR", tmp_path)
    monkeypatch.setattr(studio, "MEDIA_ONLY_PROVIDERS", set())
    with studio.ReusableServer(("127.0.0.1", 0), studio.StudioHandler) as http:
        worker = threading.Thread(target=http.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            token = tmp_path / "cathy.token"
            if os.name != "nt":
                assert token.stat().st_mode & 0o777 == 0o600
            assert not gateway.authorized({"Origin": "null", "X-Cathy-Token": http.cathy_token}, http.cathy_token)
            bridge = ProviderBridge(token, http.server_port)
            assert len(bridge.inventory()) == 2 and bridge.online
            router = SmartModelRouter(bridge)
            answer, via, _ = router.vision_json("find", b"small")
            assert calls == ["gemini-flash", "gpt-4o"] and via.startswith("studio/b:") and answer["y"] == 1000
            assert router.cathy.snapshot()["failures"] == 1
            assert "fixture-only" not in router.cathy.export()
            assert router._route("LOW", "vision", True) == [("studio/b", "gpt-4o")]
            store.clear()
            assert not bridge.inventory(force=True) and bridge.online
            monkeypatch.setattr(
                router, "get_cascade", lambda **kw: pytest.fail("active Studio cannot bypass disabled providers")
            )
            assert router._route("LOW", "vision") == []
        finally:
            http.shutdown()
            worker.join(2)


def test_offline_fallback(tmp_path, monkeypatch):
    bridge = ProviderBridge(tmp_path / "absent")
    router = SmartModelRouter(bridge)
    monkeypatch.setattr(router, "get_cascade", lambda **kw: [("gemini", "gemini-flash")])
    assert router._route("MINIMAL", "vision") == [("gemini", "gemini-flash")]
    assert not bridge.online


class Replies:
    online = True

    def __init__(self, items):
        self.items = iter(items)

    def inventory(self):
        return [
            dict(provider=p, model=m, capabilities=["chat", "vision"])
            for p, m in [("one", "gemini-flash"), ("two", "gpt-4o")]
        ]

    def complete(self, *a, **kw):
        return {"choices": [{"message": {"content": json.dumps(next(self.items))}}]}


@pytest.mark.parametrize("second", [{"found": True, "x": 10, "y": 16}, {"found": True, "x": 20, "y": 23}])
def test_dual_verify_agrees(second):
    first = {"found": True, "x": 10, "y": 13}
    router = SmartModelRouter(Replies([first, second]))
    assert router.vision_json("find", b"x", thinking_level="MAX")[0] == second


@pytest.mark.parametrize(
    "bad", [{"found": True, "x": 1000.00000002, "y": 9}, {"found": False}, {"found": True, "x": 50, "y": 13}]
)
def test_dual_verify_rejects(bad):
    router = SmartModelRouter(Replies([{"found": True, "x": 10, "y": 13}, bad]))
    with pytest.raises(RuntimeError):
        router.vision_json("find", b"x", thinking_level="MAX")


@pytest.mark.parametrize(("error", "secs"), [("DNS", 4), ("503", 6), ("429", 65), ("401", 300)])
def test_actual_cooldowns(error, secs, monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    router = SmartModelRouter()
    router._trip_breaker("p", "m", error)
    assert router.cathy.snapshot()["history"][-1]["cooldown_s"] == secs
