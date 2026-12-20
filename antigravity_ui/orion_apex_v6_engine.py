#!/usr/bin/env python3
"""Orion Intelligence 6.0 (V14 — OMNI-APEX Unified Reasoning Engine).

Closes the remaining frozen-API reasoning gaps across all domains:
1. tex_cross_eval: N x M Execution Cross-Validation (TEX) for compilers, engines & stateful systems.
2. formal_cegis_prove: Z3 SMT + SymPy Counterexample-Guided Inductive Synthesis (CEGIS) for math & invariants.
3. rubric_forge_solve: Adaptive Fast-Path + Context-Conditioned Weighted Rubrics + Multi-Agent List-Wise Verification
   for open-ended / unverifiable tasks (vague specs, UX, architecture) with zero overhead on quick Q&A.
4. listwise_mav_rank: Side-by-side Multi-Agent List-Wise Verification (wired into MCTS & TEX).
5. bandit_sync_routing: Applies domain performance at request time without rewriting saved modes.
"""
import concurrent.futures
import json
import os
import re
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import orion_runtime as runtime
from orion_commands import run as run_local_tool
from orion_evidence import CPP, Execution

HOME = Path.home()
REDTEAM_MCP = Path(__file__).resolve().parent / "orion_redteam_mcp.py"
VENV_PY = HOME / "titan-verify/.venv/bin/python"
TITAN_DIR = HOME / ".titan-verify"
BANDIT_PATH = TITAN_DIR / "model_bandit.json"
MODE_MODELS_PATH = TITAN_DIR / "mode_models.json"
BACKUPS_DIR = TITAN_DIR / "backups"

SYS_CODEGEN = (
    "You are a Staff Systems & Compiler Engineer. Write complete, self-contained, zero-placeholder code "
    "optimized for strict correctness, edge-case safety, and clean invariants. Output ONE runnable code block."
)
SYS_TESTGEN = (
    "You are an Adversarial Verification Engineer. Write a hostile, self-contained Python 3 test suite designed "
    "to expose subtle state corruption, rollback leaks, boundary off-by-one bugs, ABI/alignment errors, and crashes. "
    "Do NOT write trivial happy-path-only tests. Output ONE complete runnable ```python code block."
)
SYS_FORMAL = (
    "You are a Formal Methods & Automated Theorem Proving Scientist specializing in Z3 SMT and SymPy. "
    "Translate claims and invariants into exact, rigorous Python scripts using `z3` and/or `sympy` to mathematically "
    "prove (unsat on negated claim) or refute with a concrete model (sat). Output ONLY ONE ```python code block."
)
SYS_LISTWISE = (
    "You are an independent List-Wise Verifier inside Orion OMNI-APEX V6.0. Compare all candidate outputs side-by-side "
    "rigorously, reward verifiable rigor and concrete edge-case coverage, and penalize subtle flaws or filler. "
    "Return STRICT JSON inside a ```json block."
)
SYS_RUBRIC = (
    "You are a Principal Product, UX, and Systems Evaluator (Rubrics-as-Rewards / E-GenRM). "
    "Generate crisp, concrete, context-conditioned evaluation rubrics or synthesize flagship, deeply structured answers "
    "that satisfy every rubric criterion directly. Never output generic filler or NO_CRITICAL_BUGS."
)


def formal_python() -> str:
    if VENV_PY.is_file() and os.access(VENV_PY, os.X_OK):
        return str(VENV_PY)
    return sys.executable


def check_formal_libs() -> dict[str, Any]:
    py = formal_python()
    r = run_local_tool(
        [py, "-c", "import importlib.util as u; print(bool(u.find_spec('z3')), bool(u.find_spec('sympy')))"],
        capture_output=True, text=True, timeout=15,
    )
    parts = r.stdout.strip().split()
    return {
        "python": py,
        "z3": len(parts) >= 1 and parts[0] == "True",
        "sympy": len(parts) >= 2 and parts[1] == "True",
    }


def _detect_tiers() -> dict[str, Any]:
    return runtime.routing.detect_tiers(MODE_MODELS_PATH)


def _resolve_mode(req: str, tier: str, width: int = 1) -> str:
    return runtime.resolve_mode(MODE_MODELS_PATH, req, tier, width)


