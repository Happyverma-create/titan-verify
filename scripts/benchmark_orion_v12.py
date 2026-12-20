"""Offline V11/V12 comparison with deterministic responses, no real model requests.

Run once per checkout in a fresh Python process. Compare measured prompt bytes,
requested output ceilings, calls, response bytes and public/holdout verdicts.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

LONG_CONTEXT = (
    "The policy has a hard capacity.\n"
    + "Unrelated subsystem status is normal.\n" * 1000
    + "ledger_quota must equal 731.\n"
)
SUCCESSOR = {
    "task": "Implement integer successor and prove bounds",
    "kind": "code",
    "expected_outputs": {"10": "11", "-2": "-1"},
    "holdout_outputs": {"442671": "442672", "9": "10"},
}
SUITE: list[tuple[str, dict[str, Any], str]] = [
    ("short", {"task": "What is a byte?"}, "8 bits"),
    ("context", {"task": "Find ledger_quota in the notes.", "kind": "analysis", "context": LONG_CONTEXT}, "731"),
    ("agreement", {"task": "Compare algorithms and prove bounds", "kind": "analysis"}, "O(n)"),
    ("disagreement", {"task": "Compare estimates and prove the final merged total", "kind": "analysis"}, "19"),
    (
        "conflict",
        {
            "task": "Cache configuration?",
            "kind": "analysis",
            "sources": {"a": "Cache enabled.", "b": "Cache disabled."},
            "local_only": False,
        },
        "Cache enabled [E1]. Cache disabled [E2].",
    ),
    ("fast_correct", SUCCESSOR, "verified"),
    ("repeat_correct", SUCCESSOR, "verified"),
    ("wrong_operator", {**SUCCESSOR, "task": "Implement successor for the arithmetic fixture."}, "verified"),
    (
        "slow_primary",
        {**SUCCESSOR, "task": "Implement integer successor with a slow primary and prove bounds."},
        "verified",
    ),
]


class Fixture:
    def __init__(self, latency: float):
        self.delay = latency
        self.calls: list[tuple[int, int]] = []
        self.lock = threading.Lock()
        self.finished = threading.Event()

    def request(self, method: str, url: str, **kw: Any) -> Any:
        if method != "POST" or url != "fixture":
            raise RuntimeError("Only local fixture requests are allowed")
        row = json.loads(kw["body"])
        prompt = row["messages"][-1]["content"]
        if "442671" in prompt or "442672" in prompt:
            raise AssertionError("Holdout entered provider context")
        mid = row["model"]
        with self.lock:
            self.calls.append((sum(len(m["content"].encode()) for m in row["messages"]), row["max_tokens"]))
        slow = "slow primary" in prompt and mid == "a"
        time.sleep(self.delay + (0.65 if slow else 0))
        if "Produce one complete" in prompt:
            bad = "arithmetic fixture" in prompt and 'counterexample":' not in prompt
            op = "-" if bad else "+"
            answer = f"~~~python\nprint(int(input()){op}1)\n~~~".replace("~~~", chr(96) * 3)
        elif "Cache configuration?" in prompt:
            answer = "Cache enabled [E1]. Cache disabled [E2]." if mid == "b" else "Cache disabled [E1]"
        elif "ledger_quota" in prompt:
            answer = "731" if "ledger_quota must equal 731." in prompt else "unknown"
        elif "merged total" in prompt:
            answer = "19" if "Check every proposed answer" in prompt else ("18" if mid == "a" else "19")
        elif "algorithms" in prompt:
            answer = "O(n)"
        else:
            answer = "8 bits"
        if slow:
            self.finished.set()

        class Response:
            status = 200
            data = json.dumps({"choices": [{"message": {"content": answer}, "finish_reason": "stop"}]}).encode()

        return Response()


def measure(root: Path, profile: str, latency_ms: int, cache: bool) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="orion_fixture_") as home:
        os.environ.update(HOME=home, USERPROFILE=home, APPDATA=home, LOCALAPPDATA=home)
        sys.path[:0] = [str(root / "antigravity_ui"), str(root)]
        folder = Path(home) / ".titan-verify"
        folder.mkdir()
        (folder / "mode_models.json").write_text(
            json.dumps({"intelligence": {"active_10": ["sim::a", "sim::b", "sim::c"]}})
        )
        red: Any = importlib.import_module("orion_redteam_mcp")
        red.load_providers = lambda: {"sim": {"style": "openai", "chat_url": "fixture", "api_key": "fixture"}}
        server = importlib.import_module("orion_intelligence_mcp")
        modern = "orion_usage" in server.DISPATCH
        if modern != (profile != "v11"):
            raise ValueError("Choose v11 for the reference checkout or a V12 profile for the new checkout")
        rows = []
        for case, opts, expected in SUITE:
            provider = Fixture(latency_ms / 1000)
            red._HTTP = provider
            args = {**opts, "background": False}
            if modern:
                args["efficiency"] = profile
                if cache and case in ("fast_correct", "repeat_correct"):
                    args["reuse_verified"] = True
            start = time.perf_counter()
            text = server.invoke("adaptive_solve", args)
            elapsed = (time.perf_counter() - start) * 1000
            response = json.loads(text)
            if case == "slow_primary" and provider.calls and not provider.finished.wait(timeout=2):
                raise RuntimeError("Simulated slow request did not finish")
            if modern and response["usage"]["requests"] != len(provider.calls):
                raise ValueError("Dispatched request count mismatch")
            passed = response["verified"] if expected == "verified" else response.get("answer") == expected
            rows.append(
                {
                    "case": case,
                    "requests": len(provider.calls),
                    "prompt_bytes": sum(x[0] for x in provider.calls),
                    "requested_output_ceiling": sum(x[1] for x in provider.calls),
                    "result_bytes": len(text.encode()),
                    "elapsed_ms": round(elapsed, 2),
                    "passed": passed,
                }
            )
        return {
            "profile": profile,
            "cache_requested": cache,
            "simulated_delay_ms": latency_ms,
            "real_provider_requests": 0,
            "description": "Scripted fixture. Measured UTF-8 bytes and requested ceilings, not token usage or invoices.",
            "totals": {k: round(sum(r[k] for r in rows), 2) for k in rows[0] if k != "case"},
            "cases": rows,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--profile", choices=("v11", "economy", "balanced", "deep"), default="balanced")
    parser.add_argument("--latency-ms", type=int, default=75)
    parser.add_argument("--cache", action="store_true")
    args = parser.parse_args()
    print(json.dumps(measure(args.root.resolve(), args.profile, args.latency_ms, args.cache), indent=2))
