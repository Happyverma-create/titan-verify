"""Local-first polyglot verification runner with low-priority scheduling and Kaggle fallback."""

from __future__ import annotations

import argparse
import ast
import contextlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess  # nosec B404
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from titan_verify.run_on_kaggle import KaggleJobResult, is_excluded_dir, run_kaggle_job

_EXTRA_SKIP_DIRS: frozenset[str] = frozenset({"target", ".cargo", "coverage", "vendor"})
_ENV_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")

_SQL_FROM_RE = re.compile(
    r"""\bFROM[ \t]+([A-Za-z_"][A-Za-z0-9_."$]*)(?:[ \t]+(?:AS[ \t]+)?([A-Za-z_][A-Za-z0-9_]*))?""",
    re.IGNORECASE,
)
_SQL_JOIN_RE = re.compile(
    r"""\b(?:INNER|LEFT|RIGHT|FULL|CROSS)?[ \t]*(?:OUTER[ \t]+)?JOIN[ \t]+([A-Za-z_"][A-Za-z0-9_."$]*)(?:[ \t]+(?:AS[ \t]+)?([A-Za-z_][A-Za-z0-9_]*))?""",
    re.IGNORECASE,
)
_SQL_GROUP_BY_RE = re.compile(
    r"""\bGROUP[ \t]+BY[ \t]+([^\n;]+?)(?=\bHAVING\b|\bORDER\b|\bLIMIT\b|;|$)""",
    re.IGNORECASE | re.DOTALL,
)
_SQL_DISTINCT_RE = re.compile(r"""\bSELECT[ \t]+DISTINCT\b""", re.IGNORECASE)
_SQL_CREATE_VIEW_RE = re.compile(
    r"""^\s*CREATE[ \t]+(?:OR[ \t]+REPLACE[ \t]+)?(?:TEMP(?:ORARY)?[ \t]+)?VIEW[ \t]+(?:IF[ \t]+NOT[ \t]+EXISTS[ \t]+)?([A-Za-z_"][A-Za-z0-9_."$]*)[ \t]+AS[ \t]+(.+)$""",
    re.IGNORECASE | re.DOTALL,
)
_SQL_JOIN_EQ_RE = re.compile(
    r"""([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)""",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class StackDetection:
    """Detected language stacks and source files inside a workspace."""

    stacks: tuple[str, ...]
    python_files: tuple[Path, ...]
    ts_js_files: tuple[Path, ...]
    c_cpp_files: tuple[Path, ...]
    rust_files: tuple[Path, ...]
    sql_files: tuple[Path, ...]
    go_files: tuple[Path, ...] = ()


@dataclass(frozen=True)
class CheckStepResult:
    """Outcome of a single local verification step."""

    name: str
    stack: str
    status: str  # "passed", "failed", "missing_tool", "timeout"
    returncode: int
    duration_ms: float
    output: str


@dataclass(frozen=True)
class LocalRunReport:
    """Summary of a local-first verification run and any cloud burst."""

    root: str
    stacks: tuple[str, ...]
    steps: tuple[CheckStepResult, ...]
    bursted_to_cloud: bool
    burst_reason: str | None
    cloud_result: KaggleJobResult | None
    nice_applied: bool
    cpu_affinity: tuple[int, ...] | None
    elapsed_ms: float

    @property
    def ok(self) -> bool:
        """True when checks succeeded locally or via cloud burst."""
        if self.bursted_to_cloud:
            return self.cloud_result is not None and self.cloud_result.returncode == 0
        return all(step.status == "passed" for step in self.steps)


def compute_half_cores(
    cpu_count: int | None = None,
    available_cores: Sequence[int] | None = None,
) -> tuple[int, ...]:
    """Select ``max(1, total // 2)`` cores to keep desktop sessions responsive."""
    if available_cores is not None and len(available_cores) > 0:
        ordered = sorted(set(available_cores))
        keep = max(1, len(ordered) // 2)
        return tuple(ordered[:keep])

    total = cpu_count if cpu_count is not None else (os.cpu_count() or 1)
    total = max(1, total)
    keep = max(1, total // 2)
    return tuple(range(keep))


def _resolve_current_affinity() -> tuple[int, ...] | None:
    get_aff = getattr(os, "sched_getaffinity", None)
    if get_aff is None:
        return None
    try:
        current = sorted(get_aff(0))
        return compute_half_cores(available_cores=current)
    except OSError:
        return compute_half_cores()


def build_low_priority_kwargs(
    os_name: str | None = None,
    cpu_count: int | None = None,
) -> dict[str, Any]:
    """Build subprocess priority/affinity arguments safely for POSIX and Windows."""
    resolved_os = os.name if os_name is None else os_name
    if resolved_os == "nt":
        flag = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        return {"creationflags": flag} if flag else {}

    cores = compute_half_cores(cpu_count=cpu_count) if cpu_count is not None else _resolve_current_affinity()
    if cores is None:
        cores = compute_half_cores()
    core_set = set(cores)

    def _preexec() -> None:
        nice_fn = getattr(os, "nice", None)
        if nice_fn is not None:
            with contextlib.suppress(OSError):
                nice_fn(19)
        set_aff = getattr(os, "sched_setaffinity", None)
        if set_aff is not None:
            with contextlib.suppress(OSError):
                set_aff(0, core_set)

    return {"preexec_fn": _preexec}


def _resolve_tool(root: Path, tool: str) -> list[str] | None:
    """Resolve CLI binary from project venv, active interpreter, node_modules, or PATH."""
    exe_suffix = ".exe" if os.name == "nt" else ""
    venv_subdir = "Scripts" if os.name == "nt" else "bin"
    candidates = [
        root / ".venv" / venv_subdir / f"{tool}{exe_suffix}",
        root / "venv" / venv_subdir / f"{tool}{exe_suffix}",
        root / "node_modules" / ".bin" / (f"{tool}.cmd" if os.name == "nt" else tool),
        Path(sys.executable).parent / f"{tool}{exe_suffix}",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return [str(candidate)]

    found = shutil.which(tool)
    if found:
        return [found]

    if tool in {"pytest", "ruff", "mypy", "bandit"} and importlib.util.find_spec(tool) is not None:
        return [sys.executable, "-m", tool]
    return None


def _resolve_project_python(root: Path) -> str:
    venv_subdir = "Scripts" if os.name == "nt" else "bin"
    exe = "python.exe" if os.name == "nt" else "python"
    for venv_name in (".venv", "venv"):
        candidate = root / venv_name / venv_subdir / exe
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def detect_stacks(root: Path) -> StackDetection:
    """Walk ``root`` once to detect Python, Go, TS/JS, C/C++, Rust, and SQL stacks."""
    resolved = root.resolve()
    py_files: list[Path] = []
    go_files: list[Path] = []
    ts_js_files: list[Path] = []
    c_cpp_files: list[Path] = []
    rust_files: list[Path] = []
    sql_files: list[Path] = []

    for dirpath, dirnames, filenames in os.walk(resolved, topdown=True, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if not is_excluded_dir(d) and d not in _EXTRA_SKIP_DIRS
        )
        for name in sorted(filenames):
            full = Path(dirpath) / name
            if full.is_symlink():
                continue
            ext = full.suffix.lower()
            if ext in {".py", ".pyi"}:
                py_files.append(full)
            elif ext == ".go":
                go_files.append(full)
            elif ext in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}:
                ts_js_files.append(full)
            elif ext in {".c", ".cc", ".cpp", ".cxx"}:
                c_cpp_files.append(full)
            elif ext == ".rs":
                rust_files.append(full)
            elif ext == ".sql":
                sql_files.append(full)

    stacks: list[str] = []
    if py_files or (resolved / "pyproject.toml").is_file():
        stacks.append("python")
    if go_files or (resolved / "go.mod").is_file():
        stacks.append("go")
    if ts_js_files or (resolved / "package.json").is_file() or (resolved / "tsconfig.json").is_file():
        stacks.append("ts_js")
    if c_cpp_files:
        stacks.append("c_cpp")
    if rust_files or (resolved / "Cargo.toml").is_file():
        stacks.append("rust")
    if sql_files:
        stacks.append("sql")

    return StackDetection(
        stacks=tuple(stacks),
        python_files=tuple(py_files),
        ts_js_files=tuple(ts_js_files),
        c_cpp_files=tuple(c_cpp_files),
        rust_files=tuple(rust_files),
        sql_files=tuple(sql_files),
        go_files=tuple(go_files),
    )


def _split_sql_statements(sql_text: str) -> list[str]:
    """Split SQL text into complete executable statements using sqlite3's parser."""
    statements: list[str] = []
    buf: list[str] = []
    for line in sql_text.splitlines(keepends=True):
        stripped = line.strip()
        if not buf and (not stripped or stripped.startswith("--")):
            continue
        buf.append(line)
        candidate = "".join(buf)
        if sqlite3.complete_statement(candidate):
            cleaned = candidate.strip()
            if cleaned:
                statements.append(cleaned)
            buf.clear()
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _strip_sql_comments(stmt: str) -> str:
    stmt = re.sub(r"/\*.*?\*/", " ", stmt, flags=re.DOTALL)
    stmt = re.sub(r"--[^\n]*", " ", stmt)
    return stmt.strip()


def _extract_group_by_cols(stmt: str) -> list[str]:
    match = _SQL_GROUP_BY_RE.search(stmt)
    if not match:
        return []
    raw_cols = match.group(1).split(",")
    cols: list[str] = []
    for col in raw_cols:
        name = col.strip().split()[0].strip('"').rsplit(".", 1)[-1]
        if name:
            cols.append(name.lower())
    return cols


_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _quote_sqlite_ident(raw: str) -> str:
    cleaned = raw.strip().strip('"').rsplit(".", 1)[-1]
    if not _SAFE_IDENT_RE.match(cleaned):
        raise ValueError(f"Unsafe SQL identifier: {raw!r}")
    return f'"{cleaned}"'


def _count_table_rows(conn: sqlite3.Connection, table: str) -> int:
    q_table = _quote_sqlite_ident(table)
    sql = "SELECT COUNT(*) FROM " + q_table  # nosec B608
    row = conn.execute(sql).fetchone()
    return int(row[0]) if row else 0


def _audit_select_in_memory(
    conn: sqlite3.Connection,
    select_stmt: str,
    sql_label: str,
) -> list[str]:
    """Run a SELECT statement in sqlite3 and check duplicate-join fan-out and NULL grain."""
    issues: list[str] = []
    cleaned = _strip_sql_comments(select_stmt)
    cursor = conn.execute(cleaned)
    rows = cursor.fetchall()
    col_names = [desc[0].lower() for desc in (cursor.description or ())]

    group_cols = _extract_group_by_cols(cleaned)
    has_distinct = bool(_SQL_DISTINCT_RE.search(cleaned))
    joins = _SQL_JOIN_RE.findall(cleaned)
    from_match = _SQL_FROM_RE.search(cleaned)

    # Check NULL grain on GROUP BY keys or primary identifier columns.
    grain_indices: list[int] = []
    for idx, cname in enumerate(col_names):
        if cname in group_cols or (not group_cols and (cname == "id" or cname.endswith("_id")) and idx == 0):
            grain_indices.append(idx)

    for idx in grain_indices:
        if any(row[idx] is None for row in rows):
            issues.append(f"{sql_label}: NULL grain detected in column '{col_names[idx]}'")

    if joins and not group_cols and not has_distinct and from_match is not None:
        base_table = from_match.group(1).strip('"')
        try:
            base_count = _count_table_rows(conn, base_table)
        except (sqlite3.Error, ValueError):
            base_count = 0

        if base_count > 0 and len(rows) > base_count:
            issues.append(
                f"{sql_label}: duplicate-join fan-out detected ({len(rows)} rows > {base_count} base rows in '{base_table}')"
            )
        elif base_count == 0:
            # Empty schema fixture: test fan-out under duplicate right-side join keys.
            fanout_issue = _probe_empty_join_fanout(conn, cleaned, base_table, joins, sql_label)
            if fanout_issue:
                issues.append(fanout_issue)

    return issues


def _probe_empty_join_fanout(
    conn: sqlite3.Connection,
    select_stmt: str,
    base_table: str,
    joins: list[tuple[str, str]],
    sql_label: str,
) -> str | None:
    """Seed minimal synthetic rows into empty tables to detect unguarded join multiplication."""
    eq_pairs = _SQL_JOIN_EQ_RE.findall(select_stmt)
    if not eq_pairs:
        return None
    alias_to_table: dict[str, str] = {}
    from_match = _SQL_FROM_RE.search(select_stmt)
    if from_match:
        t_name = from_match.group(1).strip('"')
        alias_to_table[(from_match.group(2) or t_name).lower()] = t_name
    for t_raw, a_raw in joins:
        t_name = t_raw.strip('"')
        alias_to_table[(a_raw or t_name).lower()] = t_name

    # Seed into a savepoint so schema inspection stays isolated.
    conn.execute("SAVEPOINT titan_fanout_probe")
    try:
        seeded: set[str] = set()
        for left_a, left_col, right_a, right_col in eq_pairs:
            lt = alias_to_table.get(left_a.lower())
            rt = alias_to_table.get(right_a.lower())
            if not lt or not rt:
                continue
            if lt not in seeded:
                with contextlib.suppress(sqlite3.Error, ValueError):
                    q_lt, q_lc = _quote_sqlite_ident(lt), _quote_sqlite_ident(left_col)
                    conn.execute("INSERT INTO " + q_lt + " (" + q_lc + ") VALUES (1), (2)")  # nosec B608
                seeded.add(lt)
            if rt not in seeded:
                with contextlib.suppress(sqlite3.Error, ValueError):
                    q_rt, q_rc = _quote_sqlite_ident(rt), _quote_sqlite_ident(right_col)
                    conn.execute("INSERT INTO " + q_rt + " (" + q_rc + ") VALUES (1), (1)")  # nosec B608
                seeded.add(rt)

        base_cnt = _count_table_rows(conn, base_table)
        out_rows = conn.execute(select_stmt).fetchall()
        if base_cnt > 0 and len(out_rows) > base_cnt:
            return (
                f"{sql_label}: unguarded join fan-out on empty schema ({len(out_rows)} rows > {base_cnt} base rows)"
            )
    except (sqlite3.Error, ValueError):
        return None
    finally:
        conn.execute("ROLLBACK TO SAVEPOINT titan_fanout_probe")
        conn.execute("RELEASE SAVEPOINT titan_fanout_probe")
    return None


def _synthesize_standalone_select_tables(conn: sqlite3.Connection, stmt: str) -> None:
    """Create minimal in-memory tables if a standalone SELECT references undefined tables."""
    existing = {
        row[0].lower()
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()
    }
    tables: list[str] = []
    from_m = _SQL_FROM_RE.search(stmt)
    if from_m:
        tables.append(from_m.group(1).strip('"'))
    for j_tbl, _ in _SQL_JOIN_RE.findall(stmt):
        tables.append(j_tbl.strip('"'))

    alias_map: dict[str, str] = {}
    if from_m:
        t_n = from_m.group(1).strip('"')
        alias_map[(from_m.group(2) or t_n).lower()] = t_n
    for j_tbl, j_alias in _SQL_JOIN_RE.findall(stmt):
        t_n = j_tbl.strip('"')
        alias_map[(j_alias or t_n).lower()] = t_n

    cols_by_table: dict[str, set[str]] = {t: {"id"} for t in tables}
    for la, lc, ra, rc in _SQL_JOIN_EQ_RE.findall(stmt):
        if la.lower() in alias_map:
            cols_by_table.setdefault(alias_map[la.lower()], set()).add(lc)
        if ra.lower() in alias_map:
            cols_by_table.setdefault(alias_map[ra.lower()], set()).add(rc)

    for tbl in tables:
        if tbl.lower() in existing:
            continue
        cols = sorted(cols_by_table.get(tbl, {"id"}))
        col_defs = ", ".join(f'"{c}" INTEGER' for c in cols)
        conn.execute(f'CREATE TABLE "{tbl}" ({col_defs})')


def check_sql_file(sql_path: Path) -> tuple[bool, str]:
    """Validate SQL statements in-memory via ``sqlite3`` for fan-out and NULL grain."""
    text = sql_path.read_text(encoding="utf-8", errors="replace")
    statements = _split_sql_statements(text)
    if not statements:
        return True, f"{sql_path.name}: empty"

    conn = sqlite3.connect(":memory:")
    issues: list[str] = []
    try:
        for stmt in statements:
            cleaned = _strip_sql_comments(stmt)
            if not cleaned:
                continue
            upper = cleaned.lstrip().upper()
            view_match = _SQL_CREATE_VIEW_RE.match(cleaned)
            if view_match is not None:
                conn.execute(cleaned)
                issues.extend(_audit_select_in_memory(conn, view_match.group(2), sql_path.name))
                continue
            if upper.startswith("SELECT") or upper.startswith("WITH"):
                _synthesize_standalone_select_tables(conn, cleaned)
                issues.extend(_audit_select_in_memory(conn, cleaned, sql_path.name))
                continue
            conn.execute(cleaned)
    except sqlite3.Error as exc:
        return False, f"{sql_path.name}: sqlite3 error: {exc}"
    finally:
        conn.close()

    if issues:
        return False, "; ".join(issues)
    return True, f"{sql_path.name}: ok"


def check_sql_directory(sql_files: Sequence[Path]) -> CheckStepResult:
    """Run in-memory ``sqlite3`` checks over all discovered ``.sql`` files."""
    t0 = time.perf_counter()
    failures: list[str] = []
    notes: list[str] = []
    for sql_file in sql_files:
        ok, msg = check_sql_file(sql_file)
        notes.append(msg)
        if not ok:
            failures.append(msg)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return CheckStepResult(
        name="sqlite3_audit",
        stack="sql",
        status="failed" if failures else "passed",
        returncode=1 if failures else 0,
        duration_ms=round(elapsed_ms, 2),
        output="\n".join(failures if failures else notes),
    )


def _run_subprocess(
    cmd: list[str],
    *,
    cwd: Path,
    timeout: float,
    env: dict[str, str],
    prio_kwargs: dict[str, Any],
) -> tuple[int, str, bool, float]:
    """Execute a command with nice/affinity kwargs and timeout guard."""
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(  # nosec B603
            cmd,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            **prio_kwargs,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        combined = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
        return proc.returncode, combined, False, elapsed_ms
    except subprocess.TimeoutExpired as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        return 124, out or f"Command timed out after {timeout:.1f}s", True, elapsed_ms


def _python_targets(root: Path, py_files: Sequence[Path]) -> tuple[list[str], list[str]]:
    """Compute mypy and bandit target arguments matching project layout."""
    has_tests = (root / "tests").is_dir()
    pkg_dirs = sorted(
        {
            p.relative_to(root).parts[0]
            for p in py_files
            if len(p.relative_to(root).parts) > 1 and p.relative_to(root).parts[0] != "tests"
        }
    )
    mypy_targets = [*pkg_dirs, *(["tests"] if has_tests else [])]
    if not mypy_targets:
        mypy_targets = [str(p.relative_to(root)) for p in py_files]

    bandit_targets = pkg_dirs or [
        str(p.relative_to(root))
        for p in py_files
        if not p.name.startswith("test_") and not p.name.endswith("_test.py")
    ]
    return mypy_targets, bandit_targets


def python_test_files(root: Path, files: Sequence[Path]) -> tuple[list[Path], list[Path]]:
    """Separate framework tests from executable scripts without importing user code."""
    suites = []
    scripts = []
    for file in files:
        rel = file.relative_to(root)
        named = file.name.startswith("test_") or file.name.endswith("_test.py")
        if file.suffix != ".py" or not (named or "tests" in rel.parts) or file.name in ("__init__.py", "conftest.py"):
            continue
        try:
            tree = ast.parse(file.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeError):
            suites.append(file)
            continue
        main = False
        executable = False
        framework = False
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name.startswith(("test_", "Test")) or (
                    isinstance(node, ast.ClassDef)
                    and any(ast.unparse(base).endswith("TestCase") for base in node.bases)
                ):
                    framework = True
            elif isinstance(node, ast.If) and "__name__" in ast.unparse(node.test):
                main = True
            elif isinstance(node, ast.Assert) or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)):
                executable = True
        if framework or (named and not (executable or main)):
            suites.append(file)
        elif main or (named and executable):
            scripts.append(file)
    return suites, scripts


def cpp_flags(root: Path, src: Path) -> list[str]:
    """Read only the language standard, defines and include paths from build metadata."""
    is_c = src.suffix == ".c"
    flags = []
    standard = ""
    for db in (root / "compile_commands.json", root / "build" / "compile_commands.json"):
        if not db.is_file():
            continue
        try:
            for entry in json.loads(db.read_text(encoding="utf-8")):
                base = root / entry.get("directory", ".")
                if (base / entry["file"]).resolve() != src.resolve():
                    continue
                args = iter(entry.get("arguments") or shlex.split(entry.get("command", "")))
                for arg in args:
                    if re.fullmatch(r"-std=(?:gnu|c)(?:\+\+)?(?:98|03|11|14|17|18|20|23|26|2a|2b|2c)", arg):
                        standard = arg
                    elif arg in ("-I", "-isystem"):
                        flags.extend([arg, str(base / next(args))])
                    elif arg.startswith("-I") and len(arg) > 2:
                        flags.append("-I" + str(base / arg[2:]))
                    elif arg.startswith(("-D", "-U")) and len(arg) > 2:
                        flags.append(arg)
                break
        except (ValueError, AttributeError, TypeError, KeyError, OSError, StopIteration):
            continue
        if standard:
            break
    if not is_c and not standard:
        cmake = root / "CMakeLists.txt"
        text = cmake.read_text(errors="replace") if cmake.is_file() else ""
        match = re.search(
            r"(?i)(?:C(?:MAKE_)?XX_STANDARD\s+|CMAKE_CXX_STANDARD\s+|cxx_std_)(\d+)", re.sub(r"#[^\n]*", "", text)
        )
        modern = re.search(
            r"#\s*include\s*<(?:expected|print|mdspan|stacktrace|flat_map)>|std::(?:expected|print|println|to_underlying|ranges::to)\b",
            src.read_text(errors="replace"),
        )
        standard = "-std=c++" + (match[1] if match else "23" if modern else "20")
    return [
        standard or "-std=c17",
        *flags,
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic",
        "-fsanitize=address,undefined",
        "-fno-sanitize-recover=all",
        "-fno-omit-frame-pointer",
    ]


def _plan_stack_commands(root: Path, detected: StackDetection) -> list[tuple[str, str, list[str] | None, list[str]]]:
    """Return list of (step_name, stack, resolved_cmd_or_None, args) for detected stacks."""
    planned: list[tuple[str, str, list[str] | None, list[str]]] = []

    if "python" in detected.stacks and detected.python_files:
        mypy_targets, bandit_targets = _python_targets(root, detected.python_files)
        planned.append(("ruff", "python", _resolve_tool(root, "ruff"), ["check", "."]))
        if mypy_targets:
            planned.append(("mypy", "python", _resolve_tool(root, "mypy"), ["--strict", *mypy_targets]))
        if bandit_targets:
            bandit_args = ["-r", *bandit_targets, "-q"]
            planned.append(("bandit", "python", _resolve_tool(root, "bandit"), bandit_args))
        suites, scripts = python_test_files(root, detected.python_files)
        if suites:
            pytest_cmd = _resolve_tool(root, "pytest")
            if pytest_cmd:
                planned.append(("pytest", "python", pytest_cmd, ["-q", "--tb=short", *(str(f) for f in suites)]))
            else:
                planned.append(
                    (
                        "unittest",
                        "python",
                        [_resolve_project_python(root)],
                        ["-m", "unittest", "discover", "-s", "tests" if (root / "tests").is_dir() else "."],
                    )
                )
        for script in scripts:
            planned.append((f"script:{script.name}", "python", [_resolve_project_python(root)], [str(script)]))

    if "ts_js" in detected.stacks:
        has_ts = (root / "tsconfig.json").is_file() or any(
            p.suffix.lower() in {".ts", ".tsx"} for p in detected.ts_js_files
        )
        if has_ts:
            ts_args = ["--noEmit", "--strict"]
            if not (root / "tsconfig.json").exists():
                ts_args.extend(
                    [
                        "--target",
                        "es2022",
                        "--jsx",
                        "preserve",
                        *(str(f) for f in detected.ts_js_files if f.suffix in (".ts", ".tsx")),
                    ]
                )
            planned.append(("tsc", "ts_js", _resolve_tool(root, "tsc"), ts_args))
        pkg_json_text = ""
        if (root / "package.json").is_file():
            pkg_json_text = (root / "package.json").read_text(encoding="utf-8", errors="replace")
        has_vitest = (
            "vitest" in pkg_json_text
            or (root / "vitest.config.ts").is_file()
            or (root / "vitest.config.js").is_file()
            or (root / "node_modules" / ".bin" / "vitest").exists()
        )
        if has_vitest:
            planned.append(("vitest", "ts_js", _resolve_tool(root, "vitest"), ["run"]))
        elif re.search(r'"test"\s*:', pkg_json_text) and "no test specified" not in pkg_json_text:
            planned.append(("npm_test", "ts_js", _resolve_tool(root, "npm"), ["test"]))
        elif not has_ts and detected.ts_js_files:
            node_cmd = _resolve_tool(root, "node")
            for js_file in detected.ts_js_files:
                planned.append((f"node_check:{js_file.name}", "ts_js", node_cmd, ["--check", str(js_file)]))

    if "go" in detected.stacks:
        go_cmd = _resolve_tool(root, "go")
        if (root / "go.mod").is_file():
            planned.append(("go_vet", "go", go_cmd, ["vet", "./..."]))
            planned.append(("go_test", "go", go_cmd, ["test", "./..."]))
        elif detected.go_files:
            planned.append(("go_vet", "go", go_cmd, ["vet", "."]))
            if any(p.name.endswith("_test.go") for p in detected.go_files):
                planned.append(("go_test", "go", go_cmd, ["test", "."]))

    if "rust" in detected.stacks:
        cargo_cmd = _resolve_tool(root, "cargo")
        if (root / "Cargo.toml").is_file():
            planned.append(
                ("cargo_clippy", "rust", cargo_cmd, ["clippy", "--all-targets", "--", "-D", "warnings"])
            )
            planned.append(("cargo_test", "rust", cargo_cmd, ["test"]))

    if "c_cpp" in detected.stacks:
        for build in (root / "build", root):
            if (build / "CTestTestfile.cmake").is_file():
                planned.append(("cmake_build", "c_cpp", _resolve_tool(root, "cmake"), ["--build", str(build)]))
                planned.append(
                    ("ctest", "c_cpp", _resolve_tool(root, "ctest"), ["--test-dir", str(build), "--output-on-failure"])
                )
                break
    return planned


def _run_c_cpp_checks(
    c_cpp_files: Sequence[Path],
    *,
    root: Path,
    remaining_timeout: Callable[[], float],
    env: dict[str, str],
    prio_kwargs: dict[str, Any],
) -> tuple[list[CheckStepResult], bool, str | None]:
    """Compile and check C/C++ files using ASan + UBSan."""
    steps: list[CheckStepResult] = []
    for src in c_cpp_files:
        is_c = src.suffix.lower() == ".c"
        compiler_names = ("gcc", "clang", "cc") if is_c else ("g++", "clang++", "c++")
        compiler: list[str] | None = None
        for cname in compiler_names:
            compiler = _resolve_tool(root, cname)
            if compiler is not None:
                break
        if compiler is None:
            steps.append(
                CheckStepResult(
                    name=f"cc_sanitizer:{src.name}",
                    stack="c_cpp",
                    status="missing_tool",
                    returncode=127,
                    duration_ms=0.0,
                    output=f"Missing C/C++ compiler for {src.name}",
                )
            )
            return steps, True, f"missing_tool:{compiler_names[0]}"

        text = src.read_text(encoding="utf-8", errors="replace")
        has_main = bool(re.search(r"\bmain\s*\(", text))
        with tempfile.TemporaryDirectory() as tmpdir:
            if has_main:
                out_bin = Path(tmpdir) / ("a.exe" if os.name == "nt" else "a.out")
                cmd = [*compiler, *cpp_flags(root, src), "-g", "-O1"]
                if sys.platform == "linux":
                    cmd.append("-no-pie")
                cmd.extend([str(src), "-o", str(out_bin)])
                rc, out, timed_out, dur = _run_subprocess(
                    cmd, cwd=root, timeout=remaining_timeout(), env=env, prio_kwargs=prio_kwargs
                )
                if timed_out:
                    steps.append(CheckStepResult(f"asan_compile:{src.name}", "c_cpp", "timeout", rc, dur, out))
                    return steps, True, "local_timeout_exceeded"
                if rc != 0:
                    steps.append(CheckStepResult(f"asan_compile:{src.name}", "c_cpp", "failed", rc, dur, out))
                    continue
                rc2, out2, timed_out2, dur2 = _run_subprocess(
                    [str(out_bin)], cwd=root, timeout=remaining_timeout(), env=env, prio_kwargs=prio_kwargs
                )
                if (
                    rc2
                    and "LeakSanitizer does not work under ptrace" in out2
                    and "detect_leaks=" not in env.get("ASAN_OPTIONS", "")
                ):
                    scoped = {**env, "ASAN_OPTIONS": (env.get("ASAN_OPTIONS", "") + ":detect_leaks=0").lstrip(":")}
                    rc2, out2, timed_out2, retry_ms = _run_subprocess(
                        [str(out_bin)], cwd=root, timeout=remaining_timeout(), env=scoped, prio_kwargs=prio_kwargs
                    )
                    dur2 += retry_ms
                    out2 = "Leak checks unavailable under ptrace. Retried ASan/UBSan without LSan.\n" + out2
                if timed_out2:
                    steps.append(CheckStepResult(f"asan_run:{src.name}", "c_cpp", "timeout", rc2, dur2, out2))
                    return steps, True, "local_timeout_exceeded"
                steps.append(
                    CheckStepResult(
                        name=f"asan_run:{src.name}",
                        stack="c_cpp",
                        status="passed" if rc2 == 0 else "failed",
                        returncode=rc2,
                        duration_ms=round(dur + dur2, 2),
                        output=out2 or out,
                    )
                )
            else:
                cmd = [*compiler, "-fsyntax-only", *cpp_flags(root, src), str(src)]
                rc, out, timed_out, dur = _run_subprocess(
                    cmd, cwd=root, timeout=remaining_timeout(), env=env, prio_kwargs=prio_kwargs
                )
                if timed_out:
                    steps.append(CheckStepResult(f"asan_syntax:{src.name}", "c_cpp", "timeout", rc, dur, out))
                    return steps, True, "local_timeout_exceeded"
                steps.append(
                    CheckStepResult(
                        name=f"asan_syntax:{src.name}",
                        stack="c_cpp",
                        status="passed" if rc == 0 else "failed",
                        returncode=rc,
                        duration_ms=round(dur, 2),
                        output=out,
                    )
                )
    return steps, False, None


def _split_env_and_cmd(tokens: Sequence[str]) -> tuple[dict[str, str], list[str]]:
    """Extract leading shell-style KEY=VALUE assignments from a command token sequence."""
    inline_env: dict[str, str] = {}
    idx = 0
    for token in tokens:
        match = _ENV_ASSIGN_RE.match(token)
        if match is None:
            break
        inline_env[match.group(1)] = match.group(2)
        idx += 1
    return inline_env, list(tokens[idx:])


def run_local_checks(
    root: Path,
    *,
    cloud: bool = False,
    allow_cloud_burst: bool = True,
    timeout_secs: float = 120.0,
    custom_cmd: Sequence[str] | None = None,
    kaggle_dir: Path | None = None,
    username: str | None = None,
) -> LocalRunReport:
    """Run stack checks locally under nice(19)/half-core affinity; burst to Kaggle only on triggers."""
    t_start = time.perf_counter()
    resolved_root = root.resolve()
    detected = detect_stacks(resolved_root)
    cores = _resolve_current_affinity()
    prio_kwargs = build_low_priority_kwargs()
    nice_applied = "preexec_fn" in prio_kwargs

    def _burst(reason: str, prior_steps: Sequence[CheckStepResult]) -> LocalRunReport:
        cloud_cmd = list(custom_cmd) if custom_cmd else None
        cloud_res = run_kaggle_job(
            bundle_dir=resolved_root,
            cmd=cloud_cmd,
            title="titan-verify-cloud-check",
            kaggle_dir=kaggle_dir,
            username=username,
        )
        return LocalRunReport(
            root=str(resolved_root),
            stacks=detected.stacks,
            steps=tuple(prior_steps),
            bursted_to_cloud=True,
            burst_reason=reason,
            cloud_result=cloud_res,
            nice_applied=nice_applied,
            cpu_affinity=cores,
            elapsed_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
        )

    if cloud:
        return _burst("explicit_cloud_flag", ())

    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(resolved_root) + os.pathsep + env.get("PYTHONPATH", "")
    # Ensure project .venv/bin tools and Python see the workspace first.
    py_exe = _resolve_project_python(resolved_root)
    venv_bin = str(Path(py_exe).parent)
    env["PATH"] = f"{venv_bin}{os.pathsep}{env.get('PATH', '')}"

    step_timeout = max(0.05, float(timeout_secs))

    def _step_budget() -> float:
        return step_timeout

    steps: list[CheckStepResult] = []
    if custom_cmd:
        inline_env, cmd_list = _split_env_and_cmd(custom_cmd)
        if not cmd_list:
            step = CheckStepResult(
                "custom",
                "custom",
                "failed",
                2,
                0.0,
                "Custom command contains no executable after KEY=VALUE assignments.",
            )
            return LocalRunReport(
                root=str(resolved_root),
                stacks=detected.stacks,
                steps=(step,),
                bursted_to_cloud=False,
                burst_reason=None,
                cloud_result=None,
                nice_applied=nice_applied,
                cpu_affinity=cores,
                elapsed_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
            )
        run_env = dict(env)
        run_env.update(inline_env)
        resolved_bin = _resolve_tool(resolved_root, cmd_list[0])
        if resolved_bin is None:
            step = CheckStepResult(cmd_list[0], "custom", "missing_tool", 127, 0.0, f"Missing tool: {cmd_list[0]}")
            if allow_cloud_burst:
                return _burst(f"missing_tool:{cmd_list[0]}", (step,))
            return LocalRunReport(
                root=str(resolved_root),
                stacks=detected.stacks,
                steps=(step,),
                bursted_to_cloud=False,
                burst_reason=None,
                cloud_result=None,
                nice_applied=nice_applied,
                cpu_affinity=cores,
                elapsed_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
            )
        rc, out, timed_out, dur = _run_subprocess(
            [*resolved_bin, *cmd_list[1:]],
            cwd=resolved_root,
            timeout=_step_budget(),
            env=run_env,
            prio_kwargs=prio_kwargs,
        )
        if timed_out:
            step = CheckStepResult(cmd_list[0], "custom", "timeout", rc, dur, out)
            if allow_cloud_burst:
                return _burst("local_timeout_exceeded", (step,))
            return LocalRunReport(
                root=str(resolved_root),
                stacks=detected.stacks,
                steps=(step,),
                bursted_to_cloud=False,
                burst_reason=None,
                cloud_result=None,
                nice_applied=nice_applied,
                cpu_affinity=cores,
                elapsed_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
            )
        steps.append(CheckStepResult(cmd_list[0], "custom", "passed" if rc == 0 else "failed", rc, round(dur, 2), out))
    else:
        planned = _plan_stack_commands(resolved_root, detected)
        for name, stack, tool_cmd, args in planned:
            if tool_cmd is None:
                step = CheckStepResult(name, stack, "missing_tool", 127, 0.0, f"Missing local tool for {name}")
                steps.append(step)
                if allow_cloud_burst:
                    return _burst(f"missing_tool:{name}", steps)
                continue

            rc, out, timed_out, dur = _run_subprocess(
                [*tool_cmd, *args],
                cwd=resolved_root,
                timeout=_step_budget(),
                env=env,
                prio_kwargs=prio_kwargs,
            )
            if timed_out:
                steps.append(CheckStepResult(name, stack, "timeout", rc, round(dur, 2), out))
                if allow_cloud_burst:
                    return _burst("local_timeout_exceeded", steps)
                break

            steps.append(
                CheckStepResult(
                    name=name,
                    stack=stack,
                    status="passed" if rc == 0 else "failed",
                    returncode=rc,
                    duration_ms=round(dur, 2),
                    output=out,
                )
            )

        if detected.rust_files and not (resolved_root / "Cargo.toml").is_file():
            rust = _resolve_tool(resolved_root, "rustc")
            if not rust:
                steps.append(CheckStepResult("rustc", "rust", "missing_tool", 127, 0.0, "Missing rustc"))
            else:
                with tempfile.TemporaryDirectory() as tmp:
                    for file in detected.rust_files:
                        out_file = Path(tmp) / ("test.exe" if os.name == "nt" else "test")
                        for command in (
                            [*rust, "--edition=2021", "--test", "-Dwarnings", str(file), "-o", str(out_file)],
                            [str(out_file)],
                        ):
                            rc, out, timed, dur = _run_subprocess(
                                command, cwd=resolved_root, timeout=_step_budget(), env=env, prio_kwargs=prio_kwargs
                            )
                            steps.append(
                                CheckStepResult(
                                    f"rustc:{file.name}",
                                    "rust",
                                    "timeout" if timed else "failed" if rc else "passed",
                                    rc,
                                    dur,
                                    out,
                                )
                            )
                            if timed or rc:
                                break
        if detected.c_cpp_files:
            c_steps, need_burst, reason = _run_c_cpp_checks(
                detected.c_cpp_files,
                root=resolved_root,
                remaining_timeout=_step_budget,
                env=env,
                prio_kwargs=prio_kwargs,
            )
            steps.extend(c_steps)
            if need_burst and allow_cloud_burst and reason is not None:
                return _burst(reason, steps)

        if detected.sql_files:
            steps.append(check_sql_directory(detected.sql_files))

    return LocalRunReport(
        root=str(resolved_root),
        stacks=detected.stacks,
        steps=tuple(steps),
        bursted_to_cloud=False,
        burst_reason=None,
        cloud_result=None,
        nice_applied=nice_applied,
        cpu_affinity=cores,
        elapsed_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
    )


def build_parser() -> argparse.ArgumentParser:
    """Build CLI parser for ``titan-check``."""
    parser = argparse.ArgumentParser(
        description="Run local-first polyglot checks (nice=19, half cores) with Kaggle cloud burst."
    )
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        default=Path("."),
        help="Workspace directory to verify (default: current directory).",
    )
    parser.add_argument(
        "--cloud",
        action="store_true",
        help="Force execution on Kaggle Cloud instead of local runner.",
    )
    parser.add_argument(
        "--no-cloud",
        action="store_true",
        help="Disable automatic Kaggle fallback when tools are missing or time out.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=120.0,
        help="Per-step local execution timeout in seconds before cloud burst (default: 120.0).",
    )
    parser.add_argument(
        "--cmd",
        default=None,
        help="Optional explicit check command instead of stack auto-detection.",
    )
    parser.add_argument("--kaggle-dir", type=Path, default=None, help="Override Kaggle config dir.")
    parser.add_argument("--username", default=None, help="Optional Kaggle username override.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ``titan-check``."""
    args = build_parser().parse_args(argv)
    custom_cmd = None
    if args.cmd:
        lexer = shlex.shlex(args.cmd, posix=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        if os.name == "nt":
            lexer.escape = ""
        custom_cmd = list(lexer)
    report = run_local_checks(
        args.root,
        cloud=args.cloud,
        allow_cloud_burst=not args.no_cloud,
        timeout_secs=args.timeout,
        custom_cmd=custom_cmd,
        kaggle_dir=args.kaggle_dir,
        username=args.username,
    )
    if args.json:
        payload = {
            "root": report.root,
            "ok": report.ok,
            "stacks": list(report.stacks),
            "bursted_to_cloud": report.bursted_to_cloud,
            "burst_reason": report.burst_reason,
            "nice_applied": report.nice_applied,
            "cpu_affinity": list(report.cpu_affinity) if report.cpu_affinity else None,
            "elapsed_ms": report.elapsed_ms,
            "steps": [asdict(s) for s in report.steps],
        }
        print(json.dumps(payload, indent=2))
    else:
        aff = list(report.cpu_affinity) if report.cpu_affinity else "default"
        print(
            f"titan-check: stacks={','.join(report.stacks) or 'none'} "
            f"nice19={report.nice_applied} cores={aff} elapsed={report.elapsed_ms:.1f}ms"
        )
        for step in report.steps:
            print(f"  [{step.status.upper()}] {step.stack}/{step.name} ({step.duration_ms:.1f}ms)")
            if step.status != "passed" and step.output:
                print(step.output[:2000])
        if report.bursted_to_cloud and report.cloud_result is not None:
            print(
                f"  [CLOUD] reason={report.burst_reason} status={report.cloud_result.status} "
                f"rc={report.cloud_result.returncode}"
            )
            if report.cloud_result.log_text:
                print(report.cloud_result.log_text[:2000])
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