def _trim(s: str, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[:n] + "\n... [trimmed]"


def _extract_code(text: str, lang: str = "python") -> str:
    language_name = str(lang or "python").strip().lower()
    tags = (
        ["cpp", "c\\+\\+", "cxx", "cc"] if language_name in ("cpp", "c++", "cxx", "cc", "cpp23") else ["python", "py"]
    )
    pat = r"```(?:" + "|".join(tags) + r")\s*\n([\s\S]*?)```"
    blocks = re.findall(pat, str(text or ""), re.IGNORECASE)
    if not blocks:
        blocks = re.findall(r"```[a-zA-Z0-9_+#-]*\s*\n([\s\S]*?)```", str(text or ""))
    if not blocks:
        return ""
    blocks.sort(key=len, reverse=True)
    return str(blocks[0]).strip()


def _extract_json(text: str) -> Any:
    blocks = re.findall(r"```json\s*\n([\s\S]*?)```", str(text or ""), re.IGNORECASE)
    for b in reversed(blocks):
        try:
            return json.loads(b.strip())
        except ValueError:
            pass
    m = re.search(r"\{[\s\S]*\}", str(text or ""))
    if m:
        try:
            return json.loads(m.group(0))
        except ValueError:
            pass
    return None


def _strip_redteam_header(raw_out: str) -> str:
    lines = str(raw_out or "").splitlines()
    out, skip = [], False
    for ln in lines:
        if ln.startswith("Red-Team completed ("):
            continue
        if ln.startswith("### Auto-Failover Cascade"):
            skip = True
            continue
        if skip:
            if ln.startswith("### ["):
                skip = False
            else:
                continue
        out.append(ln)
    return "\n".join(out).strip()


def _extract_models(raw_out: str) -> list[str]:
    models = []
    for m in re.finditer(r"^### \[\d+\]\s+([^\n(]+)", str(raw_out or ""), re.M):
        name = m.group(1).strip()
        if name and name not in models:
            models.append(name)
    return models


def _split_model_sections(raw_out: str) -> list[str]:
    cleaned = _strip_redteam_header(raw_out)
    parts = re.split(r"(?m)^### \[\d+\]\s+[^\n]+\n?", cleaned)
    sections = [p.strip() for p in parts if p.strip()]
    return sections if sections else ([cleaned] if cleaned else [])


def _record_bandit(models: list[str], reward: float, domain: str) -> None:
    if not models:
        return
    try:
        import orion_hyperion_engine as hyp
        hyp.record_bandit_reward(models, reward, domain=domain)
    except (ImportError, OSError, ValueError, TypeError, AttributeError, KeyError):
        pass


def _call_llm(
    prompt: str,
    mode: str,
    max_models: int = 1,
    system_prompt: str = SYS_RUBRIC,
    file_paths: list[str] | None = None,
    timeout: int = 210,
    slot_offset: int = 0,
) -> tuple[str, list[str], list[str]]:
    raw = runtime.panel(prompt, mode, max_models, system_prompt, file_paths, timeout, slot_offset)
    return (_strip_redteam_header(raw), runtime.models(raw), _split_model_sections(raw))


def listwise_mav_rank(
    task: str,
    candidates: list[dict[str, Any]],
    criteria: str = "",
    num_verifiers: int = 2,
    mode: str = "auto",
    file_paths: list[str] | None = None,
) -> dict[str, Any]:
    '''Compare candidates side-by-side across multiple independent verifier models (List-Wise MAV).'''
    if not candidates:
        return {"ranked": [], "verifiers": []}
    cmd_mode = _resolve_mode(mode, "commander")
    blocks = []
    for c in candidates:
        cid = str(c["id"])
        blocks.append(f"=== CANDIDATE {cid} ===\n{_trim(c.get('content', ''), 3400)}")

    prompt = (
        f"TASK / GOAL:\n{_trim(task, 2000)}\n\n"
        + (f"EVALUATION RUBRIC / CRITERIA:\n{criteria}\n\n" if criteria else "")
        + "Compare ALL candidates below SIDE-BY-SIDE (list-wise verification). Do NOT grade them identically—differentiate "
        "strictly on logical rigor, concrete edge-case coverage, absence of subtle bugs, and direct alignment with the criteria.\n\n"
        + "\n\n".join(blocks)
        + "\n\nReturn ONLY a ```json block with this exact schema:\n"
        '{"winner_id": "<id>", "evaluations": [{"id": "<id>", "score": 0-100, "fatal_flaw": false, '
        '"critique": "<2 crisp sentences: top strength + top weakness>", "testable_invariant": "<1 concrete check or missed rubric item>"}]}'
    )
    _, models, sections = _call_llm(prompt, mode=cmd_mode, max_models=max(1, min(num_verifiers, 3)), system_prompt=SYS_LISTWISE, file_paths=file_paths, timeout=165)

    agg: dict[str, dict[str, Any]] = {
        str(c["id"]): {"scores": [], "fatal_votes": 0, "critiques": [], "invariants": []} for c in candidates
    }
    parsed_verifiers = 0
    for sec in sections:
        data = _extract_json(sec)
        if not isinstance(data, dict) or not isinstance(data.get("evaluations"), list):
            continue
        parsed_verifiers += 1
        for ev in data["evaluations"]:
            cid = str(ev.get("id", ""))
            if cid not in agg:
                continue
            sc = max(0.0, min(100.0, float(ev.get("score", 50.0))))
            flaw = bool(ev.get("fatal_flaw", False))
            if flaw:
                sc = min(sc, 25.0)
                agg[cid]["fatal_votes"] += 1
            agg[cid]["scores"].append(sc)
            if ev.get("critique"):
                agg[cid]["critiques"].append(str(ev["critique"])[:260])
            if ev.get("testable_invariant"):
                agg[cid]["invariants"].append(str(ev["testable_invariant"])[:220])

    ranked = []
    for c in candidates:
        cid = str(c["id"])
        st = agg[cid]
        avg_sc = round(sum(st["scores"]) / len(st["scores"]), 1) if st["scores"] else 50.0
        fatal = st["fatal_votes"] >= max(1, (parsed_verifiers + 1) // 2) if parsed_verifiers else False
        ranked.append({
            "id": cid,
            "score": avg_sc,
            "fatal_flaw": fatal,
            "verifier_scores": st["scores"],
            "critique": " | ".join(st["critiques"][:2]) or "No structured critique parsed.",
            "testable_invariant": st["invariants"][0] if st["invariants"] else "",
        })
    ranked.sort(key=lambda x: (not x["fatal_flaw"], x["score"]), reverse=True)
    return {"parsed_verifiers": parsed_verifiers, "verifiers": models, "ranked": ranked}


# =========================================================================
# ENGINE 2: TEX N x M EXECUTION CROSS-VALIDATION (COMPILERS / SYSTEMS)
# =========================================================================

def run_tex_matrix(
    candidates: list[dict[str, Any]], test_suites: list[dict[str, Any]], language: str = "python", timeout: int = 12
) -> dict[str, Any]:
    '''Execute every test suite T_i against every candidate C_j to form F in {0,1}^{M x N}.
    Uses discriminative test weighting + failure-signature deduplication (TEX + ICLR 2026 matrix-rank basis).
    '''
    lang = str(language or "python").strip().lower()
    py = formal_python()
    n_c, m_t = len(candidates), len(test_suites)
    matrix = [[0] * n_c for _ in range(m_t)]
    traces = [[""] * n_c for _ in range(m_t)]
    comp_errors: list[str | None] = [None] * n_c

    with tempfile.TemporaryDirectory(prefix="orion_tex_") as td:
        tdp = Path(td)
        cand_artifacts: list[Path | None] = [None] * n_c
        gpp = shutil.which("g++") or shutil.which("clang++")

        for j, c in enumerate(candidates):
            code = str(c.get("code", "")).strip()
            if not code:
                comp_errors[j] = "EMPTY_CODE"
                continue
            if lang in ("cpp", "c++", "cxx", "cc", "cpp23"):
                src = tdp / f"cand_{j}.cpp"
                out_bin = tdp / (f"cand_{j}" + (".exe" if os.name == "nt" else ".bin"))
                src.write_text(code + "\n", encoding="utf-8")
                if not gpp:
                    comp_errors[j] = "NO_CPP_COMPILER"
                    continue
                cp = run_local_tool([gpp, "-O2", "-std=gnu++20", str(src), "-o", str(out_bin)], capture_output=True, text=True, timeout=35)
                if cp.returncode != 0:
                    comp_errors[j] = f"COMPILE_ERROR: {cp.stderr.strip()[-400:]}"
                else:
                    cand_artifacts[j] = out_bin
            else:
                cdir = tdp / f"c_{j}"
                cdir.mkdir(exist_ok=True)
                cfile = cdir / "candidate.py"
                cfile.write_text(code + "\n", encoding="utf-8")
                try:
                    compile(code, str(cfile), "exec")
                    cand_artifacts[j] = cdir
                except SyntaxError as exc:
                    comp_errors[j] = f"SYNTAX_ERROR: {exc}"

        test_paths = []
        test_syntax_err: list[str | None] = []
        for i, t in enumerate(test_suites):
            tcode = str(t.get("code", "")).strip()
            tf = tdp / f"test_{i}.py"
            tf.write_text(tcode + "\n", encoding="utf-8")
            try:
                if not tcode:
                    raise SyntaxError("Empty test")
                compile(tcode, str(tf), "exec")
                test_paths.append(tf)
                test_syntax_err.append(None)
            except SyntaxError as exc:
                test_paths.append(tf)
                test_syntax_err.append(f"TEST_SYNTAX_ERROR: {exc}")

        def run_suite(i: int, artifact: Path | None, control: bool = False) -> subprocess.CompletedProcess[str]:
            # Keep each suite's files, imports and output independent of other cells.
            with tempfile.TemporaryDirectory(prefix="cell_", dir=td) as cell:
                root = Path(cell)
                tf = root / "suite.py"
                shutil.copyfile(test_paths[i], tf)
                command = [py, "-B", str(tf)]
                if lang in CPP:
                    target = root / ("candidate.exe" if os.name == "nt" else "candidate.bin")
                    if control and os.name == "nt":
                        # Use a real executable as the negative control on Windows.
                        src = root / "negative.cpp"
                        src.write_text("int main(){return 73;}", encoding="utf-8")
                        if not gpp:
                            raise ValueError("Missing compiler for negative control")
                        run_local_tool([gpp, str(src), "-o", str(target)], check=True, timeout=35, capture_output=True)
                    elif control:
                        target.write_text("#!/bin/sh\nexit 73\n", encoding="utf-8")
                        target.chmod(0o700)
                    else:
                        if artifact is None:
                            raise ValueError("Missing candidate binary")
                        shutil.copy2(artifact, target)
                    command.append(str(target))
                else:
                    module = root / "candidate.py"
                    if control:
                        module.write_text("# Negative control has no implementation.\n", encoding="utf-8")
                    else:
                        if artifact is None:
                            raise ValueError("Missing candidate module")
                        shutil.copyfile(artifact / "candidate.py", module)
                return Execution(root, timeout).run(command, limit=timeout)

        def control_status(i: int) -> str | None:
            if test_syntax_err[i]:
                return test_syntax_err[i]
            try:
                p = run_suite(i, None, control=True)
                if p.returncode == 0 and "TEX_PASS" in p.stdout.splitlines():
                    return "CONTROL_PASSED: suite accepted an empty or broken implementation"
                if p.returncode == 0:
                    return "CONTROL_INVALID: no failure exit on the broken implementation"
            except (OSError, ValueError, TimeoutError, subprocess.TimeoutExpired) as exc:
                return f"CONTROL_INVALID: {exc}"
            return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, max(m_t, 1))) as checks:
            test_syntax_err = list(checks.map(control_status, range(m_t)))

        def _exec_cell(pair: tuple[int, int]) -> tuple[int, int, int, str]:
            i, j = pair
            failure = comp_errors[j] or test_syntax_err[i]
            if failure:
                return i, j, 0, failure
            try:
                p = run_suite(i, cand_artifacts[j])
                ok = 1 if p.returncode == 0 and "TEX_PASS" in p.stdout.splitlines() else 0
                diag = (p.stdout + "\n" + p.stderr).strip()[-350:]
                return i, j, ok, ("PASS" if ok else f"FAIL(exit={p.returncode}): {diag}")
            except subprocess.TimeoutExpired:
                return i, j, 0, f"TIMEOUT(>{timeout}s)"
            except Exception as exc:
                return i, j, 0, f"ERROR: {exc}"

        cells = [(i, j) for i in range(m_t) for j in range(n_c)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, max(1, len(cells)))) as ex:
            for i, j, ok, diag in ex.map(_exec_cell, cells):
                matrix[i][j] = ok
                traces[i][j] = diag

    # Discriminative test weighting + failure-signature deduplication
    test_weights = []
    test_meta = []
    seen_sigs: dict[tuple[int, ...], int] = {}
    valid_cands = sum(1 for e in comp_errors if e is None)
    for i in range(m_t):
        row = matrix[i]
        passes = sum(row)
        sig = tuple(row)
        seen_sigs[sig] = seen_sigs.get(sig, 0) + 1
        dup_factor = 1.0 / seen_sigs[sig]
        error = test_syntax_err[i]
        if error:
            w, kind = 0.0, "failed_control" if error.startswith("CONTROL_") else "broken_syntax"
        elif passes == 0:
            w, kind = 0.15, "all_fail_suspect"
        elif valid_cands > 1 and passes == valid_cands:
            w, kind = 0.55 * dup_factor, "non_discriminating"
        else:
            w, kind = 2.0 * dup_factor, "discriminating"
        test_weights.append(w)
        test_meta.append({"id": test_suites[i]["id"], "passes": passes, "weight": round(w, 3), "kind": kind})

    total_w = sum(test_weights) or 1.0
    cand_scores = []
    for j in range(n_c):
        raw_pass = sum(matrix[i][j] for i in range(m_t))
        w_score = sum(test_weights[i] * matrix[i][j] for i in range(m_t)) / total_w
        disc_pass = sum(matrix[i][j] for i in range(m_t) if test_meta[i]["kind"] == "discriminating")
        disc_total = sum(1 for i in range(m_t) if test_meta[i]["kind"] == "discriminating")
        failing = [
            {"test_id": test_suites[i]["id"], "kind": test_meta[i]["kind"], "trace": traces[i][j]}
            for i in range(m_t) if matrix[i][j] == 0 and not test_syntax_err[i]
        ]
        cand_scores.append({
            "id": candidates[j]["id"],
            "compile_error": comp_errors[j],
            "raw_pass": f"{raw_pass}/{m_t}",
            "discriminating_pass": f"{disc_pass}/{disc_total}",
            "weighted_score": round(w_score * 100.0, 1),
            "failing_traces": failing,
        })
    cand_scores.sort(key=lambda x: (x["compile_error"] is None, x["weighted_score"]), reverse=True)
    return {"matrix": matrix, "tests": test_meta, "candidates": cand_scores}


