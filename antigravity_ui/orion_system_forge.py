#!/usr/bin/env python3
"""Orion V8.0 System Forge — Big-Code Symbol Grapher & Transactional Multi-File Build Sandbox.
Zero AI routing / zero model checkers. Pure systems engineering infrastructure.
"""
import ast
import json
import os
import re
import shutil
import subprocess  # nosec B404
import tempfile
import time
from pathlib import Path
from typing import Any

SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "target", "build",
    "dist", ".next", ".cache", ".pytest_cache", ".mypy_cache", "coverage",
}
CODE_EXTS = {
    ".py", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".rs",
    ".ts", ".tsx", ".js", ".jsx", ".go", ".zig", ".java",
}


def _extract_python_outline(src: str) -> dict[str, list[str]]:
    imports, symbols = [], []
    try:
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    imports.append(a.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module)
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                symbols.append(f"class {node.name} (L{node.lineno}-L{node.end_lineno}): [{', '.join(methods[:12])}]")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = [a.arg for a in node.args.args]
                symbols.append(f"def {node.name}({', '.join(args[:8])}) (L{node.lineno}-L{node.end_lineno})")
    except SyntaxError:
        symbols.append("[syntax_error: fallback line scan]")
    return {"imports": sorted(set(imports))[:20], "symbols": symbols[:40]}


def _extract_regex_outline(src: str, ext: str) -> dict[str, list[str]]:
    imports, symbols = [], []
    for ln_no, ln in enumerate(src.splitlines(), 1):
        s = ln.strip()
        if not s or s.startswith("//") or s.startswith("/*") or s.startswith("*"):
            continue
        if ext in (".cpp", ".cc", ".cxx", ".c", ".h", ".hpp"):
            m = re.match(r'^#include\s+[<"]([^>"]+)[>"]', s)
            if m:
                imports.append(m.group(1))
                continue
            m = re.match(r'^(?:template\s*<[^>]+>\s*)?(struct|class|namespace|enum\s+class)\s+([A-Za-z_]\w*)', s)
            if m:
                symbols.append(f"{m.group(1)} {m.group(2)} (L{ln_no})")
                continue
            m = re.match(r'^(?:static\s+|inline\s+|virtual\s+|constexpr\s+)*[A-Za-z_][\w:<>,\s\*&]+\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*(?:const\s*)?\{?$', s)
            if m and m.group(1) not in ("if", "for", "while", "switch", "catch"):
                symbols.append(f"fn {m.group(1)}() (L{ln_no})")
        elif ext in (".rs", ".zig"):
            m = re.match(r'^(?:pub\s+)?(?:async\s+)?(fn|struct|enum|trait|impl|mod)\s+([A-Za-z_]\w*)', s)
            if m:
                symbols.append(f"{m.group(1)} {m.group(2)} (L{ln_no})")
            m = re.match(r'^use\s+([^;]+);', s)
            if m:
                imports.append(m.group(1).strip())
        elif ext in (".ts", ".tsx", ".js", ".jsx"):
            m = re.match(r'^import\s+.*from\s+["\']([^"\']+)["\']', s)
            if m:
                imports.append(m.group(1))
            m = re.match(r'^(?:export\s+)?(?:default\s+)?(?:async\s+)?(class|function|interface|type)\s+([A-Za-z_]\w*)', s)
            if m:
                symbols.append(f"{m.group(1)} {m.group(2)} (L{ln_no})")
        elif ext == ".go":
            m = re.match(r'^(func|type)\s+(?:\([^)]+\)\s*)?([A-Za-z_]\w*)', s)
            if m:
                symbols.append(f"{m.group(1)} {m.group(2)} (L{ln_no})")
    return {"imports": sorted(set(imports))[:20], "symbols": symbols[:40]}


def index_repository(repo_path: str, max_files: int = 160) -> dict[str, Any]:
    """Build a compact multi-file symbol & dependency map for huge codebases."""
    root = Path(repo_path).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(f"Path not found: {root}")
    entries: list[dict[str, Any]] = []
    total_lines = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for fn in sorted(filenames):
            p = Path(dirpath) / fn
            if p.suffix.lower() not in CODE_EXTS or p.is_symlink():
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            n_lines = text.count("\n") + 1
            total_lines += n_lines
            rel = str(p.relative_to(root))
            info = _extract_python_outline(text) if p.suffix.lower() == ".py" else _extract_regex_outline(text, p.suffix.lower())
            entries.append({"file": rel, "lines": n_lines, "imports": info["imports"], "symbols": info["symbols"]})
            if len(entries) >= max_files:
                break
        if len(entries) >= max_files:
            break
    entries.sort(key=lambda x: x["lines"], reverse=True)
    return {
        "root": str(root),
        "file_count": len(entries),
        "total_lines": total_lines,
        "files": entries,
    }


