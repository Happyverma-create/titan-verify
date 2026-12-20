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

from titan_verify.local_runner import _resolve_tool, build_low_priority_kwargs, detect_stacks, python_test_files
from titan_verify.run_on_kaggle import is_excluded_dir

_EXTRA_COPY_SKIP: frozenset[str] = frozenset({"target", ".cargo", "coverage"})
_UNSUPPORTED_EXT_LANG: dict[str, str] = {
    ".rs": "rust",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".c": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".h": "c_cpp",
    ".hpp": "cpp",
    ".java": "java",
    ".rb": "ruby",
    ".sh": "shell",
    ".sql": "sql",
}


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
    language: str = "python"
    status: str = "completed"
    message: str = ""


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


@dataclass(frozen=True)
class _GoToken:
    kind: str  # "ident", "number", "string", "comment", "op", "punct", "ws"
    text: str
    start: int
    end: int
    line: int


_GO_MULTI_OPS: tuple[str, ...] = (
    "<<=",
    ">>=",
    "&^=",
    "...",
    ":=",
    "+=",
    "-=",
    "*=",
    "/=",
    "%=",
    "&=",
    "|=",
    "^=",
    "<=",
    ">=",
    "==",
    "!=",
    "&&",
    "||",
    "<-",
    "++",
    "--",
    "<<",
    ">>",
    "&^",
)
_GO_TOP_DECL_KWS: frozenset[str] = frozenset({"package", "import", "const", "type", "var", "func"})
_GO_NO_BIN_LHS_KWS: frozenset[str] = frozenset(
    {"return", "case", "if", "for", "switch", "select", "else", "range", "go", "defer"}
)
_GO_CMP_BOUND_FLIPS: dict[str, str] = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}
_GO_CMP_EQ_FLIPS: dict[str, str] = {"==": "!=", "!=": "=="}
_GO_BOOL_FLIPS: dict[str, str] = {"&&": "||", "||": "&&", "true": "false", "false": "true"}


def _tokenize_go(source: str) -> list[_GoToken]:
    """Lex Go source so comments, strings, runes, numbers, and multi-char ops stay intact."""
    tokens: list[_GoToken] = []
    n = len(source)
    i = 0
    line = 1
    while i < n:
        ch = source[i]
        if ch in " \t\r\n":
            start = i
            while i < n and source[i] in " \t\r\n":
                if source[i] == "\n":
                    line += 1
                i += 1
            tokens.append(_GoToken("ws", source[start:i], start, i, line))
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            start = i
            start_line = line
            i += 2
            while i < n and source[i] != "\n":
                i += 1
            tokens.append(_GoToken("comment", source[start:i], start, i, start_line))
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            start = i
            start_line = line
            i += 2
            while i < n:
                if source[i] == "\n":
                    line += 1
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    i += 2
                    break
                i += 1
            tokens.append(_GoToken("comment", source[start:i], start, i, start_line))
            continue

        if ch == "`":
            start = i
            start_line = line
            i += 1
            while i < n and source[i] != "`":
                if source[i] == "\n":
                    line += 1
                i += 1
            if i < n:
                i += 1
            tokens.append(_GoToken("string", source[start:i], start, i, start_line))
            continue

        if ch in {'"', "'"}:
            quote = ch
            start = i
            start_line = line
            i += 1
            while i < n:
                if source[i] == "\\" and i + 1 < n:
                    if source[i + 1] == "\n":
                        line += 1
                    i += 2
                    continue
                if source[i] == "\n":
                    line += 1
                if source[i] == quote:
                    i += 1
                    break
                i += 1
            tokens.append(_GoToken("string", source[start:i], start, i, start_line))
            continue

        if ch.isdigit() or (ch == "." and i + 1 < n and source[i + 1].isdigit()):
            start = i
            while i < n and (source[i].isalnum() or source[i] in "._"):
                if source[i] in "eEpP" and i + 1 < n and source[i + 1] in "+-":
                    i += 2
                    continue
                i += 1
            tokens.append(_GoToken("number", source[start:i], start, i, line))
            continue

        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (source[i].isalnum() or source[i] == "_"):
                i += 1
            tokens.append(_GoToken("ident", source[start:i], start, i, line))
            continue

        matched_op = ""
        for op in _GO_MULTI_OPS:
            if source.startswith(op, i):
                matched_op = op
                break
        if matched_op:
            tokens.append(_GoToken("op", matched_op, i, i + len(matched_op), line))
            i += len(matched_op)
            continue

        kind = "punct" if ch in "()[]{};,." else "op"
        tokens.append(_GoToken(kind, ch, i, i + 1, line))
        i += 1
    return tokens