def tex_cross_eval(
    task: str,
    language: str = "python",
    num_candidates: int = 3,
    num_test_suites: int = 3,
    rounds: int = 2,
    file_paths: list[str] | None = None,
    scout_mode: str = "auto",
    commander_mode: str = "auto",
) -> str:
    '''Full multi-round TEX (N x M Execution Cross-Validation) for compilers, engines & stateful systems.'''
    t0 = time.time()
    n_c = max(2, min(int(num_candidates), 4))
    m_t = max(2, min(int(num_test_suites), 4))
    n_rounds = max(1, min(int(rounds), 2))
    lang = str(language or "python").strip().lower()
    s_mode = _resolve_mode(scout_mode, "scout", n_c + m_t)
    c_mode = _resolve_mode(commander_mode, "commander")

    cand_lenses = [
        ("C1_Clean", "Clean, canonical reference implementation with explicit state invariants and zero shortcuts."),
        ("C2_Optimal", "High-performance algorithmic implementation optimizing data structures and asymptotic complexity."),
        ("C3_Hardened", "Defensively hardened implementation explicitly guarding rollback, overflow, boundary, and error paths."),
        ("C4_Alternative", "Alternative structural architecture avoiding the pitfalls of the standard textbook design."),
    ][:n_c]

    test_lenses = [
        ("T1_Core_Boundary", "Test core specification plus exact boundary/empty/singleton/max/negative edge cases."),
        ("T2_State_Rollback_Fuzz", "Write a seeded randomized stateful fuzzer & metamorphic/oracle differential test (200+ ops) checking invariants after every transition."),
        ("T3_Adversarial_Stress", "Attack concurrency/nesting/corruption/error-recovery/deep-recursion and pathological complexity inputs."),
        ("T4_Protocol_ABI", "Verify strict API/CLI/ABI contracts, error handling on malformed inputs, and idempotency."),
    ][:m_t]

    iface_note = (
        "C++ solution reads stdin and writes stdout cleanly. Each Python test suite takes `sys.argv[1]` = compiled binary path, runs it via `subprocess.run`, asserts exact behavior, and exits 0 on pass or non-zero on failure."
        if lang in ("cpp", "c++", "cxx", "cc", "cpp23")
        else "Python solution lives in `candidate.py`. Each test suite executes `import candidate`, runs strict assertions (NO pytest dependency — plain `assert` + `if __name__ == '__main__':`), and exits 0 ONLY if all checks pass."
    )

    # Round 1: Generate N implementations and M hostile test suites in parallel
    def _gen_cand(item: tuple[int, tuple[str, str]]) -> dict[str, Any]:
        c_idx, (cid, lens) = item
        p = (
            f"TASK SPECIFICATION:\n{task}\n\n"
            f"IMPLEMENTATION MANDATE ({cid}): {lens}\n"
            f"INTERFACE CONTRACT: {iface_note}\n"
            f"Output ONE complete, self-contained ```{lang} ... ``` block."
        )
        txt, models, _ = _call_llm(p, mode=s_mode, max_models=1, system_prompt=SYS_CODEGEN, file_paths=file_paths, timeout=180, slot_offset=c_idx)
        return {"id": cid, "code": _extract_code(txt, lang), "models": models}

    def _gen_test(item: tuple[int, tuple[str, str]]) -> dict[str, Any]:
        t_idx, (tid, lens) = item
        p = (
            f"TASK SPECIFICATION:\n{task}\n\n"
            f"HOSTILE TEST SUITE MANDATE ({tid}): {lens}\n"
            f"INTERFACE CONTRACT: {iface_note}\n"
            "STRICT RULES: Use Python stdlib only, deterministic random seed, finish in < 5 seconds, raise AssertionError with clear message on any failure, print `TEX_PASS` at end.\n"
            "Output ONE complete runnable ```python ... ``` block."
        )
        txt, models, _ = _call_llm(p, mode=s_mode, max_models=1, system_prompt=SYS_TESTGEN, file_paths=file_paths, timeout=180, slot_offset=n_c + t_idx)
        return {"id": tid, "code": _extract_code(txt, "python"), "models": models}

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, n_c + m_t)) as ex:
        fc = [ex.submit(_gen_cand, it) for it in enumerate(cand_lenses)]
        ft = [ex.submit(_gen_test, it) for it in enumerate(test_lenses)]
        cands = [f.result() for f in fc]
        tests = [f.result() for f in ft]

    r1 = run_tex_matrix(cands, tests, language=lang)

    # Round 2: Collaborative execution-feedback repair on top 2 candidates if any discriminating test failed
    r2 = r1
    if n_rounds >= 2:
        by_cid = {c["id"]: c for c in cands}
        repair_targets = [
            cs for cs in r1["candidates"][:2]
            if cs["weighted_score"] < 100.0 and cs["failing_traces"]
        ]
        if repair_targets:

            def _repair(cs: dict[str, Any]) -> dict[str, Any]:
                orig = by_cid[cs["id"]]
                fail_blob = "\n".join(f"- {f['test_id']} ({f['kind']}): {f['trace']}" for f in cs["failing_traces"][:3])
                p = (
                    f"=== TEX ROUND-2 COLLABORATIVE REPAIR ({cs['id']}_R2) ===\n"
                    f"TASK:\n{task}\n\n"
                    f"YOUR ROUND-1 CODE (passed {cs['raw_pass']} suites, weighted={cs['weighted_score']}):\n"
                    f"```{lang}\n{_trim(orig['code'], 9000)}\n```\n\n"
                    f"REAL FAILING HOSTILE TEST TRACES:\n{fail_blob}\n\n"
                    "Diagnose whether each failure is a genuine bug in your code (fix it structurally without breaking passing behavior) "
                    "or a spec edge case. Output ONE complete repaired ```" + lang + " ... ``` code block."
                )
                txt, models, _ = _call_llm(p, mode=c_mode, max_models=1, system_prompt=SYS_CODEGEN, file_paths=file_paths, timeout=180)
                return {"id": f"{cs['id']}_R2", "code": _extract_code(txt, lang), "models": models}

            with concurrent.futures.ThreadPoolExecutor(max_workers=len(repair_targets)) as ex:
                repaired = list(ex.map(_repair, repair_targets))
            cands.extend([r for r in repaired if r["code"]])
            r2 = run_tex_matrix(cands, tests, language=lang)

    # Record empirical rewards into bandit
    by_cid = {c["id"]: c for c in cands}
    for cs in r2["candidates"]:
        orig = by_cid.get(cs["id"])
        if orig and orig.get("models") and any(t["passes"] for t in r2["tests"]):
            _record_bandit(
                orig["models"], cs["weighted_score"] / 100.0, domain=runtime.routing.usage_domain(lang + " " + task)
            )

    # List-Wise MAV tie-break / final verification on top 2 surviving implementations
    top_cands = [
        {
            "id": cs["id"],
            "content": f"TEX Score: {cs['weighted_score']}/100 (raw {cs['raw_pass']}, disc {cs['discriminating_pass']})\n```{lang}\n{by_cid[cs['id']]['code']}\n```",
        }
        for cs in r2["candidates"][:2]
        if cs["compile_error"] is None
        and cs["weighted_score"] == 100
        and not cs["failing_traces"]
        and by_cid.get(cs["id"], {}).get("code")
    ]
    mav = (
        listwise_mav_rank(
            task,
            top_cands,
            criteria="Prefer higher TEX cross-validation survival, strict invariant safety, clean O(1)/optimal complexity, and zero subtle edge-case bugs.",
            num_verifiers=2,
            mode=c_mode,
        )
        if len(top_cands) >= 2
        else None
    )

    finalists = [c["id"] for c in top_cands]
    winner_id = next(
        (r["id"] for r in (mav or {}).get("ranked", []) if r["id"] in finalists), finalists[0] if finalists else ""
    )
    winner_code = by_cid.get(winner_id, {}).get("code", "")
    disc_tests = [t for t in tests if any(tm["id"] == t["id"] and tm["kind"] == "discriminating" for tm in r2["tests"])]
    dt = time.time() - t0

    lines = [
        f"=== ORION V6.0 TEX N x M EXECUTION CROSS-VALIDATION ({dt:.1f}s) ===",
        f"Language: {lang} | Candidates evaluated: {len(cands)} | Hostile Test Suites: {len(tests)} | Rounds: {n_rounds}",
        "\n## EXECUTION SCOREBOARD (Discriminative Weighted Ranking)",
    ]
    for cs in r2["candidates"]:
        lines.append(f"- **{cs['id']}**: weighted={cs['weighted_score']}/100 | raw={cs['raw_pass']} | discriminating={cs['discriminating_pass']}" + (f" | {cs['compile_error']}" if cs["compile_error"] else ""))
    lines.append("\n## HOSTILE TEST SUITE DIAGNOSTICS")
    for tm in r2["tests"]:
        lines.append(f"- {tm['id']}: passed by {tm['passes']}/{len(cands)} candidates | class={tm['kind']} | weight={tm['weight']}")
    if mav and mav["ranked"]:
        lines.append("\n## LIST-WISE MAV TIE-BREAK VERDICT")
        for r in mav["ranked"]:
            lines.append(f"- {r['id']}: MAV={r['score']}/100 | {r['critique']}")
    if winner_code:
        lines.append(f"\n## PASSED GENERATED TESTS ({winner_id})\n```{lang}\n{winner_code}\n```")
    else:
        lines.append("No candidate passed the executable gate.")
    if disc_tests:
        lines.append(f"\n## STRONGEST DISCRIMINATING TEST SUITE ({disc_tests[0]['id']})\n```python\n{_trim(disc_tests[0]['code'], 3000)}\n```")
    return "\n".join(lines)


