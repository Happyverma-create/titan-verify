"""Fast AST and regex symbol/dependency indexer for workspace impact analysis."""

from __future__ import annotations

import argparse
import ast
import contextlib
import json
import os
import re
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from titan_verify.run_on_kaggle import is_excluded_dir

_LANG_BY_EXT: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".rs": "rust",
    ".c": "c",
    ".h": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".go": "go",
    ".sql": "sql",
}

_EXTRA_SKIP_DIRS: frozenset[str] = frozenset({"target", ".cargo", "coverage"})

_CALL_SKIP: frozenset[str] = frozenset(
    {
        "if",
        "for",
        "while",
        "switch",
        "catch",
        "return",
        "sizeof",
        "alignof",
        "decltype",
        "typeof",
        "await",
        "new",
        "function",
        "match",
        "loop",
        "fn",
        "let",
        "select",
        "func",
        "go",
        "defer",
    }
)

_TS_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[^'"]+\s+from\s+)?|require\s*\(\s*)['"]([^'"]+)['"]"""
)
_TS_FUNC_RE = re.compile(
    r"""^[ \t]*(?:export[ \t]+(?:default[ \t]+)?)?(?:async[ \t]+)?function[ \t]+([A-Za-z_$][A-Za-z0-9_$]*)[ \t]*\(([^)\n]{0,120})\)""",
    re.MULTILINE,
)
_TS_TYPE_RE = re.compile(
    r"""^[ \t]*(?:export[ \t]+(?:default[ \t]+)?)?(?:abstract[ \t]+)?(class|interface|type|enum)[ \t]+([A-Za-z_$][A-Za-z0-9_$]*)""",
    re.MULTILINE,
)
_TS_ARROW_RE = re.compile(
    r"""^[ \t]*(?:export[ \t]+)?(?:const|let)[ \t]+([A-Za-z_$][A-Za-z0-9_$]*)[ \t]*=[ \t]*(?:async[ \t]+)?\(([^)\n]{0,120})\)[ \t]*(?::[ \t]*[^=\n]{1,60})?=>""",
    re.MULTILINE,
)

_RUST_USE_RE = re.compile(r"""^[ \t]*(?:pub[ \t]+)?use[ \t]+([^;\n]+);""", re.MULTILINE)
_RUST_FN_RE = re.compile(
    r"""^[ \t]*(?:pub(?:\([^)\n]{0,40}\))?[ \t]+)?(?:async[ \t]+)?(?:unsafe[ \t]+)?fn[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]*(?:<[^>\n]{0,60}>)?[ \t]*\(([^)\n]{0,120})\)""",
    re.MULTILINE,
)
_RUST_TYPE_RE = re.compile(
    r"""^[ \t]*(?:pub(?:\([^)\n]{0,40}\))?[ \t]+)?(struct|enum|trait|mod)[ \t]+([A-Za-z_][A-Za-z0-9_]*)""",
    re.MULTILINE,
)

_CPP_INC_RE = re.compile(r"""^[ \t]*#include[ \t]+[<"]([^>"\n]+)[>"]""", re.MULTILINE)
_CPP_TYPE_RE = re.compile(
    r"""^[ \t]*(?:template[ \t]*<[^>\n]{0,80}>[ \t]*)?(class|struct|enum(?:\s+class)?|namespace)[ \t]+([A-Za-z_][A-Za-z0-9_]*)""",
    re.MULTILINE,
)
_CPP_FN_RE = re.compile(
    r"""^[ \t]*(?:[A-Za-z_~][A-Za-z0-9_:*&<>]{0,40}[ \t]+){1,6}([A-Za-z_~][A-Za-z0-9_]*)[ \t]*\(([^;\n{}]{0,120})\)[ \t]*(?:const[ \t]*)?(?:noexcept[ \t]*)?\{""",
    re.MULTILINE,
)

_GO_IMPORT_SINGLE_RE = re.compile(r"""^[ \t]*import[ \t]+(?:[A-Za-z_]\w*[ \t]+)?"([^"\n]+)" """, re.VERBOSE | re.MULTILINE)
_GO_IMPORT_BLOCK_RE = re.compile(r"""import[ \t]*\(([^)]*)\)""", re.DOTALL)
_GO_STRING_RE = re.compile(r'"([^"\n]+)"')
_GO_FUNC_RE = re.compile(
    r"""^[ \t]*func[ \t]+(?:\([^)\n]{1,60}\)[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*\(([^)\n]{0,120})\)""",
    re.MULTILINE,
)
_GO_TYPE_RE = re.compile(
    r"""^[ \t]*type[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+(struct|interface)\b""",
    re.MULTILINE,
)

