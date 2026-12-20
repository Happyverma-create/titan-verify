"""Independent native solvers. Never accept an answer when either engine is missing."""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil

# The only subprocesses are fixed compiler invocations and their local artifacts.
import subprocess  # nosec B404
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

CONTRACTS = {
    "lis_length": "n then n integers. Output the length of a strictly increasing subsequence of maximum length.",
    "knapsack01": "n capacity then n weight/value pairs. Output maximum value within capacity, each item at most once.",
    "shortest_paths": "n m s then m directed u v weight triples. Print distances from s on one line, -1 if unreachable. Zero-based vertices, nonnegative weights.",
    "matching": "L R m then m pairs of zero-based left/right vertices. Print maximum bipartite matching size.",
    "range_add_sum": "n q. Initially zero. 0 l r x adds x on [l,r). 1 l r prints the sum on [l,r) on its own line. Zero-based indices.",
}
ENGINES = ["cpp20", "rust2021"]
ROOT = Path(__file__).resolve().parent / "native"
LOCK = threading.Lock()
_cache: tuple[tempfile.TemporaryDirectory[str], tuple[str, str]] | None = None
LIMIT = 10**9


def _remaining(end: float) -> float:
    left = end - time.monotonic()
    if left <= 0:
        raise TimeoutError("Native answer deadline exhausted")
    return left


def _binaries(end: float) -> tuple[str, str]:
    """Coalesce concurrent cold starts. Private temporary build per MCP lifetime."""
    global _cache
    if not LOCK.acquire(timeout=_remaining(end)):
        raise TimeoutError("Native builds busy")
    try:
        if _cache is None:
            cpp = shutil.which("g++") or shutil.which("clang++")
            rust = shutil.which("rustc")
            if not cpp or not rust:
                raise RuntimeError("Dual verification requires C++20 and rustc. No single-engine fallback.")
            build = tempfile.TemporaryDirectory(prefix="orion_oracles_")
            suffix = ".exe" if os.name == "nt" else ""
            outputs = (str(Path(build.name) / ("oracle_cpp" + suffix)), str(Path(build.name) / ("oracle_rs" + suffix)))
            commands = [
                [
                    cpp,
                    "-std=c++20",
                    "-O2",
                    "-pedantic",
                    "-Wall",
                    "-Wextra",
                    str(ROOT / "orion_oracle.cpp"),
                    "-o",
                    outputs[0],
                ],
                [
                    rust,
                    "--edition=2021",
                    "-O",
                    "-C",
                    "overflow-checks=yes",
                    str(ROOT / "orion_oracle.rs"),
                    "-o",
                    outputs[1],
                ],
            ]

            def compile_one(command: list[str]) -> None:
                cp = subprocess.run(command, capture_output=True, cwd=build.name, timeout=min(45, _remaining(end)))  # nosec B603
                if cp.returncode:
                    raise RuntimeError("Native build failed " + cp.stderr[-500:].decode(errors="replace"))

            try:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    list(pool.map(compile_one, commands))
            except BaseException:
                build.cleanup()
                raise
            _cache = (build, outputs)
        return _cache[1]
    finally:
        LOCK.release()


def _run_pair(rows: list[str], end: float) -> tuple[list[str], list[str]]:
    payload = ("\n".join(rows) + "\n").encode("ascii")
    binaries = _binaries(end)

    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "LD_LIBRARY_PATH") if key in os.environ}

    def run(path: str) -> list[str]:
        cp = subprocess.run([path], input=payload, capture_output=True, timeout=min(8, _remaining(end)), env=env)  # nosec B603
        if cp.returncode or cp.stderr:
            raise RuntimeError("Native verifier failed. Refusing results.")
        return cp.stdout.decode("ascii").splitlines()

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(run, binaries)
    return a, b


def _agreed(rows: list[str], end: float) -> list[str]:
    left, right = _run_pair(rows, end)
    if len(left) != len(rows) or len(right) != len(rows):
        raise ArithmeticError("Incomplete native answer batch")
    for i, (a, b) in enumerate(zip(left, right, strict=True)):
        if a != b or not a or a == "ERR":
            raise ArithmeticError(f"Native check failed for row {i}")
    return left


