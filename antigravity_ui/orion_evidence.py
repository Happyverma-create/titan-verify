"""Local execution evidence. Test programs must be trusted. Critics only submit data."""

from __future__ import annotations

import hashlib
import itertools
import os
import random
import shutil
import subprocess  # nosec B404 - runs local compilers and test artifacts
import sys
import tempfile
import time
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

CPP = {"cpp", "c++", "cxx", "cc", "cpp23"}
MAX_CASES = 512
MAX_CAPTURE = 1024 * 1024
_CASE_WORKERS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="orion-case")


def generated_cases(spec: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    """Use an explicit input contract. Never infer the format from a problem name."""
    if not spec:
        return [], {}
    kind = spec["kind"]
    n = int(spec.get("count", 24))
    lo, hi = int(spec.get("min", -20)), int(spec.get("max", 20))
    size = int(spec.get("size", 12))
    if not (1 <= n <= MAX_CASES and -(2**63) <= lo <= hi < 2**63 and 1 <= size <= 256):
        raise ValueError("Invalid case count, range or size")
    rng = random.Random(int(spec.get("seed", 0)))  # nosec B311 - deterministic test fixtures
    cases = []
    oracle = {}
    for i in range(n):
        x = [lo, hi, max(lo, min(0, hi)), max(lo, min(1, hi)), max(lo, min(-1, hi))]
        if kind == "integer":
            data = str(x[i] if i < len(x) else rng.randint(lo, hi)) + "\n"
        elif kind in ("int_array", "array_sum", "points"):
            count = [1, size, size, 1][i] if i < 4 else rng.randint(1, size)
            values = [
                str(x[i] if i < 4 else rng.randint(lo, hi)) for _ in range(count * (2 if kind == "points" else 1))
            ]
            data = (
                str(count)
                + "\n"
                + (
                    "\n".join(f"{u} {v}" for u, v in zip(values[::2], values[1::2], strict=True))
                    if kind == "points"
                    else " ".join(values)
                )
                + "\n"
            )
            if kind == "array_sum":
                oracle[data] = str(sum(map(int, values)))
        elif kind == "rectangle":
            # Four unordered integer points, output 1 for a nondegenerate rectangle, else 0.
            # Exact equal diagonals with shared midpoint vs exhaustive perpendicular sides.
            if hi - lo < 2:
                raise ValueError("Rectangle inputs need at least three coordinate values")
            points = [(rng.randint(lo, hi), rng.randint(lo, hi)) for _ in range(4)]
            if i % 4 == 0:
                a = rng.randint(lo, hi - 2)
                b = rng.randint(lo, hi - 2)
                points = [(a, b + 1), (a + 1, b), (a + 1, b + 2), (a + 2, b + 1)]
            elif i % 4 == 1:
                points = [(lo, lo), (lo, hi), (hi, lo), (hi, hi)]
            elif i % 4 == 2:
                points[3] = points[0]
            rng.shuffle(points)
            data = "".join(f"{u} {v}\n" for u, v in points)
            distinct = len(set(points)) == 4
            diag = side = False
            if distinct:
                for (a, b), (c, d), (e, f), (g, h) in itertools.permutations(points):
                    if (a + e, b + f) == (c + g, d + h):
                        diag |= (a - e) ** 2 + (b - f) ** 2 == (c - g) ** 2 + (d - h) ** 2
                        side |= (c - a) * (g - a) + (d - b) * (h - b) == 0
            if diag != side:
                raise ArithmeticError("Independent geometry oracles disagree")
            oracle[data] = str(int(diag))
        else:
            raise ValueError("Unknown fuzz input kind")
        cases.append(data)
    return list(dict.fromkeys(cases)), oracle


class Execution:
    """Per-verification time budget, clean child environment and bounded output."""

    def __init__(self, root: Path, timeout: float):
        self.root = root
        self.end = time.monotonic() + min(180, max(0.01, timeout))
        self.env = {
            k: os.environ[k]
            for k in (
                "PATH",
                "SYSTEMROOT",
                "LD_LIBRARY_PATH",
                "RUSTUP_HOME",
                "CARGO_HOME",
                "PATHEXT",
                "COMSPEC",
                "LIB",
                "LIBPATH",
                "INCLUDE",
                "PROGRAMFILES",
                "PROGRAMFILES(X86)",
                "PROGRAMDATA",
            )
            if k in os.environ
        }
        if os.name == "nt":
            self.env.setdefault("RUSTUP_HOME", str(Path.home() / ".rustup"))
            self.env.setdefault("CARGO_HOME", str(Path.home() / ".cargo"))
        self.env.update(
            HOME=str(root),
            TMPDIR=str(root),
            USERPROFILE=str(root),
            APPDATA=str(root),
            LOCALAPPDATA=str(root),
            TMP=str(root),
            TEMP=str(root),
            PYTHONUTF8="1",
            LANG="C.UTF-8",
            PYTHONDONTWRITEBYTECODE="1",
            ASAN_OPTIONS="detect_leaks=0:halt_on_error=1",
            UBSAN_OPTIONS="halt_on_error=1",
        )

    def run(self, cmd: list[str], data: str = "", limit: float = 5) -> subprocess.CompletedProcess[str]:
        left = min(limit, self.end - time.monotonic())
        if left <= 0:
            raise TimeoutError("Execution budget exhausted")
        cap = shutil.which("prlimit")
        if cap and sys.platform == "linux":
            cmd = [cap, "--fsize=67108864", f"--cpu={int(left) + 2}", "--", *cmd]
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            proc = subprocess.run(  # nosec B603 - trusted local artifact and explicit argv
                cmd, input=data.encode(), cwd=self.root, env=self.env, stdout=out, stderr=err, timeout=left
            )
            out.seek(0)
            err.seek(0)
            result = out.read(MAX_CAPTURE + 1)
            if len(result) > MAX_CAPTURE:
                raise ValueError("stdout exceeds verification budget")
            return subprocess.CompletedProcess(
                cmd, proc.returncode, result.decode(), err.read(65536).decode(errors="replace")
            )

    def build(self, code: str, lang: str, name: str, sanitize: bool = False) -> list[str]:
        if lang in ("python", "py"):
            src = self.root / (name + ".py")
            compile(code, str(src), "exec")
            src.write_text(code, encoding="utf-8")
            return [sys.executable, "-B", str(src)]
        exe = self.root / (name + ".exe" if os.name == "nt" else name)
        if lang in CPP:
            src = exe.with_suffix(".cpp")
            flags = (
                ["-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
                if sanitize
                else ["-O3"]
            )
            if sanitize and sys.platform == "linux":
                flags.append("-no-pie")
            cmd = [shutil.which("g++") or "clang++", "-std=c++23", "-Wall", "-Wextra", *flags, str(src), "-o", str(exe)]
        elif lang in ("rs", "rust"):
            src = exe.with_suffix(".rs")
            cmd = ["rustc", "-O", "--edition=2021", "-C", "overflow-checks=yes", str(src), "-o", str(exe)]
        elif lang == "go":
            src = exe.with_suffix(".go")
            cmd = ["go", "build", "-o", str(exe), str(src)]
        else:
            raise ValueError(f"Unsupported language {lang}")
        src.write_text(code, encoding="utf-8")
        cp = self.run(cmd, limit=45)
        if cp.returncode and lang in CPP and "c++23" in cp.stderr and "unrecognized" in cp.stderr:
            cmd[1] = "-std=c++20"
            cp = self.run(cmd, limit=45)
        if cp.returncode:
            raise ValueError(f"{name} build failed: {cp.stderr[-1000:]}")
        return [str(exe)]


def _isolated_python(
    code: str, name: str, inp: str, end: float, limit: float, driver: str
) -> tuple[subprocess.CompletedProcess[str], float]:
    """Each example gets its own source, home directory and working directory."""
    with tempfile.TemporaryDirectory(prefix="orion_case_") as td:
        if time.monotonic() >= end:
            raise TimeoutError("Execution budget exhausted in queue")
        run = Execution(Path(td), end - time.monotonic())
        run.end = end
        cmd = run.build(code, "python", name)
        if driver:
            cmd = [sys.executable, "-B", "-c", driver]
        start = time.perf_counter()
        cp = run.run(cmd, inp, limit=limit)
        return cp, time.perf_counter() - start


def python_cases(
    code: str, inputs: list[str], end: float, name: str, *, limit: float = 5, driver: str = "", width: int = 3
) -> Generator[tuple[subprocess.CompletedProcess[str], float], None, None]:
    """Bound fan-out and consume in input order to keep counterexamples stable.

    Never use this path for a harness or reference sharing a workspace.
    """
    for start in range(0, len(inputs), width):
        jobs = [
            _CASE_WORKERS.submit(_isolated_python, code, name, x, end, limit, driver)
            for x in inputs[start : start + width]
        ]
        try:
            for job in jobs:
                yield job.result(timeout=max(0.001, end - time.monotonic()))
        finally:
            for job in jobs:
                job.cancel()
            # Do not let a still-running public check overlap the holdout.
            for job in jobs:
                if not job.cancelled():
                    job.exception()


def verify(
    code: str,
    language: str = "python",
    test_harness: str = "",
    reference_code: str = "",
    diff_inputs: list[str] | None = None,
    sanitize: bool = True,
    timeout: float = 45,
    fuzz: dict[str, Any] | None = None,
    expected_outputs: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Smoke tests are recorded separately from externally checked results."""
    lang = language.lower().strip()
    checks: list[dict[str, Any]] = []
    report: dict[str, Any] = {
        "ok": False,
        "verified": False,
        "language": lang,
        "checks": checks,
        "counterexample": None,
        "release_ms": None,
        "sha256": hashlib.sha256(code.encode()).hexdigest(),
        "cases_passed": 0,
    }
    stage = "inputs"
    try:
        if not code.strip():
            raise ValueError("Empty candidate")
        auto, oracle = generated_cases(fuzz or {})
        for key, val in (expected_outputs or {}).items():
            if key in oracle and oracle[key] != str(val).strip():
                raise ValueError("Conflicting expected outputs")
            oracle[key] = str(val).strip()
        inputs = list(dict.fromkeys([*map(str, diff_inputs or []), *auto, *oracle]))
        if len(inputs) > MAX_CASES or any(len(t) > 1_000_000 for t in inputs):
            raise ValueError("Input budget exceeded")
        if not inputs and (reference_code.strip() or not test_harness.strip()):
            raise ValueError("Provide executable cases for a reference, or a test harness")
        with tempfile.TemporaryDirectory(prefix="orion_evidence_") as td:
            root = Path(td)
            run = Execution(root, timeout)
            stage = "build"
            release = run.build(code, lang, "sol")
            checks.append({"name": "build", "ok": True})
            san = None
            if sanitize and lang in CPP:
                stage = "sanitizer_build"
                san = run.build(code, lang, "checked", True)
                checks.append({"name": stage, "ok": True})
            stage = "reference_build"
            ref = None
            if reference_code.strip():
                ref = run.build(reference_code, lang, "ref")
                checks.append({"name": stage, "ok": True})
            elapsed = 0.0
            validated = 0
            parallel = None
            if lang in ("python", "py") and not ref and not test_harness.strip() and len(inputs) > 1:
                parallel = python_cases(code, inputs, run.end, "sol")
            # Run the independent reference before the candidate gets control.
            try:
                for inp in inputs:
                    report["counterexample"] = inp[:1000]
                    expected = oracle.get(inp)
                    if ref:
                        stage = "reference_run"
                        refout = run.run(ref, inp)
                        if refout.returncode:
                            raise ValueError("Reference execution failed: " + refout.stderr[-600:])
                        if expected is not None and refout.stdout.strip() != expected:
                            raise ValueError("Independent oracles disagree")
                        expected = refout.stdout.strip()
                    stage = "release_run"
                    if parallel is not None:
                        actual, duration = next(parallel)
                        elapsed += duration
                    else:
                        t = time.perf_counter()
                        actual = run.run(release, inp)
                        elapsed += time.perf_counter() - t
                    if actual.returncode:
                        raise ValueError(f"exit {actual.returncode}: " + actual.stderr[-1000:])
                    if san:
                        stage = "sanitizer_run"
                        checked = run.run(san, inp)
                        if checked.returncode or checked.stdout.strip() != actual.stdout.strip():
                            raise ValueError(f"Sanitizer or dual-build divergence: {checked.stderr[-1200:]}")
                    if expected is not None:
                        stage = "differential"
                        if expected != actual.stdout.strip():
                            report.update(expected=expected[:500], got=actual.stdout.strip()[:500])
                            raise ValueError("Output differs from oracle")
                        validated += 1
                    report["cases_passed"] += 1
            finally:
                if parallel is not None:
                    parallel.close()
            report["counterexample"] = None
            if inputs:
                report["release_ms"] = round(1000 * elapsed / len(inputs), 3)
                checks.append(
                    {
                        "name": "execution",
                        "ok": True,
                        "cases": len(inputs),
                        "compared": validated,
                        "sanitized": bool(san),
                    }
                )
            if test_harness.strip():
                stage = "harness"
                if lang in ("python", "py"):
                    # A dummy harness that never loads the artifact is not proof.
                    (root / "test_harness.py").write_text(test_harness, encoding="utf-8")
                    driver = "import os,sys,runpy\nseen=[]\ndef trace(frame,event,arg):\n if os.path.realpath(frame.f_code.co_filename)==os.path.realpath('sol.py'): seen.append(True); sys.settrace(None)\nsys.settrace(trace)\nrunpy.run_path('test_harness.py',run_name='__main__')\nif not seen: raise ValueError('harness did not exercise sol.py')"
                    cmds = [[sys.executable, "-c", driver]]
                else:
                    from orion_commands import arguments

                    if "{bin}" not in test_harness:
                        raise ValueError("Native test harness must use {bin}")
                    cmds = []
                    for bin_cmd in [release] + ([san] if san and "{san_bin}" not in test_harness else []):
                        source = next(path for path in root.glob("sol.*") if path.suffix != ".exe")
                        cmds.append([
                            arg.replace("{bin}", bin_cmd[0]).replace("{san_bin}", (san or release)[0]).replace("{src}", str(source))
                            for arg in arguments(test_harness)
                        ])
                for cmd in cmds:
                    result = run.run(cmd, limit=timeout)
                    if result.returncode:
                        raise ValueError(result.stderr[-900:] or f"harness exit {result.returncode}")
                checks.append({"name": stage, "ok": True})
            report.update(ok=True, verified=bool(test_harness.strip() or (validated and validated == len(inputs))))
            return report
    except (
        OSError,
        ValueError,
        TypeError,
        SyntaxError,
        ArithmeticError,
        KeyError,
        subprocess.TimeoutExpired,
        TimeoutError,
    ) as exc:
        checks.append({"name": stage, "ok": False, "error": str(exc)[:1400]})
        return report


def replay(
    path: Path,
    claims: list[dict[str, Any]],
    cases: dict[str, str],
    cache: dict[tuple[str, str, str], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Only caller-authorized cases, never a critic's command, oracle or file path."""
    valid = []
    rejected = []
    src = path.read_text(encoding="utf-8")
    lines = len(src.splitlines())
    for item in claims[:16]:
        if (
            not isinstance(item, dict)
            or type(item.get("line")) is not int
            or not 1 <= item["line"] <= lines
            or not isinstance(item.get("stdin"), str)
            or item["stdin"] not in cases
            or not isinstance(item.get("claim"), str)
        ):
            rejected.append("Missing authorized case, claim or valid line")
            continue
        valid.append(item)
    confirmed = []
    if valid:
        with tempfile.TemporaryDirectory(prefix="orion_replay_") as td:
            run = Execution(Path(td), 35)
            lang = path.suffix[1:].lower()
            try:
                cmd = None
                digest = hashlib.sha256(src.encode()).hexdigest()
                if cache is None:
                    cache = {}
                for item in valid:
                    data = item["stdin"]
                    key = (str(path), digest, data)
                    if key not in cache:
                        if cmd is None:
                            cmd = run.build(src, lang, "target", lang in CPP)
                        cache[key] = run.run(cmd, data)
                    p = cache[key]
                    expected = str(cases[data]).strip()
                    if p.returncode or p.stdout.strip() != expected:
                        confirmed.append(
                            {
                                "file": str(path),
                                "line": item["line"],
                                "claim": item["claim"][:300],
                                "stdin": data[:1000],
                                "expected": expected[:400],
                                "actual": p.stdout.strip()[:400],
                                "exit": p.returncode,
                                "stderr": p.stderr[-500:],
                            }
                        )
                    else:
                        rejected.append("Trigger passed")
            except (OSError, SyntaxError, ValueError, TimeoutError, subprocess.TimeoutExpired) as exc:
                rejected.extend([str(exc)[:180]] * (min(len(claims), 16) - len(rejected) - len(confirmed)))
                return {"confirmed": confirmed, "rejected": rejected, "error": str(exc)[:180]}
    return {"confirmed": confirmed, "rejected": rejected}


def validate_comparison(cases: dict[str, str], challengers: dict[str, dict[str, Any]]) -> None:
    """Check completeness before spending a request or starting a compiler."""
    if not isinstance(cases, dict) or not 1 <= len(cases) <= MAX_CASES:
        raise ValueError("Supply 1 to 512 holdout cases")
    if any(not isinstance(v, str) or len(v) > MAX_CAPTURE for kv in cases.items() for v in kv):
        raise ValueError("Cases must contain bounded strings")
    if not isinstance(challengers, dict) or len(challengers) > 4:
        raise ValueError("Supply at most four comparison entries")
    for name, item in challengers.items():
        if not isinstance(name, str) or not name.strip() or len(name) > 80 or not isinstance(item, dict):
            raise ValueError("Invalid comparison entry")
        if ("outputs" in item) == ("code" in item):
            raise ValueError("Each entry needs either code or saved outputs")
        if "outputs" in item:
            outputs = item["outputs"]
            if (
                not isinstance(outputs, dict)
                or outputs.keys() != cases.keys()
                or not all(isinstance(v, str) and len(v) <= MAX_CAPTURE for v in outputs.values())
            ):
                raise ValueError("Saved outputs must cover exactly the same cases")
        elif (
            not isinstance(item["code"], str)
            or not item["code"].strip()
            or len(item["code"]) > 1_000_000
            or not isinstance(item.get("language", "python"), str)
        ):
            raise ValueError("Invalid source or language")


def compare(
    candidate: dict[str, Any],
    holdout_outputs: dict[str, str],
    challengers: dict[str, dict[str, Any]] | None = None,
    timeout: float = 90,
) -> dict[str, Any]:
    """Score frozen artifacts or recorded answers. No model call or feedback to the solver."""
    import concurrent.futures
    import json

    cases = holdout_outputs
    others = {} if challengers is None else challengers
    validate_comparison(cases, others)
    validate_comparison(cases, {"candidate": candidate})
    order = sorted(cases)

    def digest(data: dict[str, str]) -> str:
        return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    # A uniform cap for each entrant prevents one slow program consuming another's time.
    cap = min(180.0, max(0.1, float(timeout))) / ((len(others) + 2) // 2)

    def evaluate(item: dict[str, Any]) -> tuple[dict[str, Any], list[bool] | None]:
        marks = []
        if "outputs" in item:
            summary: dict[str, Any] = {"type": "recorded", "sha256": digest(item["outputs"])}
            marks = [item["outputs"][inp].strip() == cases[inp].strip() for inp in order]
        else:
            code = item["code"]
            lang = item.get("language", "python").lower().strip()
            summary = {"type": "program", "language": lang, "sha256": hashlib.sha256(code.encode()).hexdigest()}
            try:
                with tempfile.TemporaryDirectory(prefix="orion_holdout_") as tmp:
                    run = Execution(Path(tmp), cap)
                    cmd = run.build(code, lang, "candidate")
                    checked = run.build(code, lang, "checked", True) if lang in CPP else None
                    parallel = None
                    if lang in ("python", "py") and len(order) > 1:
                        parallel = python_cases(code, order, run.end, "candidate")
                    try:
                        for inp in order:
                            cp = next(parallel)[0] if parallel is not None else run.run(cmd, inp)
                            passed = cp.returncode == 0 and cp.stdout.strip() == cases[inp].strip()
                            if passed and checked:
                                san = run.run(checked, inp)
                                passed = san.returncode == 0 and san.stdout.strip() == cp.stdout.strip()
                            marks.append(passed)
                    finally:
                        if parallel is not None:
                            parallel.close()
            except (SyntaxError, OSError, ValueError, TimeoutError, subprocess.TimeoutExpired) as exc:
                return {**summary, "status": "inconclusive", "error": type(exc).__name__, "completed": len(marks)}, None
        return {**summary, "status": "completed", "passed": sum(marks), "total": len(marks)}, marks

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(evaluate, [candidate, *others.values()]))
    main, base = results[0]
    paired: dict[str, dict[str, Any]] = {}
    for label, (_, marks) in zip(others, results[1:], strict=True):
        if base is None or marks is None:
            paired[label] = {"status": "inconclusive"}
            continue
        counts = dict.fromkeys(("wins", "losses", "both_pass", "both_fail"), 0)
        for a, b in zip(base, marks, strict=True):
            counts["both_pass" if a and b else "wins" if a else "losses" if b else "both_fail"] += 1
        paired[label] = counts
    return {
        "suite_sha256": digest(cases),
        "candidate": main,
        "verified": base is not None and all(base),
        "challengers": {name: result[0] for name, result in zip(others, results[1:], strict=True)},
        "comparisons": paired,
    }
