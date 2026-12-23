"""Resource-aware extensions for adaptive_solve. All selection uses public data."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import orion_budget as budget
from orion_context import pack
from orion_evidence import validate_comparison, verify


class VerifiedCache:
    """Bounded per-process storage for opt-in, independently replayed programs."""

    def __init__(self, capacity: int = 24, ttl: float = 600):
        self.capacity = capacity
        self.ttl = ttl
        self.lock = threading.Lock()
        self.entries: OrderedDict[str, tuple[float, str]] = OrderedDict()

    def _expire(self) -> None:
        now = time.monotonic()
        for key, (expiry, _) in list(self.entries.items()):
            if expiry <= now:
                del self.entries[key]

    def get(self, key: str) -> str | None:
        with self.lock:
            self._expire()
            if key not in self.entries:
                return None
            self.entries.move_to_end(key)
            return self.entries[key][1]

    def put(self, key: str, source: str) -> None:
        if not source.strip() or len(source.encode()) > 100_000:
            return
        with self.lock:
            self._expire()
            self.entries[key] = (time.monotonic() + self.ttl, source)
            self.entries.move_to_end(key)
            while len(self.entries) > self.capacity:
                self.entries.popitem(last=False)

    def size(self) -> int:
        with self.lock:
            self._expire()
            return len(self.entries)


CACHE = VerifiedCache()


def usage(_: dict[str, Any]) -> str:
    return json.dumps({**budget.summary(), "cached_programs": CACHE.size()})


def _key(task: str, context: str, mode: str, kind: str, opts: dict[str, Any]) -> str:
    public = {
        k: v for k, v in opts.items() if k not in {"holdout_outputs", "challengers", "budget_seconds", "max_rounds"}
    }
    data = json.dumps([task, context, mode, kind, public], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _exact_lookup(task: str, context: str) -> dict[str, Any] | None:
    """Only extract an unambiguous scalar assignment from the full original context."""
    if not context or len(task) > 180:
        return None
    request = re.fullmatch(
        r"(?i)(?:what is|find|get|read|return|look up|retrieve|show) (?:the (?:value of )?)?"
        r"[~\x60]?([a-z_][a-z0-9_]{1,63})[~\x60]?(?: (?:in|from) (?:the )?(?:context|notes|config|text|settings))?[?.]?",
        task.strip(),
    )
    if not request:
        return None
    key = request[1]
    if re.search("(?i)password|passwd|secret|key|token|credential|pin|otp", key):
        return None
    # Even an ambiguous mention hidden by summarization must disable this shortcut.
    mentions = re.compile(r"(?i)\b" + re.escape(key) + r"\b")
    assignment = re.compile(
        r"\s*"
        + re.escape(key)
        + r"(?:\s*[:=]|\s+(?:must equal|equals|is)\b)\s*([+-]?\d{1,12}(?:\.\d{1,12})?%?|true|false)\.?\s*"
    )
    hit = None
    for n, line in enumerate(context.splitlines(), 1):
        if not mentions.search(line):
            continue
        match = assignment.fullmatch(line)
        if not match or hit is not None:
            return None
        hit = {"key": key, "line": n, "value": match[1]}
    return hit


def execute(
    solver: Callable[..., dict[str, Any]], task: str, kind: str, context: str, mode: str, opts: dict[str, Any]
) -> dict[str, Any]:
    if "_lookup" in opts:
        raise ValueError("Reserved solver option")
    ledger = budget.Ledger(opts.pop("efficiency", "balanced"), opts.pop("limits", None))
    compact_response = opts.pop("compact", ledger.profile == "economy")
    if type(compact_response) is not bool:
        raise ValueError("compact must be boolean")
    reuse = opts.pop("reuse_verified", False)
    if type(reuse) is not bool:
        raise ValueError("reuse_verified must be boolean")
    if type(opts.get("local_only", False)) is not bool:
        raise ValueError("local_only must be boolean")
    if "drafts" in opts:
        if kind == "analysis" or opts.get("draft_code") or "synthesis" in opts:
            raise ValueError("Use drafts alone for trusted program selection")
        if not (
            opts.get("expected_outputs")
            or opts.get("challenge")
            or (opts.get("test_harness") or "").strip()
            or (opts.get("reference_code") and (opts.get("diff_inputs") or opts.get("fuzz")))
            or (opts.get("fuzz") or {}).get("kind") in ("array_sum", "rectangle")
        ):
            raise ValueError("Supply trusted expected_outputs, challenge, exact fuzz, harness or reference with inputs")
        opts.setdefault("local_only", True)
        kind = "code"
    ledger.local_only = opts.get(
        "local_only", any(k in opts for k in ("challenge", "sources", "repair_budget", "synthesis"))
    )
    key = None
    prior = None
    if reuse:
        if (
            kind == "analysis"
            or not opts.get("expected_outputs")
            or any(
                k in opts
                for k in (
                    "drafts",
                    "draft_code",
                    "reference_code",
                    "test_harness",
                    "synthesis",
                    "challenge",
                    "fuzz",
                    "diff_inputs",
                )
            )
        ):
            raise ValueError("Reuse requires expected_outputs for a generated program with no draft or harness")
        validate_comparison(opts["expected_outputs"], {})
        key = _key(task, context, mode, kind, opts)
        prior = CACHE.get(key)
        if prior:
            # The ordinary solver replays public checks and a new blind check.
            # No past verification status, external prompt or holdout is cached.
            opts["draft_code"] = prior
    compact, context_info = pack(task, context, ledger.limits["max_context_bytes"])
    try:
        with budget.scope(ledger):
            if (
                kind == "analysis"
                and ledger.profile != "deep"
                and set(opts) <= {"max_rounds", "budget_seconds", "local_only"}
            ):
                match = _exact_lookup(task, context)
                if match:
                    opts["_lookup"] = match
            result = solver(task, kind, compact, mode, **opts)
    finally:
        stats = ledger.snapshot(final=True)
        budget.remember(stats)
    if key:
        result["reuse"] = "miss"
        if prior:
            result["reuse"] = (
                "replayed"
                if result.get("strategy") == "draft" and result.get("search_verified", result.get("verified"))
                else "rejected"
            )
        # Admission is based only on public observations, independent of blind score.
        if result.get("search_verified", result.get("verified")) and result.get("final_code"):
            CACHE.put(key, result["final_code"])
    if compact_response:
        if "plan" in result:
            result["plan"] = {
                k: result["plan"][k] for k in ("tier", "primary_domain", "strategies") if k in result["plan"]
            }
        result.pop("repair_history", None)
        stats["pending"] = sum(a["status"] == "pending" for a in stats["attempts"])
        stats.pop("attempts")
    result["usage"] = stats
    result["context_selection"] = context_info
    if stats["blocked"] and not result.get("verified") and result.get("status") in ("unavailable", "unverified"):
        result["status"] = "resource_limit"
    return result


def choose_draft(
    drafts: list[str],
    public: dict[str, str],
    language: str,
    deadline: float,
    *,
    reference_code: str = "",
    test_harness: str = "",
    diff_inputs: list[str] | None = None,
    fuzz: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Screen against all public checks before freezing a winner for independent replay."""
    if public:
        validate_comparison(public, {})
    if (
        not isinstance(drafts, list)
        or not 1 <= len(drafts) <= 6
        or any(not isinstance(x, str) or not x.strip() or len(x) > 100000 for x in drafts)
    ):
        raise ValueError("Provide 1..6 trusted programs up to 100000 characters each")
    selected = list({code: i for i, code in reversed(list(enumerate(drafts)))}.values())
    selected.sort()
    order = sorted(public, key=lambda x: (len(x), x))
    # Interleave small counterexamples and long boundary cases.
    probes = []
    for i in range(min(len(order), 6)):
        probes.append(order[i // 2 if i % 2 == 0 else -1 - i // 2])
    # Evaluate remaining cases too. Matching the short prefix cannot qualify a
    # weak draft over a later correct one. verify exits at the first failure.
    screened = {x: public[x] for x in [*probes, *order]}
    rank: dict[int, tuple[int, int, int, int]] = {}
    trace = []

    def check(index: int) -> dict[str, Any]:
        left = wave_end - time.monotonic()
        if left <= 0:
            return {"ok": False, "verified": False, "cases_passed": 0}
        return verify(
            drafts[index],
            language=language,
            expected_outputs=screened,
            timeout=left,
            reference_code=reference_code,
            test_harness=test_harness,
            diff_inputs=diff_inputs,
            fuzz=fuzz,
        )

    # Native builds are memory-intensive. Bound concurrent compilers and skip
    # whole later waves when the current wave has a passing program.
    with ThreadPoolExecutor(max_workers=2) as pool:
        for start in range(0, len(selected), 2):
            # A slow or looping first pair must leave a time slice for later drafts.
            now = time.monotonic()
            wave_end = now + (deadline - now) / ((len(selected) - start + 1) // 2)
            batch = selected[start : start + 2]
            for index, res in zip(batch, pool.map(check, batch), strict=True):
                passed = int(res["cases_passed"])
                rank[index] = (int(res["verified"]), passed, int(res["ok"]), -index)
                checks = res.get("checks") or []
                trace.append(
                    {
                        "index": index,
                        "passed": passed,
                        "screen_passed": res["verified"],
                        "stage": checks[-1]["name"] if checks else "deadline",
                    }
                )
            if any(rank[i][0] for i in batch) or time.monotonic() >= deadline:
                break
    winner = max(rank, key=lambda index: rank[index])
    return drafts[winner], {
        "chosen": winner,
        "screen_size": len(screened),
        "distinct": len(selected),
        "screened": trace,
    }


OPTIONS = {
    "compact": {
        "type": "boolean",
        "description": "Trim repeated plan and attempt metadata. Defaults to true in economy.",
    },
    "efficiency": {
        "type": "string",
        "enum": list(budget.PROFILES),
        "default": "balanced",
        "description": "Economy favors sequential work, balanced hedges slow code requests, deep runs parallel alternatives.",
    },
    "reuse_verified": {
        "type": "boolean",
        "default": False,
        "description": "Cache a generated program for up to ten minutes in this process. Always rerun the checks.",
    },
    "drafts": {
        "type": "array",
        "minItems": 1,
        "maxItems": 6,
        "items": {"type": "string", "maxLength": 100000},
        "description": "Trusted alternatives. Screen with all public checks including trusted harnesses, reference inputs, exact fuzz and expected outputs. Defaults to local only.",
    },
    "limits": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            **{k: {"type": "integer", "minimum": lo, "maximum": hi} for k, (lo, hi) in budget.CAPS.items()},
            "rates": {
                "type": "object",
                "maxProperties": 128,
                "additionalProperties": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 2,
                    "items": {"type": "number", "minimum": 0, "maximum": 1000000},
                },
                "description": "Exact provider/model keys or * with [input,output] in USD per million tokens.",
            },
            "max_estimated_usd": {
                "type": "number",
                "minimum": 0,
                "maximum": 1000000,
                "description": "Projection using supplied rates. Rejects unpriced attempts. Actual invoice may differ.",
            },
        },
    },
}
USAGE_TOOL = {
    "name": "orion_usage",
    "description": "Local aggregate costs, tokens, request counts and latency for recent adaptive solves on this server.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
}