# =========================================================================
# ENGINE 3: Z3 SMT + SYMPY FORMAL CEGIS PROVER (MATH / INVARIANTS)
# =========================================================================

_SOLVER_OBSERVER = """
import sys,runpy,json
events=[]
def observe(frame,event,result):
    if event!='return':
        return
    module=frame.f_globals.get('__name__','')
    if module=='z3.z3' and frame.f_code.co_name=='check':
        events.append(str(result))
    if module.startswith('sympy.') and frame.f_code.co_name in ('simplify','expand','equals'):
        if result is True or getattr(result,'is_zero',None) is True:
            events.append('exact_identity')
sys.setprofile(observe)
runpy.run_path('formal_check.py',run_name='__main__')
sys.setprofile(None)
print(json.dumps(events[-50:]),file=sys.stderr)
"""


def run_formal_script(code: str, timeout: int = 25) -> dict[str, Any]:
    py = formal_python()
    try:
        compile(code, "<formal_cegis>", "exec")
    except SyntaxError as exc:
        return {"status": "SYNTAX_ERROR", "verdict_line": f"SYNTAX_ERROR: {exc}", "stdout": "", "stderr": str(exc), "duration_sec": 0.0}
    with tempfile.TemporaryDirectory(prefix="orion_z3_") as td:
        sf = Path(td) / "formal_check.py"
        sf.write_text(code + "\n", encoding="utf-8")
        t0 = time.perf_counter()
        try:
            p = Execution(Path(td), timeout).run([py, "-c", _SOLVER_OBSERVER], limit=timeout)
            dur = round(time.perf_counter() - t0, 3)
            out, err = p.stdout.strip(), p.stderr.strip()
            events = []
            if p.returncode == 0:
                try:
                    err, _, last = err.rpartition("\n")
                    events = json.loads(last)
                except ValueError:
                    events = []
            markers = [
                ln.removeprefix("FORMAL_VERDICT:").strip()
                for ln in out.splitlines()
                if ln.startswith("FORMAL_VERDICT:")
            ]
            vline = markers[0] if len(markers) == 1 else ""
            verdict = vline.partition("|")[0].strip()
            status = "UNKNOWN"
            if p.returncode != 0 or not vline:
                status = "ERROR"
                vline = f"exit={p.returncode}: {err[-300:] or out[-300:]}"
            elif (
                verdict == "PROVED_UNSAT"
                and events
                and all(x == "unsat" for x in events)
                or verdict == "PROVED_EXACT"
                and "exact_identity" in events
                and not set(events) & {"sat", "unknown"}
            ):
                status = "PROVED"
            elif verdict == "COUNTEREXAMPLE_SAT" and events and events[-1] == "sat":
                status = "COUNTEREXAMPLE"
            return {
                "status": status,
                "observations": events,
                "verdict_line": vline,
                "exit_code": p.returncode,
                "stdout": out[-2500:],
                "stderr": err[-1500:],
                "duration_sec": dur,
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "TIMEOUT",
                "verdict_line": f"TIMEOUT(>{timeout}s)",
                "exit_code": 124,
                "stdout": "",
                "stderr": "Solver timed out",
                "duration_sec": float(timeout),
            }