def generate_go_mutants(
    source: str,
    rel_path: str,
    max_mutants: int = 5,
    start_id: int = 1,
) -> list[MutantSpec]:
    """Generate syntax-safe operator and boolean mutants inside Go function bodies."""
    tokens = _tokenize_go(source)
    sig = [tok for tok in tokens if tok.kind not in {"ws", "comment"}]

    @dataclass(frozen=True)
    class _GoSite:
        line: int
        category: str
        description: str
        start: int
        end: int
        replacement: str

    sites: list[_GoSite] = []
    depth = 0
    decl_kw = ""
    for idx, tok in enumerate(sig):
        if tok.text == "{":
            depth += 1
            continue
        if tok.text == "}":
            depth = max(0, depth - 1)
            if depth == 0:
                decl_kw = ""
            continue
        if depth == 0 and tok.kind == "ident" and tok.text in _GO_TOP_DECL_KWS:
            decl_kw = tok.text
            continue
        if decl_kw != "func" or depth < 1:
            continue

        if tok.text in _GO_CMP_BOUND_FLIPS:
            rep = _GO_CMP_BOUND_FLIPS[tok.text]
            sites.append(_GoSite(tok.line, "compare_bound", f"{tok.text} -> {rep}", tok.start, tok.end, rep))
        elif tok.text in _GO_CMP_EQ_FLIPS:
            rep = _GO_CMP_EQ_FLIPS[tok.text]
            sites.append(_GoSite(tok.line, "compare_eq", f"{tok.text} -> {rep}", tok.start, tok.end, rep))
        elif tok.text in _GO_BOOL_FLIPS:
            rep = _GO_BOOL_FLIPS[tok.text]
            sites.append(_GoSite(tok.line, "boolean", f"{tok.text} -> {rep}", tok.start, tok.end, rep))
        elif tok.text in {"+", "-"} and idx > 0 and idx + 1 < len(sig):
            prev_tok = sig[idx - 1]
            next_tok = sig[idx + 1]
            lhs_ok = (
                (prev_tok.kind == "ident" and prev_tok.text not in _GO_NO_BIN_LHS_KWS)
                or prev_tok.kind == "number"
                or prev_tok.text in {")", "]", "++", "--"}
            )
            rhs_ok = next_tok.kind != "string"
            if lhs_ok and rhs_ok and not (tok.text == "+" and prev_tok.kind == "string"):
                rep = "-" if tok.text == "+" else "+"
                sites.append(_GoSite(tok.line, "arith", f"{tok.text} -> {rep}", tok.start, tok.end, rep))

    if max_mutants <= 0:
        chosen = sites
    else:
        buckets: dict[str, list[_GoSite]] = {
            "compare_bound": [],
            "arith": [],
            "compare_eq": [],
            "boolean": [],
        }
        for site in sites:
            buckets.setdefault(site.category, []).append(site)
        chosen = []
        order = ("compare_bound", "arith", "compare_eq", "boolean")
        limit = max_mutants * 2
        while len(chosen) < limit:
            progressed = False
            for key in order:
                bucket = buckets[key]
                if bucket:
                    chosen.append(bucket.pop(0))
                    progressed = True
                    if len(chosen) >= limit:
                        break
            if not progressed:
                break

    mutants: list[MutantSpec] = []
    seen: set[str] = {source}
    next_id = start_id
    for site in chosen:
        if max_mutants > 0 and len(mutants) >= max_mutants:
            break
        mutated_src = f"{source[: site.start]}{site.replacement}{source[site.end :]}"
        if mutated_src in seen:
            continue
        seen.add(mutated_src)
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