_SQL_CREATE_RE = re.compile(
    r"""\bCREATE[ \t]+(?:OR[ \t]+REPLACE[ \t]+)?(?:TEMP(?:ORARY)?[ \t]+)?(TABLE|VIEW|FUNCTION|PROCEDURE|TRIGGER|INDEX)[ \t]+(?:IF[ \t]+NOT[ \t]+EXISTS[ \t]+)?([A-Za-z_"][A-Za-z0-9_."$]*)""",
    re.IGNORECASE,
)
_SQL_REF_RE = re.compile(
    r"""\b(?:FROM|JOIN|INTO|UPDATE)[ \t]+([A-Za-z_"][A-Za-z0-9_."$]*)""",
    re.IGNORECASE,
)

_GENERIC_CALL_RE = re.compile(r"""\b([A-Za-z_$][A-Za-z0-9_$]*)[ \t]*\(""")


@dataclass(frozen=True)
class SymbolDef:
    """Indexed symbol definition inside a source file."""

    name: str
    kind: str
    file: str
    line: int
    signature: str = ""


@dataclass(frozen=True)
class CallEdge:
    """Directed call or reference edge from an enclosing scope to a callee."""

    caller: str
    callee: str
    file: str
    line: int


@dataclass(frozen=True)
class FileIndex:
    """Extracted definitions, imports, and call edges for a single file."""

    path: str
    language: str
    symbols: tuple[SymbolDef, ...]
    imports: tuple[str, ...]
    calls: tuple[CallEdge, ...]


@dataclass(frozen=True)
class RepoMap:
    """Complete symbol and dependency index for a repository."""

    root: str
    elapsed_ms: float
    files: tuple[FileIndex, ...]


def detect_language(path: Path) -> str | None:
    """Return normalized language identifier for supported extensions."""
    return _LANG_BY_EXT.get(path.suffix.lower())


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _format_py_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    params = [arg.arg for arg in node.args.posonlyargs + node.args.args]
    if node.args.vararg is not None:
        params.append(f"*{node.args.vararg.arg}")
    params.extend(arg.arg for arg in node.args.kwonlyargs)
    if node.args.kwarg is not None:
        params.append(f"**{node.args.kwarg.arg}")
    sig = f"({', '.join(params)})"
    if node.returns is not None:
        with contextlib.suppress(ValueError, TypeError):
            ret = ast.unparse(node.returns)
            if len(ret) <= 40:
                sig += f" -> {ret}"
    return sig[:100]


def _extract_callee_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name):
            return f"{node.value.id}.{node.attr}"
        return node.attr
    return None


class _PythonIndexer(ast.NodeVisitor):
    """Single-pass AST visitor recording definitions, imports, and calls."""

    def __init__(self, rel_path: str) -> None:
        self.rel_path = rel_path
        self.symbols: list[SymbolDef] = []
        self.imports: list[str] = []
        self._seen_imports: set[str] = set()
        self.calls: list[CallEdge] = []
        self._seen_calls: set[tuple[str, str]] = set()
        self._scope: list[str] = []

    def _current_scope(self) -> str:
        return ".".join(self._scope) if self._scope else "<module>"

    def _add_import(self, item: str) -> None:
        if item not in self._seen_imports:
            self._seen_imports.add(item)
            self.imports.append(item)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._add_import(alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        prefix = "." * node.level + (node.module or "")
        for alias in node.names:
            self._add_import(f"{prefix}:{alias.name}" if prefix else alias.name)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        qual = ".".join((*self._scope, node.name)) if self._scope else node.name
        self.symbols.append(
            SymbolDef(name=qual, kind="class", file=self.rel_path, line=node.lineno)
        )
        self._scope.append(node.name)
        for child in node.body:
            self.visit(child)
        self._scope.pop()

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef, is_async: bool) -> None:
        qual = ".".join((*self._scope, node.name)) if self._scope else node.name
        if self._scope:
            kind = "method"
        elif is_async:
            kind = "async_function"
        else:
            kind = "function"
        self.symbols.append(
            SymbolDef(
                name=qual,
                kind=kind,
                file=self.rel_path,
                line=node.lineno,
                signature=_format_py_signature(node),
            )
        )
        self._scope.append(node.name)
        for child in node.body:
            self.visit(child)
        self._scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_func(node, is_async=False)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_func(node, is_async=True)

    def visit_Call(self, node: ast.Call) -> None:
        callee = _extract_callee_name(node.func)
        if callee is not None:
            caller = self._current_scope()
            key = (caller, callee)
            if key not in self._seen_calls:
                self._seen_calls.add(key)
                self.calls.append(
                    CallEdge(
                        caller=caller,
                        callee=callee,
                        file=self.rel_path,
                        line=node.lineno,
                    )
                )
        self.generic_visit(node)