def formal_cegis_prove(
    claim: str = "",
    goal_type: str = "verify_claim",
    context: str = "",
    probe_code: str = "",
    max_iters: int = 4,
    mode: str = "auto",
    timeout: int = 25,
) -> dict[str, Any]:
    '''Z3 SMT + SymPy Counterexample-Guided Inductive Synthesis (CEGIS) loop.'''
    libs = check_formal_libs()
    if probe_code and probe_code.strip():
        res = run_formal_script(probe_code.strip(), timeout=timeout)
        res["libs"] = libs
        res["iterations"] = 1
        return res

    cmd_mode = _resolve_mode(mode, "commander")
    history = []
    max_it = max(1, min(int(max_iters), 5))
    t0 = time.time()

    lib_note = f"Available formal libraries in this runtime: z3={libs['z3']}, sympy={libs['sympy']}."
    base_inst = (
        "Use `z3` (checking `s.add(Not(property))` -> `unsat` means formally proved over the entire domain, `sat` gives exact counterexample `s.model()`) "
        "and/or `sympy` (exact symbolic simplification/proof) as appropriate.\n"
        "Print ONE clear final line matching one of:\n"
        "- `FORMAL_VERDICT: PROVED_UNSAT | details=<summary>` (or `PROVED_EXACT` for SymPy algebraic proof)\n"
        "- `FORMAL_VERDICT: COUNTEREXAMPLE_SAT | model=<exact counterexample values>`\n"
        "- `FORMAL_VERDICT: UNKNOWN | reason=<why>`\n"
        "Set `s.set('timeout', 15000)` on Z3 solvers. Output ONLY ONE ```python ... ``` code block."
    )

    last_code = ""
    last_res: dict[str, Any] = {}
    last_models: list[str] = []
    for it in range(1, max_it + 1):
        if it == 1:
            prompt = (
                f"GOAL TYPE: {goal_type}\n"
                f"CLAIM / THEOREM / INVARIANT SPEC:\n{claim}\n\n"
                + (f"CONTEXT:\n{context}\n\n" if context else "")
                + f"{lib_note}\n{base_inst}"
            )
        else:
            prompt = (
                f"=== CEGIS ITERATION {it}/{max_it} (REPAIR FROM SOLVER FEEDBACK) ===\n"
                f"GOAL TYPE: {goal_type}\nCLAIM / SPEC:\n{claim}\n\n"
                f"PREVIOUS SCRIPT:\n```python\n{_trim(last_code, 5500)}\n```\n\n"
                f"SOLVER OUTCOME: status={last_res.get('status')} | {last_res.get('verdict_line')}\n"
                f"STDOUT:\n{last_res.get('stdout', '')[-1000:]}\nSTDERR:\n{last_res.get('stderr', '')[-1000:]}\n\n"
                + (
                    "For `synthesize_invariant`: strengthen/fix the candidate invariant to rule out the Z3 counterexample model and satisfy initialization, inductiveness, and postcondition (`unsat` on all 3 negated VCs)."
                    if goal_type == "synthesize_invariant"
                    else "Fix any encoding/syntax error or verify whether the counterexample reflects a genuine falsification of the claim (if genuinely false, confirm it cleanly with `FORMAL_VERDICT: COUNTEREXAMPLE_SAT`)."
                )
                + f"\n{base_inst}"
            )
        raw, models, _ = _call_llm(prompt, mode=cmd_mode, max_models=1, system_prompt=SYS_FORMAL, timeout=160)
        code = _extract_code(raw, "python")
        last_models = models or last_models
        if not code:
            last_res = {"status": "ERROR", "verdict_line": "No python block extracted", "stdout": raw[:300], "stderr": ""}
            history.append({"iter": it, "status": "ERROR", "verdict": last_res["verdict_line"]})
            continue
        last_code = code
        last_res = run_formal_script(code, timeout=timeout)
        history.append({"iter": it, "status": last_res["status"], "verdict": last_res["verdict_line"], "sec": last_res.get("duration_sec", 0)})

        if last_res["status"] == "PROVED":
            break
        if last_res["status"] == "COUNTEREXAMPLE" and goal_type != "synthesize_invariant":
            break

    reward = 1.0 if last_res.get("status") in ("PROVED", "COUNTEREXAMPLE") else 0.0
    _record_bandit(last_models, reward, domain="math")
    return {
        "status": last_res.get("status", "ERROR"),
        "verdict_line": last_res.get("verdict_line", ""),
        "iterations": len(history),
        "elapsed_sec": round(time.time() - t0, 1),
        "libs": libs,
        "models": last_models,
        "history": history,
        "stdout": last_res.get("stdout", ""),
        "final_code": last_code,
    }


