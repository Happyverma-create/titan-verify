"""In-memory AST mutation harness verifying test suites kill boundary/operator mutants."""

from __future__ import annotations

import argparse
import ast
import copy
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from titan_verify.local_runner import _resolve_tool, build_low_priority_kwargs
from titan_verify.run_on_kaggle import is_excluded_dir

_EXTRA_COPY_SKIP: frozenset[str] = frozenset({"target", ".cargo", "coverage"})


@dataclass(frozen=True)
class MutantSpec:
    """Single AST mutation applied in memory to a Python source file."""

    mutant_id: int
    file: str
    line: int
    category: str
    description: str
    mutated_source: str


@dataclass(frozen=True)
class MutantOutcome:
    """Result of executing the test suite against one mutant."""

    mutant_id: int
    file: str
    line: int
    category: str
    description: str
    status: str  # "killed_by_test", "killed_by_timeout", "survived"
    killed: bool
    duration_ms: float
    output: str


@dataclass(frozen=True)
class MutationReport:
    """Aggregate report for a mutation verification run."""

    root: str
    total: int
    killed: int
    survived: int
    outcomes: tuple[MutantOutcome, ...]


@dataclass(frozen=True)
class _CandidateSite:
    node_path: tuple[tuple[str, int | None], ...]
    line: int
    category: str
    description: str
    kind: str  # "cmp_op", "bin_op", "constant"
    op_index: int = 0


def _is_docstring_stmt(parent: ast.AST, stmt: ast.AST, index: int) -> bool:
    return (
        index == 0
        and isinstance(parent, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
    )


def _is_main_guard(node: ast.If) -> bool:
    test = node.test
    if not isinstance(test, ast.Compare) or len(test.comparators) != 1:
        return False
    left = test.left
    right = test.comparators[0]
    return (
        isinstance(left, ast.Name)
        and left.id == "__name__"
        and isinstance(right, ast.Constant)
        and right.value == "__main__"
    )


def _collect_sites(tree: ast.Module) -> list[_CandidateSite]:
    sites: list[_CandidateSite] = []

    def _walk(node: ast.AST, path: tuple[tuple[str, int | None], ...]) -> None:
        if isinstance(node, ast.If) and _is_main_guard(node):
            return

        if isinstance(node, ast.Compare):
            for idx, op in enumerate(node.ops):
                if isinstance(op, ast.Lt):
                    sites.append(_CandidateSite(path, node.lineno, "compare_bound", "< -> <=", "cmp_op", idx))
                elif isinstance(op, ast.LtE):
                    sites.append(_CandidateSite(path, node.lineno, "compare_bound", "<= -> <", "cmp_op", idx))
                elif isinstance(op, ast.Gt):
                    sites.append(_CandidateSite(path, node.lineno, "compare_bound", "> -> >=", "cmp_op", idx))
                elif isinstance(op, ast.GtE):
                    sites.append(_CandidateSite(path, node.lineno, "compare_bound", ">= -> >", "cmp_op", idx))
                elif isinstance(op, ast.Eq):
                    sites.append(_CandidateSite(path, node.lineno, "compare_eq", "== -> !=", "cmp_op", idx))
                elif isinstance(op, ast.NotEq):
                    sites.append(_CandidateSite(path, node.lineno, "compare_eq", "!= -> ==", "cmp_op", idx))

        elif isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Add) and not (
                isinstance(node.left, ast.Constant) and isinstance(node.left.value, str)
            ) and not (
                isinstance(node.right, ast.Constant) and isinstance(node.right.value, str)
            ):
                sites.append(_CandidateSite(path, node.lineno, "arith", "+ -> -", "bin_op"))
            elif isinstance(node.op, ast.Sub):
                sites.append(_CandidateSite(path, node.lineno, "arith", "- -> +", "bin_op"))

        elif isinstance(node, ast.Constant):
            val = node.value
            if isinstance(val, int) and not isinstance(val, bool):
                new_val = 1 if val == 0 else val + 1
                sites.append(_CandidateSite(path, node.lineno, "constant", f"{val!r} -> {new_val!r}", "constant"))
            elif isinstance(val, float):
                new_f = 1.0 if val == 0.0 else val * 2.0
                sites.append(_CandidateSite(path, node.lineno, "constant", f"{val!r} -> {new_f!r}", "constant"))

        for field_name, child in ast.iter_fields(node):
            # Skip type annotations so mutations only target executable runtime logic.
            if field_name in {"annotation", "returns", "type_comment"}:
                continue
            if isinstance(child, list):
                for idx, item in enumerate(child):
                    if isinstance(item, ast.AST) and not _is_docstring_stmt(node, item, idx):
                        _walk(item, (*path, (field_name, idx)))
            elif isinstance(child, ast.AST):
                _walk(child, (*path, (field_name, None)))

    _walk(tree, ())
    return sites