def _validated(kind: str, stdin: str) -> tuple[str, int]:
    if kind not in CONTRACTS or not isinstance(stdin, str) or len(stdin) > 32768 or not stdin.isascii():
        raise ValueError("Invalid kind or stdin")
    tokens = stdin.split()
    if any(not re.fullmatch(r"-?[0-9]{1,10}", t) for t in tokens):
        raise ValueError("Use ASCII decimal integers")
    data = list(map(int, tokens))
    cursor = 0

    def take(lo: int = -LIMIT, hi: int = LIMIT) -> int:
        nonlocal cursor
        if cursor >= len(data) or not lo <= data[cursor] <= hi:
            raise ValueError(f"{kind} token {cursor} must be in [{lo}, {hi}]")
        cursor += 1
        return data[cursor - 1]

    outputs = 1
    if kind == "lis_length":
        for _ in range(take(0, 256)):
            take()
    elif kind == "knapsack01":
        n = take(0, 18)
        take(0, 512)
        for _ in range(n):
            take(0, 512)
            take()
    elif kind == "shortest_paths":
        outputs = take(1, 64)
        m = take(0, 256)
        take(0, outputs - 1)
        for _ in range(m):
            take(0, outputs - 1)
            take(0, outputs - 1)
            take(0, LIMIT)
    elif kind == "matching":
        lsize, rsize = take(1, 32), take(1, 32)
        for _ in range(take(0, 256)):
            take(0, lsize - 1)
            take(0, rsize - 1)
    else:
        n = take(1, 256)
        outputs = 0
        for _ in range(take(1, 256)):
            op = take(0, 1)
            take(take(0, n - 1) + 1, n)
            if op:
                outputs += 1
            else:
                take()
        if not outputs:
            raise ValueError("Need a sum query")
    if cursor != len(data):
        raise ValueError("Trailing input")
    return kind + " " + " ".join(map(str, data)), outputs


def answers(kind: str, inputs: list[str], *, end: float | None = None) -> dict[str, str]:
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= 256:
        raise ValueError("Provide 1 to 256 cases")
    parsed = [_validated(kind, x) for x in inputs]
    rows = [row for row, _ in parsed]
    if len(set(rows)) != len(rows):
        raise ValueError("Duplicate numeric cases")
    actual = _agreed(rows, time.monotonic() + 55 if end is None else end)
    result = {}
    for x, (_, length), value in zip(inputs, parsed, actual, strict=True):
        items = value.split()
        if len(items) != length or any(not re.fullmatch(r"-?\d{1,20}", t) for t in items):
            raise ArithmeticError("Malformed oracle output")
        result[x] = ("\n" if kind == "range_add_sum" else " ").join(items)
    return result


def _lines(*rows: tuple[int, ...] | list[int]) -> str:
    return "".join(" ".join(map(str, row)) + "\n" for row in rows)


def _sample(kind: str, rng: random.Random, index: int) -> str:
    """Alternate rare structural cases with broad random ones."""

    def number() -> int:
        return rng.choice([0, 1, -1, -LIMIT, LIMIT, rng.randint(-99, 99), rng.randint(-6, 6)])

    if kind == "lis_length":
        if index < 4:
            return ["0\n\n", "4\n1 1 1 1\n", "4\n4 3 2 1\n", "5\n-3 -1 0 0 2\n"][index]
        n = rng.choice([rng.randint(1, 10), rng.randint(12, 48), 128])
        seq = [number() for _ in range(n)]
        if index % 4 == 0:
            seq.sort(reverse=index % 8 == 0)
        return _lines((n,), seq)
    if kind == "knapsack01":
        if index < 4:
            return ["0 0\n", "2 0\n0 7\n0 -3\n", "1 6\n2 4\n", "3 6\n2 4\n4 7\n6 9\n"][index]
        n, cap = rng.randint(1, 14), rng.randint(0, 60)
        return _lines((n, cap), *((rng.choice([0, cap, rng.randint(1, 30)]), number()) for _ in range(n)))
    if kind == "shortest_paths":
        if index < 3:
            return ["1 0 0\n", "4 4 0\n0 1 8\n0 1 0\n1 2 1\n2 1 0\n", "3 2 2\n2 1 1000000000\n1 0 1000000000\n"][index]
        n, m = rng.randint(2, 28), rng.randint(1, 72)
        return _lines(
            (n, m, rng.randrange(n)), *((rng.randrange(n), rng.randrange(n), abs(number())) for _ in range(m))
        )
    if kind == "matching":
        if index < 3:
            return ["1 1 0\n", "2 2 3\n0 0\n0 1\n1 0\n", "2 1 3\n1 0\n0 0\n0 0\n"][index]
        left, right, m = rng.randint(1, 16), rng.randint(1, 16), rng.randint(1, 64)
        return _lines((left, right, m), *((rng.randrange(left), rng.randrange(right)) for _ in range(m)))
    if index < 3:
        return ["1 1\n1 0 1\n", "1 2\n0 0 1 2\n1 0 1\n", "3 4\n0 0 3 7\n0 1 3 -1\n1 1 2\n1 0 3\n"][index]
    n, q = rng.randint(1, 40), rng.randint(3, 32)
    ops: list[tuple[int, ...]] = []
    for i in range(q):
        a = rng.randrange(n)
        b = rng.randint(a + 1, n)
        ops.append((1, a, b) if i == q - 1 or (i and rng.randrange(3) == 0) else (0, a, b, number()))
    return _lines((n, q), *ops)