def format_repo_map(index: dict[str, Any], char_budget: int = 16000) -> str:
    out = [f"# SYSTEM ARCHITECTURE MAP: {index['root']} ({index['file_count']} files, {index['total_lines']} LOC)"]
    used = len(out[0])
    for f in index["files"]:
        blk = f"\n## {f['file']} ({f['lines']} LOC)"
        if f["imports"]:
            blk += f"\n  deps: {', '.join(f['imports'][:10])}"
        if f["symbols"]:
            blk += "\n  syms: " + " | ".join(f["symbols"][:14])
        if used + len(blk) > char_budget:
            out.append(f"\n... ({index['file_count'] - len(out) + 1} smaller files omitted for budget)")
            break
        out.append(blk)
        used += len(blk)
    return "\n".join(out)


def parse_multifile_patch(patch_text: str) -> list[dict[str, Any]]:
    """Parse coordinated multi-file edits:
    Format A (full file):   <<<FILE: rel/path>>> ... <<<END_FILE>>>
    Format B (diff blocks): <<<EDIT: rel/path>>> with <<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE
    """
    ops = []
    for m in re.finditer(r"<<<FILE:\s*([^\n>]+?)\s*>>>\s*\n([\s\S]*?)\n<<<END_FILE>>>", patch_text or ""):
        ops.append({"kind": "write", "path": m.group(1).strip(), "content": m.group(2)})
    for m in re.finditer(r"<<<EDIT:\s*([^\n>]+?)\s*>>>\s*\n([\s\S]*?)(?=\n<<<(?:EDIT|FILE):|\Z)", patch_text or ""):
        rel = m.group(1).strip()
        body = m.group(2)
        hunks = re.findall(r"<<<<<<< SEARCH\s*\n([\s\S]*?)\n=======\s*\n([\s\S]*?)\n>>>>>>> REPLACE", body)
        if hunks:
            ops.append({"kind": "edit", "path": rel, "hunks": hunks})
    return ops


def _apply_ops_in_dir(base_dir: Path, ops: list[dict[str, Any]]) -> tuple[bool, str, list[str]]:
    touched: list[str] = []
    for op in ops:
        rel = op["path"]
        if (
            not rel
            or Path(rel).is_absolute()
            or ".." in Path(rel).parts
            or any(x in SKIP_DIRS for x in Path(rel).parts)
        ):
            return False, f"Unsafe path traversal rejected: {rel}", touched
        target = (base_dir / rel).resolve()
        if not target.is_relative_to(base_dir.resolve()) or target != base_dir.resolve() / rel:
            return False, f"Path escapes workspace root: {rel}", touched
        if op["kind"] == "write":
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(op["content"] + ("\n" if not op["content"].endswith("\n") else ""), encoding="utf-8")
            touched.append(rel)
        elif op["kind"] == "edit":
            if not target.is_file():
                return False, f"Cannot edit missing file: {rel}", touched
            cur = target.read_text(encoding="utf-8", errors="replace")
            for s_txt, r_txt in op["hunks"]:
                if s_txt in cur:
                    cur = cur.replace(s_txt, r_txt, 1)
                else:
                    s_lines = [ln.rstrip() for ln in s_txt.splitlines()]
                    c_lines = cur.splitlines()
                    c_trim = [ln.rstrip() for ln in c_lines]
                    n = len(s_lines)
                    matched = False
                    for idx in range(len(c_trim) - n + 1):
                        if c_trim[idx : idx + n] == s_lines:
                            cur = "\n".join(c_lines[:idx] + r_txt.splitlines() + c_lines[idx + n :]) + "\n"
                            matched = True
                            break
                    if not matched:
                        return False, f"SEARCH block not found in {rel}: {s_txt[:120]}", touched
            target.write_text(cur, encoding="utf-8")
            touched.append(rel)
    return True, "ok", sorted(set(touched))