# =========================================================================
# ENGINE 4: OPEN-ENDED RUBRIC FORGE + ADAPTIVE FAST-PATH
# =========================================================================

def is_quick_qa(prompt: str) -> bool:
    from orion_metacog_engine import assess_and_plan_thinking

    return bool(str(prompt).strip()) and assess_and_plan_thinking(prompt)["tier"] == 0


def rubric_forge_solve(
    prompt: str,
    context: str = "",
    force_deep: bool = False,
    scout_mode: str = "auto",
    commander_mode: str = "auto",
) -> str:
    '''Adaptive open-ended solver:
    - Quick Q&A -> instant single-call fast path (zero wasted latency)
    - Complex open-ended specs / UX / strategy -> Context-Conditioned Weighted Rubric (E-GenRM / Rubrics-as-Rewards)
      + 3 diverse parallel drafts + 2-verifier List-Wise MAV + Fusion Polish.
    '''
    t0 = time.time()
    s_mode = _resolve_mode(scout_mode, "scout")
    c_mode = _resolve_mode(commander_mode, "commander")

    if not force_deep and not context.strip() and is_quick_qa(prompt):
        ans, models, _ = _call_llm(
            f"Answer concisely, accurately, and directly:\n{prompt}",
            mode=s_mode, max_models=1, system_prompt=SYS_RUBRIC, timeout=90,
        )
        dt = time.time() - t0
        return f"=== ORION V6.0 OPEN-ENDED FAST-PATH ({dt:.1f}s, bypassed heavy compute) ===\n{ans}"

    s_mode = _resolve_mode(scout_mode, "scout", 3)
    # Step 1: Context-Conditioned Weighted Binary Rubric Synthesis
    rubric_prompt = (
        f"OPEN-ENDED REQUEST:\n{prompt}\n"
        + (f"\nCONTEXT:\n{context}\n" if context else "")
        + "\nGenerate a crisp, context-conditioned evaluation rubric (6 to 8 concrete, verifiable criteria summing to 100 points) "
        "tailored specifically to what separates a world-class response from a generic AI response on THIS request "
        "(e.g., resolving key ambiguities cleanly, concrete edge cases, UX/interaction specificity, structural trade-offs, zero filler).\n"
        "Output ONLY a ```json block: "
        '{"resolved_assumptions": ["..."], "rubric": [{"id": "R1", "weight": 20, "criterion": "..."}]}'
    )
    r_raw, _, _ = _call_llm(rubric_prompt, mode=c_mode, max_models=1, system_prompt=SYS_RUBRIC, timeout=140)
    r_obj = _extract_json(r_raw)
    if isinstance(r_obj, dict) and isinstance(r_obj.get("rubric"), list):
        rubric_lines = [f"- [{x.get('id','R')}] ({x.get('weight',15)} pts) {x.get('criterion','')}" for x in r_obj["rubric"]]
        assumptions = r_obj.get("resolved_assumptions") or []
        rubric_txt = "\n".join(rubric_lines)
    else:
        assumptions = []
        rubric_txt = (
            "- [R1] (20 pts) Directly addresses core intent and resolves ambiguity explicitly\n"
            "- [R2] (20 pts) Concrete, actionable specifics rather than vague buzzwords\n"
            "- [R3] (20 pts) Covers non-obvious edge cases, failure modes, and trade-offs\n"
            "- [R4] (20 pts) Cohesive structure, UX/ergonomic clarity, and practical feasibility\n"
            "- [R5] (20 pts) High signal-to-noise ratio with zero padding"
        )

    # Step 2: 3 Diverse Parallel Drafts
    draft_lenses = [
        ("Draft_A_Pragmatic", "High-craft, crisp, immediately executable solution minimizing unnecessary complexity."),
        ("Draft_B_Ambitious", "Differentiated, flagship-grade design pushing UX, architecture, and depth beyond obvious defaults."),
        ("Draft_C_EdgeHardened", "Skeptical, user-tested design anchored on real failure modes, trade-offs, and constraints."),
    ]

    def _make_draft(item: tuple[int, tuple[str, str]]) -> dict[str, Any]:
        d_idx, (did, lens) = item
        p = (
            f"OPEN-ENDED REQUEST:\n{prompt}\n"
            + (f"CONTEXT:\n{context}\n" if context else "")
            + ("KEY ASSUMPTIONS:\n" + "\n".join(f"- {a}" for a in assumptions) + "\n" if assumptions else "")
            + f"\nTARGET RUBRIC TO SATISFY:\n{rubric_txt}\n\n"
            + f"DESIGN LENS ({did}): {lens}\n"
            + "Deliver a complete, concrete, high-signal response."
        )
        txt, models, _ = _call_llm(p, mode=s_mode, max_models=1, system_prompt=SYS_RUBRIC, timeout=160, slot_offset=d_idx)
        return {"id": did, "content": txt, "models": models}

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        drafts = list(ex.map(_make_draft, enumerate(draft_lenses)))

    # Step 3: Multi-Agent List-Wise Rubric Judging (2 verifiers)
    mav = listwise_mav_rank(prompt, drafts, criteria=rubric_txt, num_verifiers=2, mode=c_mode)
    by_id = {d["id"]: d for d in drafts}
    for r in mav["ranked"]:
        orig = by_id.get(r["id"])
        if orig and orig.get("models"):
            _record_bandit(orig["models"], r["score"] / 100.0, domain="open_ended")

    top = mav["ranked"][0] if mav["ranked"] else {"id": drafts[0]["id"], "score": 0, "critique": ""}
    runner = mav["ranked"][1] if len(mav["ranked"]) > 1 else None

    # Step 4: Rubric-Guided Fusion Polish
    fuse_prompt = (
        f"OPEN-ENDED REQUEST:\n{prompt}\n\n"
        f"WEIGHTED RUBRIC:\n{rubric_txt}\n\n"
        f"WINNING DRAFT ({top['id']}, MAV={top['score']}/100):\n{_trim(by_id[top['id']]['content'], 6500)}\n"
        f"VERIFIER CRITIQUE & MISSED ITEMS TO FIX:\n{top['critique']} | {top.get('testable_invariant', '')}\n\n"
        + (f"RUNNER-UP STRENGTHS TO BORROW ({runner['id']}, MAV={runner['score']}/100):\n{runner['critique']}\n{_trim(by_id[runner['id']]['content'], 2500)}\n\n" if runner else "")
        + "Produce the FINAL flagship response: keep the winning draft's clarity and structure, borrow the runner-up's strongest concrete insight, "
        "and explicitly close every missed rubric item. Zero meta-commentary about drafts."
    )
    final_ans, _, _ = _call_llm(fuse_prompt, mode=c_mode, max_models=1, system_prompt=SYS_RUBRIC, timeout=170)
    dt = time.time() - t0

    board = "\n".join(f"- {r['id']}: MAV={r['score']}/100 ({r['verifier_scores']}) | {r['critique'][:120]}" for r in mav["ranked"])
    return (
        f"=== ORION V6.0 RUBRIC-FORGE DEEP SYNTHESIS ({dt:.1f}s) ===\n"
        f"Mode: Deep Open-Ended (E-GenRM Weighted Rubric + 3 Drafts + 2-Verifier List-Wise MAV)\n\n"
        f"## CONTEXT-CONDITIONED RUBRIC\n{rubric_txt}\n\n"
        f"## LIST-WISE MAV DRAFT SCOREBOARD\n{board}\n\n"
        f"## FINAL POLISHED OUTPUT\n{final_ans}"
    )


# =========================================================================
# ENGINE 5: CLOSED-LOOP MODEL BANDIT -> mode_models.json ROUTER
# =========================================================================

def bandit_sync_routing(dry_run: bool = False, min_trials: int = 3, domain: str = "systems") -> str:
    """Routing reads current outcomes on every request. Never persist a reordered config."""
    import orion_redteam_mcp as red

    routes = {}
    for name in runtime.routing.read_modes(MODE_MODELS_PATH):
        _, active, standby = red.get_mode_pools(name, domain=domain, min_trials=min_trials)
        routes[name] = {"active": ["/".join(pair) for pair in active], "standby_count": len(standby)}
    return json.dumps(
        {"policy": "read-only, applied per request", "domain": domain, "dry_run": dry_run, "modes": routes}
    )