def _discover_source_files(
    root: Path,
    target_files: Sequence[Path] | None,
    suffix: str = ".py",
) -> list[Path]:
    def _is_test_or_skip(name: str) -> bool:
        if suffix == ".go":
            return not name.endswith(".go") or name.endswith("_test.go")
        return (
            not name.endswith(".py")
            or name.startswith("test_")
            or name.endswith("_test.py")
            or name in {"setup.py", "install.py", "__init__.py"}
        )

    if target_files:
        resolved: list[Path] = []
        for raw in target_files:
            candidate = raw if raw.is_absolute() else (root / raw)
            resolved_path = candidate.resolve()
            if resolved_path.is_dir():
                resolved.extend(_discover_source_files(resolved_path, None, suffix=suffix))
            elif resolved_path.is_file() and resolved_path.suffix == suffix and not _is_test_or_skip(resolved_path.name):
                resolved.append(resolved_path)
        return sorted(set(resolved))

    found: list[Path] = []
    skip_extra = _EXTRA_COPY_SKIP | {"tests", "vendor"}
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if not is_excluded_dir(d) and d not in skip_extra
        )
        for name in sorted(filenames):
            if _is_test_or_skip(name):
                continue
            full = Path(dirpath) / name
            if not full.is_symlink():
                found.append(full)
    return found


def _detect_target_language(root: Path, target_files: Sequence[Path] | None) -> str:
    """Detect whether mutation target is Python, Go, or an unsupported language."""
    if target_files:
        seen_exts: set[str] = set()
        for raw in target_files:
            candidate = raw if raw.is_absolute() else (root / raw)
            resolved = candidate.resolve()
            if resolved.is_file():
                seen_exts.add(resolved.suffix.lower())
            elif resolved.is_dir():
                for dirpath, dirnames, filenames in os.walk(resolved, topdown=True, followlinks=False):
                    dirnames[:] = sorted(
                        d for d in dirnames if not is_excluded_dir(d) and d not in (_EXTRA_COPY_SKIP | {"vendor"})
                    )
                    for name in filenames:
                        seen_exts.add(Path(dirpath, name).suffix.lower())
        if ".go" in seen_exts:
            return "go"
        if ".py" in seen_exts:
            return "python"
        for ext in sorted(seen_exts):
            if ext in _UNSUPPORTED_EXT_LANG:
                return _UNSUPPORTED_EXT_LANG[ext]
        return "unknown"

    py_files = _discover_source_files(root, None, suffix=".py")
    if py_files:
        return "python"
    go_files = _discover_source_files(root, None, suffix=".go")
    if go_files or (root / "go.mod").is_file():
        return "go"

    other_exts: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if not is_excluded_dir(d) and d not in (_EXTRA_COPY_SKIP | {"vendor"})
        )
        for name in filenames:
            ext = Path(dirpath, name).suffix.lower()
            if ext in _UNSUPPORTED_EXT_LANG:
                other_exts.add(ext)
    if other_exts:
        return _UNSUPPORTED_EXT_LANG[sorted(other_exts)[0]]
    return "unknown"


def select_project_mutants(
    root: Path,
    target_files: Sequence[Path] | None = None,
    count: int = 25,
    language: str = "python",
) -> list[MutantSpec]:
    """Select up to ``count`` mutants spread across target files in ``root``."""
    resolved_root = root.resolve()
    suffix = ".go" if language == "go" else ".py"
    files = _discover_source_files(resolved_root, target_files, suffix=suffix)
    if not files:
        return []

    per_file: list[list[MutantSpec]] = []
    gen_fn = generate_go_mutants if language == "go" else generate_mutants
    for fpath in files:
        rel = fpath.relative_to(resolved_root).as_posix()
        src = fpath.read_text(encoding="utf-8", errors="replace")
        file_mutants = gen_fn(src, rel, max_mutants=count)
        if file_mutants:
            per_file.append(file_mutants)

    selected: list[MutantSpec] = []
    idx = 0
    while count <= 0 or len(selected) < count:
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
                if count > 0 and len(selected) >= count:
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