def transactional_apply_and_verify(
    repo_path: str, patch_text: str, verify_cmd: str, timeout: int = 180, commit_on_pass: bool = True
) -> dict[str, Any]:
    """Apply multi-file edits inside an isolated sandbox, run build/tests, commit ONLY if exit code == 0."""
    root = Path(repo_path).expanduser().resolve()
    if not root.is_dir() or not verify_cmd.strip():
        return {
            "ok": False,
            "committed": False,
            "stage": "validation",
            "error": "Directory and verification command required",
        }
    ops = parse_multifile_patch(patch_text)
    if not ops:
        return {"ok": False, "committed": False, "stage": "parse", "error": "No valid <<<FILE:>>> or <<<EDIT:>>> blocks found."}

    # Canonicalize Windows short TEMP paths before checking descendant paths.
    tmp_root = Path(tempfile.mkdtemp(prefix="orion_forge_")).resolve()
    sandbox = tmp_root / "ws"
    try:
        shutil.copytree(root, sandbox, ignore=shutil.ignore_patterns(*SKIP_DIRS), symlinks=True)
        originals = {}
        for op in ops:
            rel = op["path"]
            path = sandbox / rel
            if not path.resolve().is_relative_to(sandbox) or path.resolve() != path:
                return {"ok": False, "committed": False, "stage": "validation", "error": "Unsafe patch path"}
            originals[rel] = path.read_bytes() if path.is_file() else None
        ok, msg, touched = _apply_ops_in_dir(sandbox, ops)
        if not ok:
            return {"ok": False, "committed": False, "stage": "patch", "error": msg, "touched": touched}

        tested = {rel: (sandbox / rel).read_bytes() for rel in touched}
        t0 = time.time()
        from orion_commands import arguments
        from orion_commands import run as run_local_tool

        proc = run_local_tool(arguments(verify_cmd), cwd=str(sandbox), capture_output=True, text=True, timeout=timeout)
        wall = round(time.time() - t0, 2)
        passed = proc.returncode == 0
        committed = False
        if passed and commit_on_pass:
            # Compare the original bytes once more before publishing any verified file.
            for rel in touched:
                path = root / rel
                if path.resolve() != path or (path.read_bytes() if path.is_file() else None) != originals[rel]:
                    return {
                        "ok": False,
                        "committed": False,
                        "stage": "conflict",
                        "error": f"Changed during verification: {rel}",
                    }
                if (sandbox / rel).is_symlink() or (sandbox / rel).read_bytes() != tested[rel]:
                    return {
                        "ok": False,
                        "committed": False,
                        "stage": "conflict",
                        "error": f"Test modified source: {rel}",
                    }
            applied = []
            try:
                for rel in touched:
                    dest = root / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
                        out.write(tested[rel])
                        staged = Path(out.name)
                    try:
                        shutil.copymode(sandbox / rel, staged)
                        os.replace(staged, dest)
                        applied.append(rel)
                    finally:
                        staged.unlink(missing_ok=True)
            except OSError as exc:
                for rel in reversed(applied):
                    original = originals[rel]
                    if original is None:
                        (root / rel).unlink(missing_ok=True)
                    else:
                        (root / rel).write_bytes(original)
                return {"ok": False, "committed": False, "stage": "commit", "error": str(exc)}
            committed = True
        return {
            "ok": passed,
            "committed": committed,
            "returncode": proc.returncode,
            "wall_sec": wall,
            "touched": touched,
            "stdout_tail": proc.stdout[-2500:],
            "stderr_tail": proc.stderr[-2500:],
        }
    except (ValueError, OSError) as exc:
        return {"ok": False, "committed": False, "stage": "verify", "error": str(exc)}
    except subprocess.TimeoutExpired:
        return {"ok": False, "committed": False, "stage": "verify", "error": f"Verification timed out after {timeout}s"}
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def repo_context(repo_path: str, file_paths: list[str] | None = None, char_budget: int = 14000) -> str:
    """Ground reasoning in the declared repo. Never scan a common ancestor outside it."""
    if not repo_path:
        return ""
    root = Path(repo_path).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("repo_path must be a repository directory")
    index = index_repository(str(root), max_files=1000)
    targets = set()
    for raw in file_paths or []:
        p = (root / re.sub(r":\d+-\d+$", "", str(raw))).resolve()
        if p.is_relative_to(root):
            targets.add(str(p.relative_to(root)))
    coverage = {}
    report = root / "coverage.json"
    if report.is_file() and not report.is_symlink() and report.stat().st_size <= 8000000:
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
            for name, row in data["files"].items():
                hit = float(row["summary"]["percent_covered"])
                if 0 <= hit <= 100:
                    coverage[str((root / name).resolve().relative_to(root))] = f"{hit:.1f}%"
        except (ValueError, KeyError, AttributeError, TypeError, OSError):
            pass
    lookup: dict[str, set[str]] = {}
    for row in index["files"]:
        path = Path(row["file"])
        for symbol in (path.name, path.stem, ".".join(path.with_suffix("").parts)):
            lookup.setdefault(symbol, set()).add(row["file"])
    neighbors = set()
    for row in index["files"]:
        deps = set()
        for imp in row["imports"]:
            linked = lookup.get(imp) or lookup.get(imp.split(".")[-1], set())
            if len(linked) <= 3:
                deps.update(linked)
        if row["file"] in targets:
            neighbors.update(deps)
        elif deps & targets:
            neighbors.add(row["file"])
        row["imports"] = sorted(deps) + [x for x in row["imports"] if x not in deps]
        row["symbols"].insert(0, "coverage.json: " + coverage.get(row["file"], "unreported"))
    index["files"].sort(
        key=lambda f: (f["file"] not in targets, f["file"] not in neighbors, "test" not in f["file"].lower())
    )
    return format_repo_map(index, char_budget=max(512, min(char_budget, 24000)))