def _index_python(text: str, rel_path: str) -> FileIndex:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return FileIndex(path=rel_path, language="python", symbols=(), imports=(), calls=())

    visitor = _PythonIndexer(rel_path)
    visitor.visit(tree)
    return FileIndex(
        path=rel_path,
        language="python",
        symbols=tuple(visitor.symbols),
        imports=tuple(visitor.imports),
        calls=tuple(visitor.calls),
    )


def _collect_regex_calls(
    text: str,
    rel_path: str,
    symbols: list[SymbolDef],
) -> tuple[CallEdge, ...]:
    # Associate each call with the nearest preceding definition line.
    sorted_syms = sorted(symbols, key=lambda s: s.line)
    def_names = {s.name for s in sorted_syms}
    edges: list[CallEdge] = []
    seen: set[tuple[str, str]] = set()

    sym_idx = 0
    for match in _GENERIC_CALL_RE.finditer(text):
        callee = match.group(1)
        if callee in _CALL_SKIP or callee in def_names:
            continue
        line = _line_number(text, match.start())
        while sym_idx + 1 < len(sorted_syms) and sorted_syms[sym_idx + 1].line <= line:
            sym_idx += 1
        caller = (
            sorted_syms[sym_idx].name
            if sorted_syms and sorted_syms[sym_idx].line <= line
            else "<module>"
        )
        key = (caller, callee)
        if key not in seen:
            seen.add(key)
            edges.append(CallEdge(caller=caller, callee=callee, file=rel_path, line=line))
    return tuple(edges)