def suite(spec: dict[str, Any], *, end: float | None = None) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    if not isinstance(spec, dict) or set(spec) - {"kind", "seed", "count", "holdout_count"}:
        raise ValueError("Use kind, count, holdout_count and seed")
    kind = spec.get("kind", "")
    count, hidden, seed = spec.get("count", 12), spec.get("holdout_count", 16), spec.get("seed", 0)
    if (
        kind not in CONTRACTS
        or any(type(x) is not int for x in (count, hidden, seed))
        or not (1 <= count <= 128 and 0 <= hidden <= 128 and -(2**63) <= seed < 2**63)
    ):
        raise ValueError("Invalid challenge kind or bounds")
    data: list[str] = []
    seen = set()
    for phase, size in enumerate((count, hidden)):
        rng = random.Random(f"orion/v11/{kind}/{phase}/{seed}")  # nosec B311
        got = 0
        for i in range(size * 10):
            x = _sample(kind, rng, i + (1000 if phase else 0))
            key = tuple(x.split())
            if key not in seen:
                data.append(x)
                seen.add(key)
                got += 1
                if got == size:
                    break
        if got != size:
            raise ArithmeticError("Could not generate enough distinct cases")
    cases = answers(kind, data, end=end)
    digest = hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest()
    meta = {
        "kind": kind,
        "contract": CONTRACTS[kind],
        "seed": seed,
        "count": count,
        "holdout_count": hidden,
        "engines": ENGINES,
        "sha256": digest,
    }
    return ({x: cases[x] for x in data[:count]}, {x: cases[x] for x in data[count:]}, meta)


def solve_constraints(weights: dict[str, int], clauses: list[list[str]]) -> dict[str, Any]:
    """Maximize integer weight subject to a conjunction of disjunctions."""
    if (
        not isinstance(weights, dict)
        or not 1 <= len(weights) <= 20
        or any(
            not isinstance(k, str)
            or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9.-]{0,63}", k)
            or type(v) is not int
            or abs(v) > LIMIT
            for k, v in weights.items()
        )
    ):
        raise ValueError("Use 1 to 20 named integer weights of magnitude at most 1e9")
    if not isinstance(clauses, list) or len(clauses) > 128:
        raise ValueError("At most 128 clauses")
    labels = list(weights)
    row = [len(labels), len(clauses), *weights.values()]
    for clause in clauses:
        if not isinstance(clause, list) or not 1 <= len(clause) <= 40:
            raise ValueError("Each clause must have 1 to 40 literals")
        row.append(len(clause))
        for lit in clause:
            if not isinstance(lit, str) or lit.removeprefix("!") not in weights:
                raise ValueError("Unknown literal")
            num = labels.index(lit.removeprefix("!")) + 1
            row.append(-num if lit.startswith("!") else num)
    text = _agreed(["binary_plan " + " ".join(map(str, row))], time.monotonic() + 55)[0]
    result: dict[str, Any] = {"engines": ENGINES, "model_calls": 0, "order": labels}
    if text == "UNSAT":
        return {**result, "status": "infeasible"}
    score, mask = map(int, text.split())
    selected = [label for j, label in enumerate(labels) if mask & (1 << j)]
    witnesses = [[lit for lit in c if (lit.removeprefix("!") in selected) != lit.startswith("!")] for c in clauses]
    if not 0 <= mask < 1 << len(labels) or not all(witnesses) or sum(weights[x] for x in selected) != score:
        raise ArithmeticError("Invalid native witness")
    return {
        **result,
        "status": "optimal",
        "objective": score,
        "selected": selected,
        "mask": mask,
        "witnesses": witnesses,
    }