def _locate_node(root: ast.AST, path: tuple[tuple[str, int | None], ...]) -> ast.AST:
    cur: object = root
    for field_name, idx in path:
        cur = getattr(cur, field_name)
        if idx is not None:
            if not isinstance(cur, list):
                raise TypeError(f"Expected list for AST field {field_name!r}")
            cur = cur[idx]
    if not isinstance(cur, ast.AST):
        raise TypeError(f"Expected AST node at path {path!r}")
    return cur


def _apply_site(tree: ast.Module, site: _CandidateSite) -> ast.Module:
    mutated = copy.deepcopy(tree)
    target = _locate_node(mutated, site.node_path)

    if site.kind == "cmp_op" and isinstance(target, ast.Compare):
        op = target.ops[site.op_index]
        if isinstance(op, ast.Lt):
            target.ops[site.op_index] = ast.LtE()
        elif isinstance(op, ast.LtE):
            target.ops[site.op_index] = ast.Lt()
        elif isinstance(op, ast.Gt):
            target.ops[site.op_index] = ast.GtE()
        elif isinstance(op, ast.GtE):
            target.ops[site.op_index] = ast.Gt()
        elif isinstance(op, ast.Eq):
            target.ops[site.op_index] = ast.NotEq()
        elif isinstance(op, ast.NotEq):
            target.ops[site.op_index] = ast.Eq()
    elif site.kind == "bin_op" and isinstance(target, ast.BinOp):
        if isinstance(target.op, ast.Add):
            target.op = ast.Sub()
        elif isinstance(target.op, ast.Sub):
            target.op = ast.Add()
    elif site.kind == "constant" and isinstance(target, ast.Constant):
        val = target.value
        if isinstance(val, int) and not isinstance(val, bool):
            target.value = 1 if val == 0 else val + 1
        elif isinstance(val, float):
            target.value = 1.0 if val == 0.0 else val * 2.0

    ast.fix_missing_locations(mutated)
    return mutated


def _select_stratified(sites: Sequence[_CandidateSite], max_count: int) -> list[_CandidateSite]:
    if max_count <= 0:
        return list(sites)
    """Select up to ``max_count`` sites evenly across operator categories."""
    if max_count <= 0 or not sites:
        return []
    buckets: dict[str, list[_CandidateSite]] = {
        "compare_bound": [],
        "compare_eq": [],
        "arith": [],
        "constant": [],
    }
    for site in sites:
        buckets.setdefault(site.category, []).append(site)

    selected: list[_CandidateSite] = []
    order = ("compare_bound", "arith", "compare_eq", "constant")
    while len(selected) < max_count:
        progressed = False
        for key in order:
            bucket = buckets[key]
            if bucket:
                selected.append(bucket.pop(0))
                progressed = True
                if len(selected) >= max_count:
                    break
        if not progressed:
            break
    return selected