def _dedupe_preserve_order(items: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return tuple(out)


def _index_ts_js(text: str, rel_path: str, lang: str) -> FileIndex:
    imports = _dedupe_preserve_order([m.group(1) for m in _TS_IMPORT_RE.finditer(text)])
    symbols: list[SymbolDef] = []
    for m in _TS_TYPE_RE.finditer(text):
        symbols.append(
            SymbolDef(name=m.group(2), kind=m.group(1), file=rel_path, line=_line_number(text, m.start()))
        )
    for m in _TS_FUNC_RE.finditer(text):
        sig = f"({m.group(2).strip()})"
        symbols.append(
            SymbolDef(name=m.group(1), kind="function", file=rel_path, line=_line_number(text, m.start()), signature=sig)
        )
    for m in _TS_ARROW_RE.finditer(text):
        sig = f"({m.group(2).strip()})"
        symbols.append(
            SymbolDef(name=m.group(1), kind="function", file=rel_path, line=_line_number(text, m.start()), signature=sig)
        )
    calls = _collect_regex_calls(text, rel_path, symbols)
    return FileIndex(path=rel_path, language=lang, symbols=tuple(symbols), imports=imports, calls=calls)


def _index_rust(text: str, rel_path: str) -> FileIndex:
    imports = _dedupe_preserve_order([m.group(1) for m in _RUST_USE_RE.finditer(text)])
    symbols: list[SymbolDef] = []
    for m in _RUST_TYPE_RE.finditer(text):
        symbols.append(
            SymbolDef(name=m.group(2), kind=m.group(1), file=rel_path, line=_line_number(text, m.start()))
        )
    for m in _RUST_FN_RE.finditer(text):
        symbols.append(
            SymbolDef(
                name=m.group(1),
                kind="function",
                file=rel_path,
                line=_line_number(text, m.start()),
                signature=f"({m.group(2).strip()})",
            )
        )
    calls = _collect_regex_calls(text, rel_path, symbols)
    return FileIndex(path=rel_path, language="rust", symbols=tuple(symbols), imports=imports, calls=calls)


def _index_cpp(text: str, rel_path: str, lang: str) -> FileIndex:
    imports = _dedupe_preserve_order([m.group(1) for m in _CPP_INC_RE.finditer(text)])
    symbols: list[SymbolDef] = []
    for m in _CPP_TYPE_RE.finditer(text):
        symbols.append(
            SymbolDef(name=m.group(2), kind=m.group(1).lower(), file=rel_path, line=_line_number(text, m.start()))
        )
    for m in _CPP_FN_RE.finditer(text):
        fn_name = m.group(1)
        if fn_name in _CALL_SKIP:
            continue
        symbols.append(
            SymbolDef(
                name=fn_name,
                kind="function",
                file=rel_path,
                line=_line_number(text, m.start()),
                signature=f"({m.group(2).strip()})",
            )
        )
    calls = _collect_regex_calls(text, rel_path, symbols)
    return FileIndex(path=rel_path, language=lang, symbols=tuple(symbols), imports=imports, calls=calls)


def _index_go(text: str, rel_path: str) -> FileIndex:
    raw_imports = [m.group(1) for m in _GO_IMPORT_SINGLE_RE.finditer(text)]
    for blk in _GO_IMPORT_BLOCK_RE.finditer(text):
        raw_imports.extend(m.group(1) for m in _GO_STRING_RE.finditer(blk.group(1)))
    imports = _dedupe_preserve_order(raw_imports)
    symbols: list[SymbolDef] = []
    for m in _GO_TYPE_RE.finditer(text):
        symbols.append(
            SymbolDef(name=m.group(1), kind=m.group(2), file=rel_path, line=_line_number(text, m.start()))
        )
    for m in _GO_FUNC_RE.finditer(text):
        symbols.append(
            SymbolDef(
                name=m.group(1),
                kind="function",
                file=rel_path,
                line=_line_number(text, m.start()),
                signature=f"({m.group(2).strip()})",
            )
        )
    calls = _collect_regex_calls(text, rel_path, symbols)
    return FileIndex(path=rel_path, language="go", symbols=tuple(symbols), imports=imports, calls=calls)


def _index_sql(text: str, rel_path: str) -> FileIndex:
    symbols: list[SymbolDef] = []
    defined: set[str] = set()
    for m in _SQL_CREATE_RE.finditer(text):
        kind = m.group(1).lower()
        name = m.group(2).strip('"')
        defined.add(name.lower())
        symbols.append(SymbolDef(name=name, kind=kind, file=rel_path, line=_line_number(text, m.start())))

    refs = _dedupe_preserve_order([m.group(1).strip('"') for m in _SQL_REF_RE.finditer(text)])
    calls = tuple(
        CallEdge(caller=rel_path, callee=ref, file=rel_path, line=1)
        for ref in refs
        if ref.lower() not in defined
    )
    return FileIndex(path=rel_path, language="sql", symbols=tuple(symbols), imports=refs, calls=calls)


def index_file(path: Path, rel_path: str) -> FileIndex | None:
    """Index a single source file into definitions, imports, and call edges."""
    lang = detect_language(path)
    if lang is None:
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    if lang == "python":
        return _index_python(text, rel_path)
    if lang in {"typescript", "javascript"}:
        return _index_ts_js(text, rel_path, lang)
    if lang == "rust":
        return _index_rust(text, rel_path)
    if lang in {"c", "cpp"}:
        return _index_cpp(text, rel_path, lang)
    if lang == "go":
        return _index_go(text, rel_path)
    if lang == "sql":
        return _index_sql(text, rel_path)
    return None


def build_repo_map(
    root: Path,
    max_files: int = 2000,
    max_file_bytes: int = 1_048_576,
) -> RepoMap:
    """Index supported files in ``root`` without descending into caches or symlinks."""
    t0 = time.perf_counter()
    resolved_root = root.resolve()
    if not resolved_root.exists():
        raise FileNotFoundError(f"Path does not exist: {resolved_root}")

    if resolved_root.is_file():
        idx = index_file(resolved_root, resolved_root.name)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return RepoMap(
            root=str(resolved_root),
            elapsed_ms=round(elapsed_ms, 3),
            files=(idx,) if idx is not None else (),
        )

    indexed: list[FileIndex] = []
    for dirpath, dirnames, filenames in os.walk(resolved_root, topdown=True, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if not is_excluded_dir(d) and d not in _EXTRA_SKIP_DIRS
        )
        rel_dir = Path(dirpath).relative_to(resolved_root)
        for filename in sorted(filenames):
            if len(indexed) >= max_files:
                break
            full = Path(dirpath) / filename
            if full.is_symlink() or detect_language(full) is None:
                continue
            try:
                if full.stat().st_size > max_file_bytes:
                    continue
            except OSError:
                continue
            rel = (rel_dir / filename).as_posix() if str(rel_dir) != "." else filename
            file_idx = index_file(full, rel)
            if file_idx is not None:
                indexed.append(file_idx)
        if len(indexed) >= max_files:
            break

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return RepoMap(
        root=str(resolved_root),
        elapsed_ms=round(elapsed_ms, 3),
        files=tuple(indexed),
    )


def _matches_symbol(candidate: str, target: str) -> bool:
    return candidate == target or candidate.rsplit(".", 1)[-1] == target


def find_definitions(repo_map: RepoMap, symbol_name: str) -> tuple[SymbolDef, ...]:
    """Return all symbol definitions matching ``symbol_name`` or its leaf name."""
    return tuple(
        sym
        for file_idx in repo_map.files
        for sym in file_idx.symbols
        if _matches_symbol(sym.name, symbol_name)
    )


def find_callers(repo_map: RepoMap, symbol_name: str) -> tuple[CallEdge, ...]:
    """Return all call edges invoking ``symbol_name`` or ``*.symbol_name``."""
    return tuple(
        edge
        for file_idx in repo_map.files
        for edge in file_idx.calls
        if _matches_symbol(edge.callee, symbol_name)
    )


def repo_map_to_dict(repo_map: RepoMap, symbol: str | None = None) -> dict[str, Any]:
    """Convert ``RepoMap`` or symbol query results to a JSON-serializable dictionary."""
    if symbol is not None:
        return {
            "root": repo_map.root,
            "elapsed_ms": repo_map.elapsed_ms,
            "symbol": symbol,
            "definitions": [asdict(s) for s in find_definitions(repo_map, symbol)],
            "callers": [asdict(c) for c in find_callers(repo_map, symbol)],
        }
    return {
        "root": repo_map.root,
        "elapsed_ms": repo_map.elapsed_ms,
        "file_count": len(repo_map.files),
        "files": [asdict(f) for f in repo_map.files],
    }


def format_repo_map(
    repo_map: RepoMap,
    symbol: str | None = None,
    include_external_calls: bool = False,
) -> str:
    """Render a compact text summary of definitions, imports, and call edges."""
    if symbol is not None:
        defs = find_definitions(repo_map, symbol)
        callers = find_callers(repo_map, symbol)
        lines = [f"Symbol: {symbol} (indexed {len(repo_map.files)} files in {repo_map.elapsed_ms:.1f}ms)"]
        lines.append("Definitions:")
        if defs:
            for d in defs:
                lines.append(f"  - {d.file}:{d.line} [{d.kind}] {d.name}{d.signature}")
        else:
            lines.append("  (none)")
        lines.append("Callers:")
        if callers:
            for c in callers:
                lines.append(f"  - {c.file}:{c.line} {c.caller} -> {c.callee}")
        else:
            lines.append("  (none)")
        return "\n".join(lines)

    defined_names = {
        sym.name.rsplit(".", 1)[-1]
        for file_idx in repo_map.files
        for sym in file_idx.symbols
    }
    lines = [f"Repo map: {len(repo_map.files)} files indexed in {repo_map.elapsed_ms:.1f}ms"]
    for file_idx in repo_map.files:
        lines.append(f"{file_idx.path} ({file_idx.language}):")
        if file_idx.symbols:
            sym_text = ", ".join(f"{s.name}{s.signature}" for s in file_idx.symbols)
            lines.append(f"  defs: {sym_text}")
        if file_idx.imports:
            lines.append(f"  imports: {', '.join(file_idx.imports)}")
        relevant_calls = [
            c
            for c in file_idx.calls
            if include_external_calls or c.callee.rsplit(".", 1)[-1] in defined_names
        ]
        if relevant_calls:
            call_text = ", ".join(f"{c.caller}->{c.callee}" for c in relevant_calls)
            lines.append(f"  calls: {call_text}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Build CLI parser for ``titan-map``."""
    parser = argparse.ArgumentParser(
        description="Index symbol definitions, imports, and call edges across a repository."
    )
    parser.add_argument(
        "root",
        nargs="?",
        type=Path,
        default=Path("."),
        help="Repository directory or file to index (default: current directory).",
    )
    parser.add_argument(
        "--symbol",
        default=None,
        help="Filter output to definitions and callers of a specific symbol.",
    )
    parser.add_argument(
        "--include-external-calls",
        action="store_true",
        help="Include calls to symbols not defined inside the workspace.",
    )
    parser.add_argument(
        "--max-files",
        type=int,
        default=2000,
        help="Maximum files to index (default: 2000).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for ``titan-map``."""
    args = build_parser().parse_args(argv)
    rmap = build_repo_map(args.root, max_files=args.max_files)
    if args.json:
        print(json.dumps(repo_map_to_dict(rmap, symbol=args.symbol), indent=2))
    else:
        print(
            format_repo_map(
                rmap,
                symbol=args.symbol,
                include_external_calls=args.include_external_calls,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
