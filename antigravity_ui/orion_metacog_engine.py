#!/usr/bin/env python3
"""Orion V9.0 (METACOG-PRIME) — Adaptive Thinking, Recursive Self-Interrogation,
Executable Differential/Sanitizer Verification, and Anti-Anchoring Discipline Memory.

Zero AI routing / zero model checker changes. Uses existing backend dispatch verbatim.
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOME = Path.home()
REDTEAM_MCP = Path(__file__).resolve().parent / "orion_redteam_mcp.py"
TITAN_DIR = HOME / ".titan-verify"
DISCIPLINE_PATH = TITAN_DIR / "discipline_memory.json"
MODE_MODELS_PATH = TITAN_DIR / "mode_models.json"

SIX_AXIS_CRITIQUE = [
    "1. ASYMPTOTIC & HARDWARE EFFICIENCY: Hidden O(N^2), avoidable heap allocations in inner loops, poor cache locality, redundant recomputation, or suboptimal algorithmic paradigm.",
    "2. BOUNDARY & NUMERICAL EDGE CASES: Empty/singleton/max inputs, integer overflow, signed/unsigned mismatch, off-by-one, floating-point precision/NaN, division by zero, duplicate keys.",
    "3. STATE, CONCURRENCY & ATOMICITY: Partial-mutation corruption on error, race conditions, lock ordering/deadlocks, resource/FD leaks, non-idempotent retries, dangling references.",
    "4. SPEC & CONTRACT DRIFT: Silent assumptions not guaranteed by the specification, wrong tie-breaking, mismatched I/O formatting, violated invariants.",
    "5. ADVERSARIAL & PATHOLOGICAL INPUTS: Worst-case hash collisions, skewed/clustered distributions, degenerate trees/graphs, deeply nested recursion stack overflow.",
    "6. ACCIDENTAL COMPLEXITY & PROOF GAP: Over-engineered fragile branches that hide bugs, untestable coupling, missing self-checks or missing differential/property tests.",
]

SEED_DISCIPLINE = {
    "version": 9,
    "principles": [
        {"domain": "general", "bug_class": "premature_coding", "rule": "State exact invariants, complexity lower bounds, and failure modes BEFORE writing code.", "wins": 5},
        {"domain": "cpp", "bug_class": "ub_memory", "rule": "Always test C++ changes under both -O3 release and ASan/UBSan or _GLIBCXX_DEBUG before claiming correctness.", "wins": 5},
        {"domain": "algorithms", "bug_class": "local_optima", "rule": "Prefer exact subproblem solvers (DP/Min-Cut/Flow), incremental O(1) delta updates, and structural LNS/Beam leaps over greedy constant tuning.", "wins": 5},
        {"domain": "algorithms", "bug_class": "history_anchoring", "rule": "When iterative gains flatten for 2 rounds, discard noisy commentary, keep only the verified best artifact, and attack the problem from first principles.", "wins": 5},
        {"domain": "systems", "bug_class": "partial_write", "rule": "Keep state mutations transactional: validate all preconditions and tests in isolation before committing live changes.", "wins": 5},
        {"domain": "concurrency", "bug_class": "race_deadlock", "rule": "Enforce strict lock hierarchy, bounded queues, explicit cancellation/timeouts, and idempotent retry semantics.", "wins": 4},
        {"domain": "geometry", "bug_class": "boundary_inclusion", "rule": "Explicitly prove on-edge / collinear / zero-area / self-intersection predicates with an independent exact oracle.", "wins": 4},
    ],
    "patterns": {
        "T0_Direct": {"uses": 0, "verified_passes": 0},
        "T1_Invariant_Verify": {"uses": 0, "verified_passes": 0},
        "T2_Dialectic_Oracle": {"uses": 0, "verified_passes": 0},
        "T3_FirstPrinciples_Dialectic_Proof": {"uses": 0, "verified_passes": 0},
    },
}


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _load_discipline() -> dict:
    TITAN_DIR.mkdir(parents=True, exist_ok=True)
    if DISCIPLINE_PATH.is_file():
        try:
            d = json.loads(DISCIPLINE_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict) and "principles" in d:
                return d
        except Exception:
            pass
    DISCIPLINE_PATH.write_text(json.dumps(SEED_DISCIPLINE, indent=2) + "\n", encoding="utf-8")
    return json.loads(json.dumps(SEED_DISCIPLINE))


def _save_discipline(data: dict) -> None:
    TITAN_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DISCIPLINE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, DISCIPLINE_PATH)


def record_discipline_lesson(domain: str, bug_class: str, invariant_rule: str, pattern_used: str = "", passed: bool = True) -> dict:
    """Persist a distilled, context-free engineering invariant (zero chat-history bloat)."""
    data = _load_discipline()
    dom = str(domain or "general").strip().lower()
    bcls = str(bug_class or "invariant").strip().lower()
    rule = str(invariant_rule or "").strip()
    updated = False
    if rule:
        for p in data["principles"]:
            if p["domain"] == dom and p["bug_class"] == bcls:
                p["rule"] = rule
                p["wins"] = int(p.get("wins", 1)) + (1 if passed else 0)
                p["updated_at"] = _utc_now()
                updated = True
                break
        if not updated:
            data["principles"].append({
                "domain": dom, "bug_class": bcls, "rule": rule,
                "wins": 1 if passed else 0, "updated_at": _utc_now(),
            })
        data["principles"] = sorted(data["principles"], key=lambda x: int(x.get("wins", 0)), reverse=True)[:80]
    if pattern_used:
        pat = data.setdefault("patterns", {}).setdefault(pattern_used, {"uses": 0, "verified_passes": 0})
        pat["uses"] += 1
        if passed:
            pat["verified_passes"] += 1
    _save_discipline(data)
    return {"ok": True, "total_principles": len(data["principles"]), "updated_existing": updated}


def query_discipline_memory(domain: str = "general", task: str = "", limit: int = 8) -> dict:
    data = _load_discipline()
    dom = str(domain or "general").strip().lower()
    toks = set(re.findall(r"[a-z0-9_]{3,}", (task + " " + dom).lower()))
    scored = []
    for p in data.get("principles", []):
        score = int(p.get("wins", 0)) * 0.2
        if p["domain"] == dom:
            score += 5.0
        elif p["domain"] == "general":
            score += 2.0
        ptoks = set(re.findall(r"[a-z0-9_]{3,}", (p["domain"] + " " + p["bug_class"] + " " + p["rule"]).lower()))
        score += len(toks & ptoks) * 1.5
        scored.append((score, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    return {
        "matched_principles": [p for _, p in scored[:limit]],
        "pattern_stats": data.get("patterns", {}),
    }


def assess_and_plan_thinking(task: str, context_summary: str = "") -> dict:
    """Adaptive Cognitive Depth & Discipline Planner (Tiers 0..3)."""
    text = f"{task}\n{context_summary}".lower()
    words = len(re.findall(r"\S+", task or ""))

    domains = []
    domain_kw = {
        "algorithms": ("ahc", "atcoder", "heuristic", "dp", "graph", "flow", "min-cut", "beam", "annealing", "optimiz", "np-hard", "complexity", "leetcode", "contest"),
        "systems": ("compiler", "database", "kv", "engine", "kernel", "allocator", "distributed", "raft", "wal", "storage", "protocol", "multi-file", "architecture", "refactor", "microservice"),
        "concurrency": ("thread", "async", "lock", "mutex", "atomic", "race", "deadlock", "concurrent", "parallel", "queue", "actor"),
        "cpp": ("c++", "cpp", "g++", "clang", "template", "simd", "avx", "bitboard", "pointer"),
        "rust": ("rust", "cargo", "borrow", "lifetime", "unsafe"),
        "geometry": ("polygon", "rect", "grid", "segment", "convex", "intersect", "coordinate", "geometry"),
        "math": ("proof", "theorem", "smt", "z3", "invariant", "formal", "induction", "probability", "matrix"),
        "debugging": ("bug", "crash", "segfault", "hang", "freeze", "corrupt", "leak", "regression", "bisect", "fail"),
    }
    for d, kws in domain_kw.items():
        if any(k in text for k in kws):
            domains.append(d)
    primary_domain = domains[0] if domains else "general"

    complexity = 0
    if words >= 25:
        complexity += 1
    if words >= 70 or len(domains) >= 2:
        complexity += 1
    if any(k in text for k in ("optimize", "fastest", "zero bug", "bug free", "beat", "frontier", "production", "distributed", "compiler", "engine", "transactional", "formal", "prove", "benchmark")):
        complexity += 2
    if any(k in text for k in ("multi-file", "entire repo", "complex system", "architecture", "from scratch", "ahc", "heuristic")):
        complexity += 2
    if words <= 12 and not domains:
        complexity = 0

    if complexity <= 1:
        tier, pattern, rounds = 0, "T0_Direct", 0
        steps = ["Answer directly with concise verification; zero unnecessary ceremony."]
    elif complexity <= 2:
        tier, pattern, rounds = 1, "T1_Invariant_Verify", 1
        steps = [
            "1. State preconditions, invariants, and edge cases.",
            "2. Produce clean implementation/answer.",
            "3. Run 1 focused self-interrogation pass + unit verification.",
        ]
    elif complexity <= 4:
        tier, pattern, rounds = 2, "T2_Dialectic_Oracle", 2
        steps = [
            "1. First-principles problem decomposition + complexity/memory lower bounds.",
            "2. Compare >=2 distinct paradigms before committing to an architecture.",
            "3. Run 2 rounds of 6-Axis Hostile Self-Interrogation.",
            "4. Verify via executable tests + edge-case/differential checks.",
        ]
    else:
        tier, pattern, rounds = 3, "T3_FirstPrinciples_Dialectic_Proof", 3
        steps = [
            "1. Map repo/contracts & define hard mathematical/system invariants BEFORE coding.",
            "2. Design >=3 orthogonal paradigms (avoiding naive incremental tweaks).",
            "3. Execute recursive 6-Axis Hostile Self-Interrogation until zero critical or asymptotic flaws remain.",
            "4. Gate every candidate through Dual-Build Sanitizers (ASan/UBSan), Differential Fuzz Oracles, and Micro-Benchmarks.",
            "5. If gains flatten, trigger clean-slate Epochal Forgetting from the verified BEST artifact and distill lessons into discipline memory.",
        ]

    mem = query_discipline_memory(primary_domain, task, limit=6)
    return {
        "tier": tier,
        "thinking_pattern": pattern,
        "recommended_critique_rounds": rounds,
        "primary_domain": primary_domain,
        "detected_domains": domains or ["general"],
        "protocol_steps": steps,
        "six_axis_audit": SIX_AXIS_CRITIQUE if tier >= 2 else SIX_AXIS_CRITIQUE[:3],
        "active_discipline_rules": mem["matched_principles"],
    }


def adversarial_verify_artifact(
    code: str,
    language: str = "python",
    test_harness: str = "",
    reference_code: str = "",
    diff_inputs=None,
    sanitize: bool = True,
    timeout: int = 45,
) -> dict:
    """Executable Proof Gate:
    - C++: Dual-builds Release (-O3) + Sanitizer (-fsanitize=address,undefined or -D_GLIBCXX_DEBUG fallback)
    - Python: Syntax + test harness + optional differential comparison against brute-force reference_code
    - Rust: rustc -O + test execution
    Returns structured pass/fail, exact sanitizer/diff counterexample, and release runtime ms.
    """
    lang = str(language or "python").strip().lower()
    tmp = Path(tempfile.mkdtemp(prefix="orion_verify_"))
    report = {"ok": False, "language": lang, "checks": [], "counterexample": None, "release_ms": None}
    try:
        if lang in ("cpp", "c++", "cxx", "cc", "cpp23"):
            gpp = shutil.which("g++") or shutil.which("clang++")
            if not gpp:
                return {**report, "error": "No g++/clang++ compiler found"}
            src = tmp / "sol.cpp"
            src.write_text(code + "\n", encoding="utf-8")
            rel_bin = tmp / "sol_rel.bin"

            # 1. Release build
            c_rel = subprocess.run([gpp, "-O3", "-march=native", "-std=gnu++23", "-Wall", "-Wextra", str(src), "-o", str(rel_bin)], capture_output=True, text=True, timeout=45)
            if c_rel.returncode != 0 and "gnu++23" in c_rel.stderr:
                c_rel = subprocess.run([gpp, "-O3", "-std=gnu++20", "-Wall", "-Wextra", str(src), "-o", str(rel_bin)], capture_output=True, text=True, timeout=45)
            if c_rel.returncode != 0:
                report["checks"].append({"name": "cpp_release_compile", "ok": False, "stderr": c_rel.stderr[-1500:]})
                return report
            report["checks"].append({"name": "cpp_release_compile", "ok": True, "warnings": c_rel.stderr[-600:]})

            # 2. Sanitizer / Debug-STL build
            san_bin = None
            if sanitize:
                cand_san = tmp / "sol_san.bin"
                c_san = subprocess.run([gpp, "-O1", "-g", "-std=gnu++20", "-fsanitize=address,undefined", "-fno-omit-frame-pointer", str(src), "-o", str(cand_san)], capture_output=True, text=True, timeout=45)
                if c_san.returncode == 0:
                    san_bin = cand_san
                    report["checks"].append({"name": "cpp_asan_ubsan_compile", "ok": True})
                else:
                    c_dbg = subprocess.run([gpp, "-O1", "-g", "-std=gnu++20", "-D_GLIBCXX_DEBUG", str(src), "-o", str(cand_san)], capture_output=True, text=True, timeout=45)
                    if c_dbg.returncode == 0:
                        san_bin = cand_san
                        report["checks"].append({"name": "cpp_glibcxx_debug_compile", "ok": True})

            # 3. Optional reference oracle compilation
            ref_bin = None
            if reference_code and reference_code.strip():
                ref_src = tmp / "ref.cpp"
                ref_src.write_text(reference_code + "\n", encoding="utf-8")
                rb = tmp / "ref.bin"
                cr = subprocess.run([gpp, "-O2", "-std=gnu++20", str(ref_src), "-o", str(rb)], capture_output=True, text=True, timeout=45)
                if cr.returncode == 0:
                    ref_bin = rb

            # 4. Run inputs (default single empty input if none & no custom harness)
            inputs = list(diff_inputs) if isinstance(diff_inputs, list) and diff_inputs else ([""] if not test_harness else [])
            total_ms = 0.0
            for idx, inp in enumerate(inputs):
                t0 = time.perf_counter()
                pr = subprocess.run([str(rel_bin)], input=str(inp), capture_output=True, text=True, timeout=timeout)
                dt = (time.perf_counter() - t0) * 1000.0
                total_ms += dt
                if pr.returncode != 0:
                    report["checks"].append({"name": f"release_run_{idx}", "ok": False, "rc": pr.returncode, "stderr": pr.stderr[-1000:]})
                    report["counterexample"] = str(inp)[:400]
                    return report
                if san_bin is not None:
                    ps = subprocess.run([str(san_bin)], input=str(inp), capture_output=True, text=True, timeout=timeout)
                    if ps.returncode != 0:
                        report["checks"].append({"name": f"sanitizer_run_{idx}", "ok": False, "rc": ps.returncode, "stderr": ps.stderr[-1500:]})
                        report["counterexample"] = str(inp)[:400]
                        return report
                if ref_bin is not None:
                    pref = subprocess.run([str(ref_bin)], input=str(inp), capture_output=True, text=True, timeout=timeout)
                    if pref.returncode == 0 and pr.stdout.strip() != pref.stdout.strip():
                        report["checks"].append({
                            "name": f"differential_oracle_{idx}", "ok": False,
                            "expected": pref.stdout.strip()[:300], "got": pr.stdout.strip()[:300],
                        })
                        report["counterexample"] = str(inp)[:400]
                        return report
            if inputs:
                report["release_ms"] = round(total_ms / len(inputs), 2)
                report["checks"].append({"name": "cpp_execution_and_sanitizer", "ok": True, "cases": len(inputs)})

            if test_harness and test_harness.strip():
                cmd = test_harness.replace("{bin}", str(rel_bin)).replace("{san_bin}", str(san_bin or rel_bin)).replace("{src}", str(src))
                pt = subprocess.run(cmd, shell=True, cwd=str(tmp), capture_output=True, text=True, timeout=timeout)
                report["checks"].append({"name": "custom_harness", "ok": pt.returncode == 0, "stdout": pt.stdout[-800:], "stderr": pt.stderr[-800:]})
                if pt.returncode != 0:
                    return report
            report["ok"] = True
            return report

        elif lang in ("python", "py"):
            src = tmp / "sol.py"
            src.write_text(code + "\n", encoding="utf-8")
            try:
                compile(code, str(src), "exec")
                report["checks"].append({"name": "py_syntax", "ok": True})
            except SyntaxError as exc:
                report["checks"].append({"name": "py_syntax", "ok": False, "error": str(exc)})
                return report

            ref_src = None
            if reference_code and reference_code.strip():
                ref_src = tmp / "ref.py"
                ref_src.write_text(reference_code + "\n", encoding="utf-8")

            inputs = list(diff_inputs) if isinstance(diff_inputs, list) and diff_inputs else []
            total_ms = 0.0
            for idx, inp in enumerate(inputs):
                t0 = time.perf_counter()
                pr = subprocess.run([sys.executable, str(src)], input=str(inp), capture_output=True, text=True, timeout=timeout)
                total_ms += (time.perf_counter() - t0) * 1000.0
                if pr.returncode != 0:
                    report["checks"].append({"name": f"py_run_{idx}", "ok": False, "stderr": pr.stderr[-1200:]})
                    report["counterexample"] = str(inp)[:400]
                    return report
                if ref_src is not None:
                    pref = subprocess.run([sys.executable, str(ref_src)], input=str(inp), capture_output=True, text=True, timeout=timeout)
                    if pref.returncode == 0 and pr.stdout.strip() != pref.stdout.strip():
                        report["checks"].append({
                            "name": f"differential_oracle_{idx}", "ok": False,
                            "expected": pref.stdout.strip()[:300], "got": pr.stdout.strip()[:300],
                        })
                        report["counterexample"] = str(inp)[:400]
                        return report
            if inputs:
                report["release_ms"] = round(total_ms / len(inputs), 2)
                report["checks"].append({"name": "py_diff_oracle", "ok": True, "cases": len(inputs)})

            if test_harness and test_harness.strip():
                tfile = tmp / "test_harness.py"
                tfile.write_text(test_harness + "\n", encoding="utf-8")
                pt = subprocess.run([sys.executable, str(tfile)], cwd=str(tmp), capture_output=True, text=True, timeout=timeout)
                report["checks"].append({"name": "py_test_harness", "ok": pt.returncode == 0, "stdout": pt.stdout[-800:], "stderr": pt.stderr[-1000:]})
                if pt.returncode != 0:
                    return report
            report["ok"] = True
            return report

        else:
            return {**report, "error": f"Unsupported language for local sandbox: {lang}"}
    except subprocess.TimeoutExpired:
        report["checks"].append({"name": "timeout", "ok": False, "error": f"Timed out after {timeout}s"})
        return report
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _default_mode() -> str:
    if MODE_MODELS_PATH.is_file():
        try:
            raw = json.loads(MODE_MODELS_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for m in ("intelligence", "titan-max", "titan-gpu", "titan"):
                    v = raw.get(m)
                    cnt = len(v) if isinstance(v, list) else len(v.get("models") or v.get("pool") or []) if isinstance(v, dict) else 0
                    if cnt > 0:
                        return m
        except Exception:
            pass
    return "intelligence"


def _call_backend(prompt: str, system_prompt: str, mode: str = "auto", slot_offset: int = 0, timeout: int = 210) -> str:
    if not REDTEAM_MCP.is_file():
        return f"[ERROR] Backend {REDTEAM_MCP} not found."
    use_mode = _default_mode() if (not mode or mode == "auto") else mode
    payload = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "run_redteam", "arguments": {"mode": use_mode, "max_models": 1, "prompt": prompt}},
    }) + "\n"
    env = dict(os.environ)
    env["ORION_SYSTEM_PROMPT"] = system_prompt
    if slot_offset > 0:
        env["ORION_SLOT_OFFSET"] = str(slot_offset)
    else:
        env.pop("ORION_SLOT_OFFSET", None)
    try:
        proc = subprocess.run([sys.executable, str(REDTEAM_MCP)], input=payload, capture_output=True, text=True, timeout=timeout, env=env)
    except Exception as exc:
        return f"[ERROR] Backend call failed: {exc}"
    for line in reversed(proc.stdout.splitlines()):
        s = line.strip()
        if s.startswith("{"):
            try:
                obj = json.loads(s)
                if "result" in obj:
                    return str(obj["result"]["content"][0]["text"])
                if "error" in obj:
                    return f"[ERROR] {obj['error']}"
            except Exception:
                continue
    return f"[ERROR] Unparseable output: {proc.stderr[-300:]}"


def _extract_code(text: str, lang: str) -> str:
    blocks = re.findall(r"```[a-zA-Z0-9_+#-]*\s*\n([\s\S]*?)```", str(text or ""))
    if not blocks:
        return ""
    blocks.sort(key=len, reverse=True)
    return blocks[0].strip()


def dialectic_self_interrogate(
    task: str,
    draft_code: str = "",
    language: str = "python",
    test_harness: str = "",
    reference_code: str = "",
    diff_inputs=None,
    max_rounds: int = 3,
    mode: str = "auto",
) -> dict:
    """Recursive Self-Questioning & Proof-Gated Synthesis Loop:
    1. Adaptive Think-Depth Plan + Active Discipline Rules
    2. Initial First-Principles Thesis (if no draft_code provided)
    3. Repeated 6-Axis Hostile Red-Team Self-Interrogation + Executable Sanitizer/Oracle Gate
    4. Clean-Slate Synthesis until VERIFIED_OPTIMAL or round budget reached.
    """
    plan = assess_and_plan_thinking(task)
    rounds = max(1, min(int(max_rounds), 5))
    rules_txt = "\n".join(f"- [{r['domain']}/{r['bug_class']}] {r['rule']}" for r in plan["active_discipline_rules"])
    history = []

    cur_code = draft_code.strip()
    if not cur_code:
        thesis_prompt = (
            f"=== METACOG-PRIME V9.0 | FIRST-PRINCIPLES ARCHITECTURE & IMPLEMENTATION ({language}) ===\n"
            f"ADAPTIVE TIER: {plan['tier']} ({plan['thinking_pattern']})\n"
            f"ACTIVE ENGINEERING DISCIPLINE:\n{rules_txt}\n\n"
            f"TASK:\n{task}\n\n"
            "Before coding, explicitly state: (1) Hard Invariants, (2) Asymptotic & Memory Lower Bounds, "
            "(3) Why your chosen paradigm beats naive alternatives. Then output ONE complete, bug-free, optimal ```"
            + language + " block."
        )
        raw = _call_backend(thesis_prompt, "You are a Principal Systems & Algorithms Architect. Never settle for naive solutions.", mode=mode, slot_offset=0)
        cur_code = _extract_code(raw, language) or raw
        history.append({"round": 0, "phase": "thesis", "code_len": len(cur_code)})

    best_code = cur_code
    best_verified = False

    for r in range(1, rounds + 1):
        # Step A: Executable Proof Gate BEFORE trusting any text opinion
        v_res = adversarial_verify_artifact(
            cur_code, language=language, test_harness=test_harness,
            reference_code=reference_code, diff_inputs=diff_inputs, sanitize=True,
        )
        if v_res.get("ok"):
            best_code = cur_code
            best_verified = True

        # Step B: Hostile 6-Axis Self-Interrogation (fresh unbiased critic slot)
        axes = "\n".join(SIX_AXIS_CRITIQUE)
        critic_prompt = (
            f"=== METACOG-PRIME HOSTILE SELF-INTERROGATION (ROUND {r}/{rounds}) ===\n"
            f"TASK:\n{task[:2500]}\n\n"
            f"EXECUTABLE VERIFICATION RESULT:\n{json.dumps(v_res, indent=2)[:2000]}\n\n"
            f"CURRENT ARTIFACT ({language}):\n```{language}\n{cur_code[:60000]}\n```\n\n"
            f"INTERROGATE THIS SOLUTION RUTHLESSLY ACROSS ALL 6 AXES:\n{axes}\n\n"
            "Be brutally honest. List ONLY concrete, actionable defects (bugs, UB, edge-case failures, asymptotic/constant-factor bottlenecks, or architectural weaknesses). "
            "If AND ONLY IF verification passed AND zero concrete correctness or optimization defects remain, output the exact token `CONVERGED_OPTIMAL`."
        )
        critique = _call_backend(
            critic_prompt,
            "You are a Hostile Formal Verification & Performance Auditor. Assume the code has hidden bugs and suboptimal complexity until proven otherwise.",
            mode=mode, slot_offset=(r * 2) % 8,
        )
        converged = ("CONVERGED_OPTIMAL" in critique) and bool(v_res.get("ok"))
        history.append({"round": r, "verified": v_res.get("ok"), "release_ms": v_res.get("release_ms"), "converged": converged, "critique_head": critique[:400]})
        if converged:
            break

        # Step C: Clean-Slate Synthesis fixing EVERY verified failure + hostile critique finding
        synth_prompt = (
            f"=== METACOG-PRIME CLEAN-SLATE SYNTHESIS (ROUND {r}/{rounds}) ===\n"
            f"TASK:\n{task[:2500]}\n\n"
            f"EXECUTABLE PROOF FEEDBACK:\n{json.dumps(v_res, indent=2)[:2000]}\n\n"
            f"HOSTILE AUDIT FINDINGS TO ELIMINATE:\n{critique[:4000]}\n\n"
            f"CURRENT CODE:\n```{language}\n{cur_code[:60000]}\n```\n\n"
            f"Produce ONE complete, strictly better, bug-free, maximally optimized ```{language} ... ``` implementation resolving every single valid finding."
        )
        raw_next = _call_backend(
            synth_prompt,
            "You are a Grandmaster Systems & Algorithms Engineer synthesizing a formally sound, maximally optimized implementation.",
            mode=mode, slot_offset=(r * 2 + 1) % 8,
        )
        next_code = _extract_code(raw_next, language)
        if next_code:
            cur_code = next_code

    # Final verification on last synthesized artifact
    final_v = adversarial_verify_artifact(
        cur_code, language=language, test_harness=test_harness,
        reference_code=reference_code, diff_inputs=diff_inputs, sanitize=True,
    )
    if final_v.get("ok"):
        best_code = cur_code
        best_verified = True

    record_discipline_lesson(
        plan["primary_domain"], "dialectic_run",
        f"Pattern {plan['thinking_pattern']} completed in {len(history)} rounds (verified={best_verified}).",
        pattern_used=plan["thinking_pattern"], passed=best_verified,
    )
    return {
        "verified": best_verified,
        "plan": plan,
        "rounds_executed": len(history),
        "final_verification": final_v,
        "history": history,
        "final_code": best_code,
    }
