"""Execution-guided structural repairs for trusted stdin/stdout Python programs.

A trace localizes edits. A small set of discriminating examples scores a
diverse beam. A separate full replay is required to replace the input draft.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import math
import subprocess  # nosec B404
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from orion_evidence import python_cases, validate_comparison, verify

_TRACE = """import sys, runpy
seen=set()
def trace(frame,event,arg):
    if event=='line' and frame.f_code.co_filename=='draft.py':
        seen.add(frame.f_lineno)
    return trace
sys.settrace(trace)
try:
    runpy.run_path('draft.py',run_name='__main__')
finally:
    sys.settrace(None)
    print('\\nORION_LINES', *sorted(seen), file=sys.stderr)
"""


@dataclass(frozen=True)
class Edit:
    site: int
    op: str
    line: int
    priority: int
    index: int = 0

    def label(self) -> dict[str, Any]:
        return {"line": self.line, "operation": self.op, "site": self.site, "index": self.index}


@dataclass(frozen=True)
class Observation:
    passed: bool
    actual: str
    error: bool
    coverage: frozenset[int] = frozenset()


@dataclass
class Variant:
    edits: tuple[Edit, ...]
    code: str
    marks: dict[str, Observation]


CALLS = {
    "min": "max",
    "max": "min",
    "all": "any",
    "any": "all",
    "bisect_left": "bisect_right",
    "bisect_right": "bisect_left",
    "heappushpop": "heapreplace",
    "heapreplace": "heappushpop",
}
COMPARE: dict[type[ast.cmpop], tuple[type[ast.cmpop], ...]] = {
    ast.Lt: (ast.LtE, ast.Gt),
    ast.LtE: (ast.Lt, ast.GtE),
    ast.Gt: (ast.GtE, ast.Lt),
    ast.GtE: (ast.Gt, ast.LtE),
    ast.Eq: (ast.NotEq,),
    ast.NotEq: (ast.Eq,),
    ast.In: (ast.NotIn,),
    ast.NotIn: (ast.In,),
}
MATH: dict[type[ast.operator], tuple[type[ast.operator], ...]] = {
    ast.Add: (ast.Sub,),
    ast.Sub: (ast.Add,),
    ast.Mult: (ast.Add, ast.FloorDiv),
    ast.FloorDiv: (ast.Mod, ast.Div),
    ast.Div: (ast.FloorDiv,),
    ast.Mod: (ast.FloorDiv,),
    ast.BitAnd: (ast.BitOr, ast.BitXor),
    ast.BitOr: (ast.BitAnd, ast.BitXor),
    ast.BitXor: (ast.BitOr,),
    ast.LShift: (ast.RShift,),
    ast.RShift: (ast.LShift,),
}


def catalog(tree: ast.Module, marks: dict[str, Observation]) -> list[Edit]:
    hits: Counter[int] = Counter()
    faults: Counter[int] = Counter()
    for result in marks.values():
        hits.update(result.coverage)
        if not result.passed:
            faults.update(result.coverage)
    edits: list[Edit] = []
    for i, node in enumerate(ast.walk(tree)):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Compare):
            for k, op in enumerate(node.ops):
                for j, cmp_type in enumerate(COMPARE.get(type(op), ())):
                    edits.append(Edit(i, cmp_type.__name__, line, 2 + j * 3, k))
        elif isinstance(node, (ast.AugAssign, ast.BinOp)):
            for j, op_type in enumerate(MATH.get(type(node.op), ())):
                edits.append(Edit(i, op_type.__name__, line, 3 + j * 3))
        elif isinstance(node, ast.BoolOp):
            edits.append(Edit(i, "Or" if isinstance(node.op, ast.And) else "And", line, 2))
        elif isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
            if name in CALLS:
                edits.append(Edit(i, CALLS[name], line, 0))
            elif name == "range" and 1 <= len(node.args) <= 3:
                stop = int(len(node.args) > 1)
                edits.extend(Edit(i, "stop" + d, line, 4, stop) for d in ("+1", "-1"))
                if len(node.args) < 3:
                    edits.append(Edit(i, "reverse_range", line, 2 if len(node.args) == 2 else 5))
            elif name in ("sorted", "sort") and not any(kw.arg is None for kw in node.keywords):
                edits.append(Edit(i, "reverse_sort", line, 2))
        elif isinstance(node, ast.Slice) and node.upper:
            upper = node.upper
            if (
                isinstance(upper, ast.BinOp)
                and isinstance(upper.op, (ast.Add, ast.Sub))
                and isinstance(upper.right, ast.Constant)
                and upper.right.value == 1
            ):
                edits.append(Edit(i, "remove_offset", line, 1))
            else:
                edits.extend(Edit(i, "upper" + d, line, 4) for d in ("-1", "+1"))
    # Ochiai ranks locations that execute disproportionately on failed cases.
    failures = sum(not m.passed for m in marks.values())

    def priority(e: Edit) -> tuple[float, int, int]:
        score = faults[e.line] / math.sqrt(max(1, hits[e.line] * failures))
        return e.priority - 3 * score, e.line, e.site

    return sorted(edits, key=priority)[:128]


def render(tree: ast.Module, edits: tuple[Edit, ...]) -> str:
    root = copy.deepcopy(tree)
    nodes = list(ast.walk(root))
    for edit in edits:
        node = nodes[edit.site]
        action = edit.op
        if isinstance(node, ast.Constant) and action == "set_integer":
            node.value = edit.index
        elif isinstance(node, ast.Compare):
            node.ops[edit.index] = getattr(ast, action)()
        elif isinstance(node, (ast.BinOp, ast.AugAssign, ast.BoolOp)):
            node.op = getattr(ast, action)()
        elif isinstance(node, ast.Call) and action in CALLS:
            if isinstance(node.func, ast.Name):
                node.func.id = action
            elif isinstance(node.func, ast.Attribute):
                node.func.attr = action
        elif isinstance(node, ast.Call) and action == "reverse_range":
            # Preserve exactly the iteration domain including negative endpoints.
            original = copy.copy(node)
            node.func = ast.Name(id="reversed", ctx=ast.Load())
            node.args = [original]
            node.keywords = []
        elif isinstance(node, ast.Call) and action == "reverse_sort":
            existing = next((kw for kw in node.keywords if kw.arg == "reverse"), None)
            if existing:
                existing.value = ast.UnaryOp(op=ast.Not(), operand=existing.value)
            else:
                node.keywords.append(ast.keyword(arg="reverse", value=ast.Constant(value=True)))
        elif isinstance(node, ast.Call):
            node.args[edit.index] = _shift(node.args[edit.index], action)
        elif isinstance(node, ast.Slice) and node.upper:
            if action == "remove_offset" and isinstance(node.upper, ast.BinOp):
                node.upper = node.upper.left
            else:
                node.upper = _shift(node.upper, action)
    return ast.unparse(ast.fix_missing_locations(root)) + "\n"


def _shift(expr: ast.expr, action: str) -> ast.expr:
    return ast.BinOp(left=expr, op=ast.Add() if action.endswith("+1") else ast.Sub(), right=ast.Constant(value=1))


def _observe(
    code: str, inputs: list[str], cases: dict[str, str], end: float, trace: bool = False
) -> dict[str, Observation]:
    marks: dict[str, Observation] = {}
    # Baseline tracing is parallel. The scoring loop already compares three
    # variants in parallel, so submit only one case at a time for each variant.
    runs = python_cases(code, inputs, end, "draft", limit=1.5, driver=_TRACE if trace else "", width=3 if trace else 1)
    try:
        for inp in inputs:
            if time.monotonic() >= end:
                break
            try:
                cp, _ = next(runs)
                lines: set[int] = set()
                if trace:
                    for entry in cp.stderr.splitlines():
                        if entry.startswith("ORION_LINES "):
                            lines.update(int(v) for v in entry.split()[1:] if v.isdecimal() and len(v) < 8)
                actual = cp.stdout.strip()
                passed = cp.returncode == 0 and actual == cases[inp].strip()
                marks[inp] = Observation(passed, actual[:1024], cp.returncode != 0, frozenset(lines))
            except (OSError, TimeoutError, subprocess.TimeoutExpired, ValueError):
                marks[inp] = Observation(False, "", True)
                break
    finally:
        runs.close()
    return marks


def _rank(v: Variant, probes: list[str], cases: dict[str, str]) -> tuple[int, int, int, int]:
    # Partial outputs can distinguish two edits even if neither fixes a whole case.
    passed = matched = errors = 0
    for x in probes:
        mark = v.marks.get(x)
        if mark is None or mark.error:
            errors += 1
            continue
        passed += mark.passed
        want = cases[x].strip()[:1024].split()
        got = mark.actual.split()
        matched += sum(a == b for a, b in zip(want, got, strict=False)) - abs(len(want) - len(got))
    return passed, -errors, matched, -len(v.edits)


def _beam(variants: list[Variant], probes: list[str], cases: dict[str, str]) -> list[Variant]:
    unique = set()
    survivors = []
    for v in sorted(variants, key=lambda v: _rank(v, probes, cases), reverse=True):
        signature = tuple((m.error, m.actual) if (m := v.marks.get(x)) else None for x in probes)
        if signature in unique:
            continue
        unique.add(signature)
        survivors.append(v)
        if len(survivors) == 5:
            break
    return survivors


def _integer_solution(rows: list[list[int]], width: int) -> list[int] | None:
    """Unique consistent integer solution only. Up to three columns and eight samples."""
    system = [[Fraction(value) for value in row] for row in rows]
    for col in range(width):
        pivot = next((i for i in range(col, len(system)) if system[i][col]), None)
        if pivot is None:
            return None
        system[col], system[pivot] = system[pivot], system[col]
        scale = system[col][col]
        basis = [v / scale for v in system[col]]
        system[col] = basis
        for i, row in enumerate(system):
            if i != col and row[col]:
                system[i] = [a - row[col] * b for a, b in zip(row, basis, strict=True)]
    if any(row[-1] for row in system[width:]):
        return None
    if any(row[-1].denominator != 1 for row in system[:width]):
        return None
    return [int(row[-1]) for row in system[:width]]


def _parameter_edits(
    tree: ast.Module,
    initial: dict[str, Observation],
    cases: dict[str, str],
    budget: int,
    depth: int,
    end: float,
    seen: set[str],
    report: dict[str, Any],
) -> Variant | None:
    """Probe integer sensitivities. A local linear prediction is only a candidate for full replay."""
    if budget < 2 or len(initial) < 3 or time.monotonic() >= end:
        return None
    eligible = {
        child
        for node in ast.walk(tree)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult))
        for child in (node.left, node.right)
        if isinstance(child, ast.Constant) and type(child.value) is int and abs(child.value) <= 1_000_000_000
    }
    # Avoid changing input dimensions, indices, loop bounds or control-flow constants.
    for node in ast.walk(tree):
        if isinstance(node, (ast.Subscript, ast.Compare, ast.comprehension, ast.While, ast.For)) or (
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "range"
        ):
            eligible.difference_update(ast.walk(node))
    width = len(eligible)
    if not width or width > min(depth, budget - 1, len(initial) - 1):
        return None
    sites = [
        (i, n.lineno, int(n.value))
        for i, n in enumerate(ast.walk(tree))
        if isinstance(n, ast.Constant) and isinstance(n.value, int) and n in eligible
    ]
    keys = list(initial)
    # Spread probes across the input lengths. Always replay all examples before promotion.
    size = min(8, len(keys))
    sample = [keys[i * (len(keys) - 1) // (size - 1)] for i in range(size)]

    def scalar(text: str) -> int:
        text = text.strip()
        if len(text) > 32 or not text.removeprefix("-").isdecimal():
            raise ValueError("not a small integer")
        return int(text)

    try:
        if any(initial[x].error for x in sample):
            return None
        base = [scalar(initial[x].actual) for x in sample]
        targets = [scalar(cases[x]) for x in sample]
        if len(set(targets)) < 2 or targets == base:
            return None
        columns = []
        for site, line, value in sites:
            if time.monotonic() >= end:
                return None
            probe = Edit(site, "set_integer", line, 0, value + 1)
            src = render(tree, (probe,))
            report["tested"] += 1
            seen.add(src)
            marks = _observe(src, sample, cases, end)
            if len(marks) != size or any(m.error for m in marks.values()):
                return None
            if all(m.passed for m in marks.values()):
                return Variant((probe,), src, marks)
            columns.append([scalar(marks[x].actual) - base[i] for i, x in enumerate(sample)])
        delta = _integer_solution([[col[i] for col in columns] + [targets[i] - base[i]] for i in range(size)], width)
    except ValueError:
        return None
    if (
        not delta
        or not any(delta)
        or any(abs(v + d) > 1_000_000_000 for (_, _, v), d in zip(sites, delta, strict=True))
    ):
        return None
    edits = tuple(Edit(i, "set_integer", line, 0, v + d) for (i, line, v), d in zip(sites, delta, strict=True) if d)
    code = render(tree, edits)
    if code in seen or time.monotonic() >= end:
        return None
    seen.add(code)
    report["tested"] += 1
    return Variant(edits, code, {})


def repair(
    code: str, cases: dict[str, str], budget: int = 24, *, max_depth: int = 3, timeout: float = 45
) -> dict[str, Any]:
    """Budget counts distinct variants excluding the original. No calls to an LLM."""
    validate_comparison(cases, {})
    if (
        not isinstance(code, str)
        or not code.strip()
        or len(code) > 60000
        or type(budget) is not int
        or not 0 <= budget <= 96
        or type(max_depth) is not int
        or not 1 <= max_depth <= 3
    ):
        raise ValueError("Supply a trusted draft, 0..96 edits and depth 1..3")
    if sum(len(x) + len(y) for x, y in cases.items()) > 2_000_000:
        raise ValueError("Repair case budget exceeded")
    end = time.monotonic() + min(180, max(0.01, timeout))
    tree = ast.parse(code)
    if sum(1 for _ in ast.walk(tree)) > 4000:
        raise ValueError("Draft too large for structural search")
    inputs = sorted(cases, key=lambda x: (len(x), x))
    initial = _observe(code, inputs, cases, end, True)
    failures = [x for x in inputs if x in initial and not initial[x].passed]
    successes = [x for x in inputs if x in initial and initial[x].passed]
    report: dict[str, Any] = {
        "verified": False,
        "model_calls": 0,
        "final_code": code,
        "baseline_passed": len(successes),
        "cases": len(cases),
        "tested": 0,
        "edits": [],
        "rounds": [],
        "status": "no_repair",
        "counterexample": failures[0][:1000] if failures else None,
    }

    def promote(v: Variant) -> bool:
        if time.monotonic() >= end:
            return False
        result = verify(v.code, expected_outputs=cases, timeout=end - time.monotonic())
        if result["verified"]:
            report.update(
                verified=True,
                final_code=v.code,
                edits=[e.label() for e in v.edits],
                status="repaired" if v.edits else "already_passed",
                sha256=hashlib.sha256(v.code.encode()).hexdigest(),
                verification=result,
            )
            return True
        x = result.get("counterexample")
        if x in cases and x not in probes and len(probes) < 12:
            probes.append(x)
        return False

    # Include both a passing sentinel and diverse failures before spending a full replay.
    probes = list(dict.fromkeys(failures[:2] + failures[-1:] + successes[:1] + successes[-1:]))
    if len(initial) < len(inputs):
        report.update(status="deadline")
        return report
    if not failures:
        if not promote(Variant((), code, initial)):
            report.update(status="unstable_or_incomplete")
        return report
    edits = catalog(tree, initial)
    frontier = [Variant((), code, initial)]
    seen = {ast.unparse(tree) + "\n"}
    candidate = _parameter_edits(tree, initial, cases, budget, max_depth, end, seen, report)
    if candidate and promote(candidate):
        report["method"] = "integer_parameters"
        return report
    used: set[tuple[int, ...]] = set()
    indices = {edit: i for i, edit in enumerate(edits)}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for depth in range(1, max_depth + 1):
            remaining = budget - report["tested"]
            if remaining < 1 or time.monotonic() >= end or not frontier:
                break
            # Reserve part of the budget for composition. Interleave parent branches.
            share = 0.55 if depth == 1 else 0.7
            allowance = remaining if depth == max_depth else max(1, math.ceil(remaining * share))
            batch: list[Variant] = []
            # A diagonal schedule interleaves exploration with the strongest branch.
            schedule = sorted((i + 2 * rank, rank, i) for rank in range(len(frontier)) for i in range(len(edits)))
            for _, rank, idx in schedule:
                parent = frontier[rank]
                edit = edits[idx]
                if any(prev.site == edit.site for prev in parent.edits):
                    continue
                path = (*parent.edits, edit)
                key = tuple(sorted(indices[p] for p in path))
                if key in used:
                    continue
                used.add(key)
                source = render(tree, path)
                if source in seen:
                    continue
                seen.add(source)
                batch.append(Variant(path, source, {}))
                if len(batch) >= allowance or time.monotonic() >= end:
                    break
            if not batch:
                break
            trace = {"depth": depth, "tested": 0, "probes": len(probes), "best_passed": 0}
            report["rounds"].append(trace)
            for start in range(0, len(batch), 3):
                if time.monotonic() >= end:
                    break
                group = batch[start : start + 3]
                screen = list(probes)
                jobs = [pool.submit(_observe, v.code, screen, cases, end) for v in group]
                report["tested"] += len(jobs)
                trace["tested"] += len(jobs)
                for v, job in zip(group, jobs, strict=True):
                    v.marks = job.result()
                    passed = sum(m.passed for m in v.marks.values())
                    trace["best_passed"] = max(trace["best_passed"], passed)
                    if passed == len(screen) and promote(v):
                        return report
            frontier = _beam(batch, probes, cases)
    if time.monotonic() >= end:
        report["status"] = "deadline"
    return report