def generate_mutants(
    source: str,
    rel_path: str,
    max_mutants: int = 5,
    start_id: int = 1,
) -> list[MutantSpec]:
    """Generate targeted AST mutants in memory for ``source``."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    sites = _collect_sites(tree)
    chosen = _select_stratified(sites, max_mutants * 2)
    mutants: list[MutantSpec] = []
    seen_sources: set[str] = {source}
    next_id = start_id

    for site in chosen:
        if len(mutants) >= max_mutants:
            break
        mutated_tree = _apply_site(tree, site)
        mutated_src = ast.unparse(mutated_tree) + "\n"
        if mutated_src in seen_sources:
            continue
        try:
            compile(mutated_src, "<mutant>", "exec")
        except SyntaxError:
            continue
        seen_sources.add(mutated_src)
        mutants.append(
            MutantSpec(
                mutant_id=next_id,
                file=rel_path,
                line=site.line,
                category=site.category,
                description=site.description,
                mutated_source=mutated_src,
            )
        )
        next_id += 1
    return mutants


def _discover_source_files(root: Path, target_files: Sequence[Path] | None) -> list[Path]:
    if target_files:
        resolved: list[Path] = []
        for raw in target_files:
            candidate = raw if raw.is_absolute() else (root / raw)
            resolved_path = candidate.resolve()
            if resolved_path.is_dir():
                resolved.extend(_discover_source_files(resolved_path, None))
            elif resolved_path.is_file() and resolved_path.suffix == ".py":
                resolved.append(resolved_path)
        return sorted(set(resolved))

    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if not is_excluded_dir(d) and d not in _EXTRA_COPY_SKIP and d != "tests"
        )
        for name in sorted(filenames):
            if not name.endswith(".py") or name.startswith("test_") or name.endswith("_test.py"):
                continue
            if name in {"setup.py", "install.py", "__init__.py"}:
                continue
            full = Path(dirpath) / name
            if not full.is_symlink():
                found.append(full)
    return found


def select_project_mutants(
    root: Path,
    target_files: Sequence[Path] | None = None,
    count: int = 25,
) -> list[MutantSpec]:
    """Select up to ``count`` mutants spread across target files in ``root``."""
    resolved_root = root.resolve()
    files = _discover_source_files(resolved_root, target_files)
    if not files:
        return []

    per_file: list[list[MutantSpec]] = []
    for fpath in files:
        rel = fpath.relative_to(resolved_root).as_posix()
        src = fpath.read_text(encoding="utf-8", errors="replace")
        file_mutants = generate_mutants(src, rel, max_mutants=count)
        if file_mutants:
            per_file.append(file_mutants)

    selected: list[MutantSpec] = []
    idx = 0
    while len(selected) < count:
        progressed = False
        for group in per_file:
            if idx < len(group):
                m = group[idx]
                selected.append(
                    MutantSpec(
                        mutant_id=len(selected) + 1,
                        file=m.file,
                        line=m.line,
                        category=m.category,
                        description=m.description,
                        mutated_source=m.mutated_source,
                    )
                )
                progressed = True
                if len(selected) >= count:
                    break
        if not progressed:
            break
        idx += 1
    return selected


def _copy_ignore(_dir: str, names: list[str]) -> set[str]:
    return {n for n in names if is_excluded_dir(n) or n in _EXTRA_COPY_SKIP}


def _find_matching_test_files(workspace: Path, target_rel_files: set[str]) -> list[str]:
    """Find test files matching target module stems for fast targeted execution."""
    stems = {Path(rel).stem for rel in target_rel_files}
    matched: list[str] = []
    for path in sorted(workspace.rglob("*.py")):
        if any(part in {".git", ".venv", "venv", "__pycache__"} for part in path.parts):
            continue
        name = path.name
        if not (name.startswith("test_") or name.endswith("_test.py")):
            continue
        if any(stem in name for stem in stems):
            matched.append(path.relative_to(workspace).as_posix())
    return matched


def run_mutation_suite(
    root: Path,
    target_files: Sequence[Path] | None = None,
    *,
    count: int = 25,
    timeout_secs: float = 5.0,
    test_cmd: Sequence[str] | None = None,
    test_paths: Sequence[str] | None = None,
) -> MutationReport:
    """Copy ``root`` to a temp workspace, run each mutant under ``pytest -x -q``, and report kills."""
    resolved_root = root.resolve()
    mutants = select_project_mutants(resolved_root, target_files=target_files, count=count)
    if not mutants:
        raise ValueError(f"No mutation candidates found under {resolved_root}")

    prio_kwargs = build_low_priority_kwargs()
    outcomes: list[MutantOutcome] = []

    with tempfile.TemporaryDirectory(prefix="titan_mutate_") as tmpdir:
        workspace = Path(tmpdir) / "ws"
        shutil.copytree(resolved_root, workspace, ignore=_copy_ignore, symlinks=False)

        if test_cmd is not None:
            base_cmd = list(test_cmd)
        else:
            pytest_bin = _resolve_tool(resolved_root, "pytest") or [sys.executable, "-m", "pytest"]
            if test_paths:
                extra_tests = list(test_paths)
            elif target_files:
                extra_tests = _find_matching_test_files(workspace, {m.file for m in mutants})
            else:
                extra_tests = []
            base_cmd = [*pytest_bin, "-x", "-q", *extra_tests]

        env = os.environ.copy()
        prev_pypath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{workspace}{os.pathsep}{prev_pypath}" if prev_pypath else str(workspace)
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        # Verify baseline passes within timeout so slow unmutated suites cannot mask survivors as timeout kills.
        try:
            baseline = subprocess.run(  # nosec B603
                base_cmd,
                cwd=workspace,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_secs,
                **prio_kwargs,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"Baseline test command exceeded {timeout_secs:.1f}s timeout; pass --tests or increase --timeout."
            ) from exc
        if baseline.returncode != 0:
            detail = (baseline.stdout or baseline.stderr).strip()[:500]
            raise RuntimeError(f"Baseline test suite failed on unmutated code: {detail}")

        # Restore original file text after each mutant so one temp copy serves all mutants.
        originals: dict[str, bytes] = {}
        for m in mutants:
            target_file = workspace / m.file
            if m.file not in originals:
                originals[m.file] = target_file.read_bytes()

        for m in mutants:
            target_file = workspace / m.file
            target_file.write_text(m.mutated_source, encoding="utf-8")
            t0 = time.perf_counter()
            try:
                proc = subprocess.run(  # nosec B603
                    base_cmd,
                    cwd=workspace,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=timeout_secs,
                    **prio_kwargs,
                )
                dur = (time.perf_counter() - t0) * 1000.0
                killed = proc.returncode != 0
                status = "killed_by_test" if killed else "survived"
                out = (proc.stdout or proc.stderr).strip()
            except subprocess.TimeoutExpired:
                dur = (time.perf_counter() - t0) * 1000.0
                killed = True
                status = "killed_by_timeout"
                out = f"Timed out after {timeout_secs:.1f}s"
            finally:
                target_file.write_bytes(originals[m.file])

            outcomes.append(
                MutantOutcome(
                    mutant_id=m.mutant_id,
                    file=m.file,
                    line=m.line,
                    category=m.category,
                    description=m.description,
                    status=status,
                    killed=killed,
                    duration_ms=round(dur, 2),
                    output=out[:1000],
                )
            )

    killed_count = sum(1 for o in outcomes if o.killed)
    survived_count = len(outcomes) - killed_count
    return MutationReport(
        root=str(resolved_root),
        total=len(outcomes),
        killed=killed_count,
        survived=survived_count,
        outcomes=tuple(outcomes),
    )


def build_parser() -> argparse.ArgumentParser:
    """Build CLI parser for ``titan-mutate``."""
    parser = argparse.ArgumentParser(
        description="Run in-memory AST mutants in an isolated temp workspace against pytest."
    )
    parser.add_argument(
        "targets",
        nargs="*",
        type=Path,
        help="Optional root directory and/or Python target files.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Workspace root directory (inferred automatically if omitted).",
    )
    parser.add_argument(
        "--tests",
        nargs="*",
        default=None,
        help="Optional test paths relative to workspace root passed to pytest.",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=25,
        help="Number of AST mutants to generate and test (default: 25; 0 = all).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        help="Per-mutant pytest timeout in seconds (default: 5.0).",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ``titan-mutate``."""
    args = build_parser().parse_args(argv)
    if args.root is not None:
        ws_root = args.root
        target_files = list(args.targets) if args.targets else None
    elif len(args.targets) == 1 and args.targets[0].is_dir():
        ws_root = args.targets[0]
        target_files = None
    elif args.targets:
        ws_root = Path(".")
        target_files = list(args.targets)
    else:
        ws_root = Path(".")
        target_files = None

    report = run_mutation_suite(
        ws_root,
        target_files=target_files,
        count=args.count,
        timeout_secs=args.timeout,
        test_paths=args.tests,
    )
    if args.json:
        print(
            json.dumps(
                {
                    "root": report.root,
                    "total": report.total,
                    "killed": report.killed,
                    "survived": report.survived,
                    "outcomes": [asdict(o) for o in report.outcomes],
                },
                indent=2,
            )
        )
    else:
        print(f"titan-mutate: killed {report.killed}/{report.total} mutants (survived={report.survived})")
        for outcome in report.outcomes:
            print(
                f"  #{outcome.mutant_id} [{outcome.status.upper()}] "
                f"{outcome.file}:{outcome.line} ({outcome.description}) {outcome.duration_ms:.1f}ms"
            )
    return 0 if report.survived == 0 and report.total > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