def _go_test_packages(mutants: Sequence[MutantSpec]) -> list[str]:
    """Compute unique relative Go package patterns (e.g. ./internal/cmark) for mutants."""
    pkgs: list[str] = []
    for m in mutants:
        parent = Path(m.file).parent.as_posix()
        pkg = "." if parent in {"", "."} else f"./{parent}"
        if pkg not in pkgs:
            pkgs.append(pkg)
    return pkgs or ["./..."]


def run_mutation_suite(
    root: Path,
    target_files: Sequence[Path] | None = None,
    *,
    count: int = 25,
    timeout_secs: float | None = None,
    test_cmd: Sequence[str] | None = None,
    test_paths: Sequence[str] | None = None,
) -> MutationReport:
    """Copy ``root`` to a temp workspace, run each mutant under pytest or go test, and report kills."""
    resolved_root = root.resolve()
    language = _detect_target_language(resolved_root, target_files)
    if language not in {"python", "go"}:
        return MutationReport(
            root=str(resolved_root),
            total=0,
            killed=0,
            survived=0,
            outcomes=(),
            language=language,
            status="skipped",
            message=f"Mutation testing is not supported for {language} targets; supported languages: python, go.",
        )

    effective_timeout = (15.0 if language == "go" else 5.0) if timeout_secs is None else float(timeout_secs)
    fetch_count = (count * 2) if (language == "go" and count > 0) else count
    mutants = select_project_mutants(resolved_root, target_files=target_files, count=fetch_count, language=language)
    if not mutants:
        raise ValueError(f"No mutation candidates found under {resolved_root}")

    if language == "go" and test_cmd is None and _resolve_tool(resolved_root, "go") is None:
        raise RuntimeError("Go toolchain ('go') not found in PATH; cannot run Go mutation tests.")

    prio_kwargs = build_low_priority_kwargs()
    outcomes: list[MutantOutcome] = []

    with tempfile.TemporaryDirectory(prefix="titan_mutate_") as tmpdir:
        workspace = Path(tmpdir) / "ws"
        shutil.copytree(resolved_root, workspace, ignore=_copy_ignore, symlinks=False)

        if test_cmd is not None:
            base_cmd = list(test_cmd)
        elif language == "go":
            go_bin = _resolve_tool(resolved_root, "go") or ["go"]
            if test_paths:
                go_targets = list(test_paths)
            elif target_files:
                go_targets = _go_test_packages(mutants)
            else:
                go_targets = ["./..."]
            base_cmd = [*go_bin, "test", *go_targets]
        else:
            pytest_bin = _resolve_tool(resolved_root, "pytest") or [sys.executable, "-m", "pytest"]
            if test_paths:
                extra_tests = list(test_paths)
            elif target_files:
                extra_tests = _find_matching_test_files(workspace, {m.file for m in mutants})
            else:
                extra_tests = []
            suites, scripts = python_test_files(workspace, detect_stacks(workspace).python_files)
            selected = {str((workspace / p).resolve()) for p in extra_tests}
            if selected:
                scripts = [p for p in scripts if str(p) in selected or any(str(q) in selected for q in p.parents)]
                suites = [p for p in suites if str(p) in selected or any(str(q) in selected for q in p.parents)]
            if scripts:
                commands = [[*pytest_bin, "-x", "-q", *map(str, suites)]] if suites else []
                commands.extend([[sys.executable, str(script)] for script in scripts])
                driver = "import json,sys,subprocess\nfor cmd in json.loads(sys.argv[1]):\n rc=subprocess.call(cmd)\n if rc: sys.exit(rc)"
                base_cmd = [sys.executable, "-c", driver, json.dumps(commands)]
            else:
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
                timeout=effective_timeout,
                **prio_kwargs,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"Baseline test command exceeded {effective_timeout:.1f}s timeout; pass --tests or increase --timeout."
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
            if count > 0 and len(outcomes) >= count:
                break
            target_file = workspace / m.file
            target_file.write_text(m.mutated_source, encoding="utf-8")
            t0 = time.perf_counter()
            compile_error = False
            try:
                proc = subprocess.run(  # nosec B603
                    base_cmd,
                    cwd=workspace,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=effective_timeout,
                    **prio_kwargs,
                )
                dur = (time.perf_counter() - t0) * 1000.0
                out = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
                if language == "go" and proc.returncode != 0 and "[build failed]" in out:
                    compile_error = True
                killed = proc.returncode != 0
                status = "killed_by_test" if killed else "survived"
            except subprocess.TimeoutExpired:
                dur = (time.perf_counter() - t0) * 1000.0
                killed = True
                status = "killed_by_timeout"
                out = f"Timed out after {effective_timeout:.1f}s"
            finally:
                target_file.write_bytes(originals[m.file])

            if compile_error:
                continue

            outcomes.append(
                MutantOutcome(
                    mutant_id=len(outcomes) + 1,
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
        language=language,
        status="completed",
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
        help="Optional root directory and/or Python/Go target files.",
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
        help="Optional test paths or Go package patterns passed to pytest / go test.",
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
        default=None,
        help="Per-mutant test timeout in seconds (default: 5.0 Python, 15.0 Go).",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    return parser


def _infer_workspace_root(targets: Sequence[Path]) -> tuple[Path, list[Path] | None]:
    resolved_targets = [Path(t).expanduser().resolve() for t in targets]
    if len(resolved_targets) == 1 and resolved_targets[0].is_dir():
        target_dir = resolved_targets[0]
        if (target_dir / "go.mod").is_file() or (target_dir / "pyproject.toml").is_file():
            return target_dir, None
        for parent in target_dir.parents:
            if (parent / "go.mod").is_file():
                return parent, [target_dir]
        return target_dir, None

    common = Path(os.path.commonpath([str(t if t.is_dir() else t.parent) for t in resolved_targets]))
    for candidate_root in (common, *common.parents):
        if (candidate_root / "go.mod").is_file():
            return candidate_root, resolved_targets
    cwd = Path.cwd().resolve()
    if all(t.is_relative_to(cwd) for t in resolved_targets):
        return cwd, resolved_targets
    for candidate_root in (common, *common.parents):
        if (candidate_root / "pyproject.toml").is_file():
            return candidate_root, resolved_targets
    return common, resolved_targets


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ``titan-mutate``."""
    args = build_parser().parse_args(argv)
    if args.root is not None:
        ws_root = args.root.expanduser().resolve()
        target_files = [Path(t).expanduser().resolve() for t in args.targets] if args.targets else None
    elif args.targets:
        ws_root, target_files = _infer_workspace_root(args.targets)
    else:
        ws_root = Path(".").resolve()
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
                    "language": report.language,
                    "status": report.status,
                    "message": report.message,
                    "total": report.total,
                    "killed": report.killed,
                    "survived": report.survived,
                    "outcomes": [asdict(o) for o in report.outcomes],
                },
                indent=2,
            )
        )
    elif report.status == "skipped":
        print(f"titan-mutate: skipped ({report.message})")
    else:
        print(f"titan-mutate [{report.language}]: killed {report.killed}/{report.total} mutants (survived={report.survived})")
        for outcome in report.outcomes:
            print(
                f"  #{outcome.mutant_id} [{outcome.status.upper()}] "
                f"{outcome.file}:{outcome.line} ({outcome.description}) {outcome.duration_ms:.1f}ms"
            )
    if report.status == "skipped":
        return 0
    return 0 if report.survived == 0 and report.total > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
