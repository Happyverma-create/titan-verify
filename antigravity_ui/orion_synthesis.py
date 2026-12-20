"""Cost-ordered program synthesis for small integer stdin/stdout tasks.

Observational equivalence includes unlabeled probes to preserve competing
hypotheses. No caller text is interpolated into executable code.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import operator
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from orion_evidence import compare, validate_comparison, verify


@dataclass(frozen=True)
class Formula:
    text: str
    values: tuple[int, ...]


OPERATIONS: tuple[tuple[str, Callable[[int, int], int], bool], ...] = (
    ("({} + {})", operator.add, True),
    ("({} - {})", operator.sub, False),
    ("({} * {})", operator.mul, True),
    ("max({}, {})", max, True),
    ("min({}, {})", min, True),
    ("math.gcd({}, {})", math.gcd, True),
    ("({} ^ {})", operator.xor, True),
    ("({} & {})", operator.and_, True),
    ("({} | {})", operator.or_, True),
)


def _examples(cases: dict[str, str]) -> dict[tuple[int, ...], int]:
    validate_comparison(cases, {})
    result: dict[tuple[int, ...], int] = {}
    if len(cases) > 64:
        raise ValueError("Use 1 to 64 examples per split")
    for raw, label in cases.items():
        tokens = raw.split()
        if (
            not 1 <= len(tokens) <= 4
            or any(not re.fullmatch(r"-?[0-9]{1,9}", x) for x in tokens)
            or not re.fullmatch(r"-?[0-9]{1,18}", label.strip())
        ):
            raise ValueError("Each case needs 1 to 4 integer inputs and a single integer output")
        point = tuple(map(int, tokens))
        if point in result or str(int(label)) != label.strip():
            raise ValueError("Use distinct numeric inputs and canonical outputs")
        result[point] = int(label)
    if len({len(p) for p in result}) != 1:
        raise ValueError("Inconsistent input arity")
    return result


def _generate(cost: int, levels: list[list[Formula]], points: list[tuple[int, ...]]) -> Iterator[Formula]:
    if cost == 1:
        for i in range(len(points[0])):
            yield Formula(f"x[{i}]", tuple(p[i] for p in points))
        for c in (0, 1, 2, -1):
            yield Formula(str(c), (c,) * len(points))
        return
    for child in levels[cost - 1]:
        yield Formula(f"abs({child.text})", tuple(map(abs, child.values)))
        yield Formula(f"(-{child.text})", tuple(-v for v in child.values))
    for lc in range(1, cost - 1):
        rc = cost - 1 - lc
        for a in levels[lc]:
            for b in levels[rc]:
                for pattern, op, commutative in OPERATIONS:
                    if commutative and (lc > rc or (lc == rc and a.text > b.text)):
                        continue
                    values = tuple(map(op, a.values, b.values))
                    if all(abs(x) < 10**18 for x in values):
                        yield Formula(pattern.format(a.text, b.text), values)


def _probes(arity: int, examples: dict[tuple[int, ...], int]) -> list[tuple[int, ...]]:
    pool = itertools.product((-3, 0, 1, 2, 5), repeat=arity)
    # Spread all coordinates, even in the 4-input case.
    points = [x for x in pool if x not in examples]
    return points[:: max(1, len(points) // 12)][:12]


def synthesize(
    expected_outputs: dict[str, str],
    *,
    holdout_outputs: dict[str, str] | None = None,
    max_cost: int = 6,
    state_budget: int = 60000,
    budget_seconds: float = 30,
) -> dict[str, Any]:
    """Find a smallest supported expression within explicit time and state bounds."""
    if (
        type(max_cost) is not int
        or not 1 <= max_cost <= 9
        or type(state_budget) is not int
        or not 16 <= state_budget <= 250000
        or not 1 <= budget_seconds <= 120
    ):
        raise ValueError("Use cost 1..9, 16..250000 generated expressions and 1..120 seconds")
    end = time.monotonic() + budget_seconds
    search_end = time.monotonic() + budget_seconds * 0.55
    examples = _examples(expected_outputs)
    arity = len(next(iter(examples)))
    if holdout_outputs is not None:
        hidden = _examples(holdout_outputs)
        if examples.keys() & hidden.keys() or len(next(iter(hidden))) != arity:
            raise ValueError("Holdout points must be disjoint with the same arity")
    probes = _probes(arity, examples)
    points = [*examples, *probes]
    labels = tuple(examples.values())
    levels: list[list[Formula]] = [[] for _ in range(max_cost + 1)]
    seen: set[tuple[int, ...]] = set()
    fits: list[Formula] = []
    tried = 0
    termination = "cost_limit"
    for cost in range(1, max_cost + 1):
        for term in _generate(cost, levels, points):
            if tried >= state_budget or len(seen) >= 30000 or time.monotonic() >= search_end:
                termination = "search_limit"
                break
            tried += 1
            if term.values in seen:
                continue
            seen.add(term.values)
            levels[cost].append(term)
            if term.values[: len(labels)] == labels:
                fits.append(term)
                if len(fits) == 8:
                    termination = "alternative_limit"
                    break
        if fits or termination != "cost_limit":
            if fits and termination == "cost_limit":
                termination = "minimum_cost_layer_complete"
            break
    result: dict[str, Any] = {
        "model_calls": 0,
        "considered": tried,
        "unique": len(seen),
        "termination": termination,
        "verified": False,
        "status": "no_fit",
        "final_code": "",
        "alternatives": [],
        "disagreement": None,
    }
    if not fits:
        return result
    best = fits[0]
    program = "import math, sys\nx = list(map(int, sys.stdin.read().split()))\nprint(" + best.text + ")\n"
    result.update(
        final_code=program,
        formula=best.text,
        cost=cost,
        alternatives=[f.text for f in fits[1:]],
        sha256=hashlib.sha256(program.encode()).hexdigest(),
    )
    if len(fits) > 1:

        def diversity(i: int) -> int:
            return len({f.values[i + len(labels)] for f in fits})

        idx = max(range(len(probes)), key=diversity)
        result["disagreement"] = {
            "input": list(probes[idx]),
            "predictions": {f.text: f.values[idx + len(labels)] for f in fits},
        }
    # Freeze the expression before running public checks and opening the blind score.
    if time.monotonic() >= end:
        return {**result, "status": "deadline"}
    replay = verify(program, expected_outputs=expected_outputs, timeout=end - time.monotonic())
    result.update(final_verification=replay, search_verified=replay["verified"], status="replay_failed")
    if not replay["verified"]:
        return result
    if holdout_outputs is None:
        return {**result, "verified": True, "status": "passed_supplied_checks"}
    if time.monotonic() >= end:
        return {**result, "status": "holdout_unavailable"}
    score = compare({"code": program}, holdout_outputs, timeout=end - time.monotonic())
    status = "passed_search_and_holdout" if score["verified"] else "failed_holdout"
    if score["candidate"]["status"] != "completed":
        status = "holdout_unavailable"
    return {**result, "holdout": score, "verified": score["verified"], "status": status}
