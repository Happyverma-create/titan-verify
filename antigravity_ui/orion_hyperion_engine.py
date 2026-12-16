#!/usr/bin/env python3
'''Orion Intelligence 5.0 (V13 — HYPERION Cognitive Kernel).

Domain-agnostic test-time compute engine:
1. mcts_reason: Multi-depth UCB1 Thought-Graph Tree Search with 6 orthogonal cognitive operators,
   independent Process Reward Model (PRM) scoring, counterexample pruning, and backtracking.
2. symbolic_check: Compute-grounded proof & counterexample refutation sandbox (exact fractions,
   exhaustive small-N enumeration, randomized stress checks, sympy/z3 if installed).
3. synth_verifier: Self-bootstrapping universal evaluator generator with automated meta-validation
   against broken dummy targets (unlocks APEX-EVOLVE on any unseen task).
4. hyperion_solve: End-to-end meta-cognitive orchestrator unifying strategy recall, MCTS search,
   symbolic grounding, and dialectical synthesis.
5. strategy_memory: Cross-session archive of transferable winning reasoning patterns.
6. model_bandit: Live UCB skill leaderboard tracking verified model performance across sessions.
'''
import concurrent.futures
import datetime
import json
import math
import os
import random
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
HYP_ROOT = TITAN_DIR / "hyperion"
VERIFIERS_DIR = TITAN_DIR / "verifiers"
STRATEGY_PATH = TITAN_DIR / "strategy_memory.json"
BANDIT_PATH = TITAN_DIR / "model_bandit.json"
LEDGER_PATH = TITAN_DIR / "bug_ledger.json"
MODE_MODELS_PATH = TITAN_DIR / "mode_models.json"

COGNITIVE_OPERATORS = [
    {
        "id": "reformulate",
        "name": "First-Principles Reformulation",
        "instruction": (
            "Strip away surface framing. Restate the core problem in minimal mathematical or structural terms "
            "(state space, conservation laws, duality, necessary & sufficient conditions) and derive a clean solution from scratch."
        ),
    },
    {
        "id": "rep_shift",
        "name": "Representation & Data-Structure Shift",
        "instruction": (
            "Change the fundamental representation (e.g., primal <-> dual, spatial grid <-> graph/event-sweep, "
            "value-centric <-> delta-index, explicit tree <-> flat bitset/compressed coordinates) to collapse asymptotic complexity."
        ),
    },
    {
        "id": "relax_tighten",
        "name": "Relaxation -> Tightening / Potential Function",
        "instruction": (
            "Solve a relaxed or exact continuous/unconstrained version first to establish an upper bound or optimal structure, "
            "then design a principled projection, rounding, or local-search tightening pass that satisfies every hard constraint."
        ),
    },
    {
        "id": "adversarial_invert",
        "name": "Adversarial Inversion & Worst-Case Attack",
        "instruction": (
            "Think like a hostile problem setter trying to break the current approach. Construct concrete worst-case inputs, "
            "pathological topologies, or edge cases that break naive assumptions, then redesign the mechanism so those attacks fail."
        ),
    },
    {
        "id": "decompose",
        "name": "Multi-Scale / Hierarchical Decomposition",
        "instruction": (
            "Split the problem across scales or orthogonal phases (coarse global structure -> local high-precision refinement, "
            "or independent verifiable sub-contracts) so each stage is simple, fast, and independently provable."
        ),
    },
    {
        "id": "cross_fuse",
        "name": "Dialectical Cross-Branch Synthesis",
        "instruction": (
            "Fuse the highest-scoring mechanism of the parent branch with a complementary idea from a rival branch, "
            "explicitly resolving any conflict between their invariants to achieve strictly higher rigor or score."
        ),
    },
]

DEFAULT_STRATEGIES = [
    {
        "id": "strat-01",
        "domain": "optimization",
        "pattern": "O(1) Incremental Delta Evaluation + Full Time-Budget SA",
        "when_to_use": "Scored search or combinatorial problems with 1-5s runtime budgets.",
        "mechanism": "Maintain auxiliary sums/degrees so each move evaluates in O(1), run xorshift PRNG with exponential cooling up to 85% of the time limit, and verify hard constraints deterministically before output.",
        "tags": ["sa", "heuristic", "delta", "optimization", "ahc", "search"],
    },
    {
        "id": "strat-02",
        "domain": "algorithms",
        "pattern": "Primal-Dual / Coordinate Compression / Event-Sweep Shift",
        "when_to_use": "2D geometry, interval scheduling, or large integer coordinates (up to 1e9).",
        "mechanism": "Compress coordinates or sweep along one axis with a Fenwick/Segment tree to drop O(N^2) spatial checks to O(N log N).",
        "tags": ["geometry", "sweep", "fenwick", "segtree", "compression", "complexity"],
    },
    {
        "id": "strat-03",
        "domain": "systems",
        "pattern": "Write-Ahead Undo Log + Brute-Force Oracle Differential Fuzzing",
        "when_to_use": "Stateful engines, databases, compilers, caches, or transactional memory.",
        "mechanism": "Pair every optimized state machine with a tiny slow reference oracle (or existing ground-truth tool like gcc/sqlite3) and shrink random failing command traces via delta-debugging.",
        "tags": ["oracle", "fuzz", "transaction", "compiler", "database", "stateful"],
    },
    {
        "id": "strat-04",
        "domain": "math",
        "pattern": "Small-N Exhaustive Enumeration -> Pattern Proof -> Edge Falsification",
        "when_to_use": "Combinatorics, number theory, recurrences, invariants, or game theory.",
        "mechanism": "Before writing a general formula, compute exact answers for small N via brute-force Python, verify the closed form against every small case, then hunt counterexamples at boundary values (0, 1, primes, powers of 2).",
        "tags": ["math", "proof", "invariant", "combinatorics", "recurrence", "counterexample"],
    },
    {
        "id": "strat-05",
        "domain": "architecture",
        "pattern": "Strict Unidirectional State + Sentinel Boundaries",
        "when_to_use": "Linked structures, parsers, ASTs, concurrency pipelines, or state machines.",
        "mechanism": "Eliminate special-case null checks with sentinel nodes/states, enforce single-writer ownership, and separate pure computation from I/O side effects.",
        "tags": ["architecture", "sentinel", "parser", "concurrency", "clean"],
    },
    {
        "id": "strat-06",
        "domain": "debugging",
        "pattern": "Binary Search on State Space + Discriminating 1-Line Experiment",
        "when_to_use": "Complex multi-module bugs where intuition has already failed twice.",
        "mechanism": "Stop patching symptoms; split the execution pipeline in half with an assertion checking an invariant at the midpoint until the exact offending transition is isolated.",
        "tags": ["debug", "bisect", "invariant", "root-cause", "isolation"],
    },
    {
        "id": "strat-07",
        "domain": "optimization",
        "pattern": "Coarse-to-Fine Multi-Scale Refinement",
        "when_to_use": "Large continuous/discrete spaces where fine search gets trapped in local optima.",
        "mechanism": "Discover global topology on a coarse grid or cluster graph first, then project onto fine coordinates for boundary polishing and constraint compression.",
        "tags": ["multiscale", "coarse", "refinement", "grid", "cluster", "local-search"],
    },
    {
        "id": "strat-08",
        "domain": "verification",
        "pattern": "Self-Testing Metamorphic Invariants",
        "when_to_use": "Tasks with no external oracle (encryption, compression, solvers, compilers).",
        "mechanism": "Check algebraic relations that must always hold: decode(encode(x)) == x, symmetry/rotation invariance, monotonicity under relaxation, and idempotency.",
        "tags": ["metamorphic", "property", "testing", "oracle-free", "verification"],
    },
]

THINKER_SYS = (
    "You are HYPERION, a world-class Principal Scientist, Mathematician, and Systems Architect operating inside "
    "an MCTS Thought-Graph Search. Follow the exact Cognitive Operator and output structure requested with maximum "
    "depth, rigor, and zero fluff. Never act as a generic bug-review bot and never output NO_CRITICAL_BUGS."
)

PRM_SYS = (
    "You are an ultra-strict independent Process Reward Model (PRM) Judge inside HYPERION V5.0. "
    "Grade the candidate reasoning state honestly against the problem requirements. Penalize hand-waving, "
    "hidden flaws, unverified complexity leaps, or constraint violations ruthlessly. Return STRICT JSON inside a ```json block."
)

VERIFIER_SYS = (
    "You are a Principal Verification & Benchmark Engineer. Write ONE self-contained, deterministic, immediately "
    "runnable Python 3 verifier script using standard library (+ g++/rustc if compiling external binaries) that "
    "strictly checks all constraints and outputs a single line prefixed with `ORION_EVAL_JSON:`."
)

SYMBOLIC_SYS = (
    "You are a Formal Verification & Symbolic Computation Engineer. Translate the given claim/invariant into ONE "
    "self-contained Python 3 script that rigorously tests or attempts to falsify the claim (using exact fractions, "
    "exhaustive small-N checks, adversarial boundaries, and randomized stress trials). Print a final line starting "
    "with `SYMBOLIC_VERDICT: VERIFIED` or `SYMBOLIC_VERDICT: FALSIFIED | counterexample=...`."
)


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _safe_id(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(name or "").strip()).strip("-.")
    return s[:64] or f"hyp-{int(time.time())}"


def _detect_tiers() -> dict:
    pools = {}
    if MODE_MODELS_PATH.is_file():
        try:
            raw = json.loads(MODE_MODELS_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    cnt = len(v) if isinstance(v, list) else len(v.get("models") or v.get("pool") or []) if isinstance(v, dict) else 0
                    if cnt:
                        pools[k] = cnt
        except Exception:
            pass
    scout = next((m for m in ("titan", "titan-gpu", "intelligence", "titan-max") if pools.get(m, 0) > 0), "intelligence")
    cmd = next((m for m in ("intelligence", "titan-max", "titan-gpu", "titan") if pools.get(m, 0) > 0), "intelligence")
    return {"scout": scout, "commander": cmd, "pools": pools}


def _resolve_mode(req: str, tier: str) -> str:
    r = str(req or "auto").strip()
    if r and r.lower() != "auto":
        return r
    return _detect_tiers()[tier]


def _trim(s: str, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[:n] + "\n... [trimmed]"


def _extract_code(text: str, lang: str = "python") -> str:
    tags = ["python", "py"] if lang in ("python", "py") else [re.escape(lang)]
    pat = r"```(?:" + "|".join(tags) + r")\s*\n([\s\S]*?)```"
    blocks = re.findall(pat, str(text or ""), re.IGNORECASE)
    if not blocks:
        blocks = re.findall(r"```[a-zA-Z0-9_+#-]*\s*\n([\s\S]*?)```", str(text or ""))
    if not blocks:
        return ""
    blocks.sort(key=len, reverse=True)
    return blocks[0].strip()


def _extract_json_block(text: str):
    blocks = re.findall(r"```json\s*\n([\s\S]*?)```", str(text or ""), re.IGNORECASE)
    for b in reversed(blocks):
        try:
            return json.loads(b.strip())
        except Exception:
            pass
    # Fallback: find outermost JSON object containing "score"
    m = re.search(r"\{[\s\S]*\"score\"[\s\S]*\}", str(text or ""))
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return None


def _extract_responding_models(raw_out: str) -> list:
    models = []
    for m in re.finditer(r"^### \[\d+\]\s+([^\n(]+)", str(raw_out or ""), re.M):
        name = m.group(1).strip()
        if name and name not in models:
            models.append(name)
    return models


def _strip_redteam_header(raw_out: str) -> str:
    lines = str(raw_out or "").splitlines()
    out = []
    skip_cascade = False
    for ln in lines:
        if ln.startswith("Red-Team completed ("):
            continue
        if ln.startswith("### Auto-Failover Cascade"):
            skip_cascade = True
            continue
        if skip_cascade:
            if ln.startswith("### ["):
                skip_cascade = False
            else:
                continue
        out.append(ln)
    return "\n".join(out).strip()


# ---------------- MODEL SKILL BANDIT ----------------

def _ensure_bandit() -> dict:
    TITAN_DIR.mkdir(parents=True, exist_ok=True)
    if BANDIT_PATH.is_file():
        try:
            d = json.loads(BANDIT_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("models"), dict):
                return d
        except Exception:
            pass
    d = {"version": 5, "total_trials": 0, "models": {}}
    BANDIT_PATH.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
    return d


def record_bandit_reward(model_ids: list, reward_0_to_1: float, domain: str = "general"):
    if not model_ids:
        return
    import fcntl
    r = max(0.0, min(1.0, float(reward_0_to_1)))
    TITAN_DIR.mkdir(parents=True, exist_ok=True)
    lock_file = BANDIT_PATH.with_suffix(".lock")
    auto_sync = False
    with open(lock_file, "a+", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            d = _ensure_bandit()
            for mid in model_ids:
                m = d["models"].setdefault(mid, {"trials": 0, "reward_sum": 0.0, "best": 0.0, "domains": {}})
                m["trials"] += 1
                m["reward_sum"] = round(m["reward_sum"] + r, 4)
                m["best"] = round(max(m["best"], r), 4)
                m["last_seen"] = _utc_now()
                dom = m["domains"].setdefault(domain or "general", {"trials": 0, "reward_sum": 0.0})
                dom["trials"] += 1
                dom["reward_sum"] = round(dom["reward_sum"] + r, 4)
                d["total_trials"] += 1
            tmp = BANDIT_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, BANDIT_PATH)
            if d["total_trials"] > 0 and d["total_trials"] % 20 == 0 and not os.environ.get("ORION_NO_AUTO_BANDIT"):
                auto_sync = True
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
    if auto_sync:
        try:
            import importlib.util as _ilu
            _ap = Path(__file__).resolve().parent / "orion_apex_v6_engine.py"
            if _ap.is_file():
                _sp = _ilu.spec_from_file_location("orion_apex_v6_engine", str(_ap))
                _am = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_am)
                _am.bandit_sync_routing(dry_run=False, min_trials=3)
        except Exception:
            pass

def format_bandit_report(domain: str = "", limit: int = 12) -> str:
    d = _ensure_bandit()
    models = d.get("models") or {}
    if not models:
        return f"Model Skill Bandit ({BANDIT_PATH}): no empirical trials recorded yet. Run hyperion_solve or mcts_reason to populate."
    total = max(1, int(d.get("total_trials", 1)))
    rows = []
    for mid, st in models.items():
        if domain and domain in (st.get("domains") or {}):
            tr = st["domains"][domain]["trials"]
            rs = st["domains"][domain]["reward_sum"]
        else:
            tr = st.get("trials", 0)
            rs = st.get("reward_sum", 0.0)
        if tr <= 0:
            continue
        mean = rs / tr
        ucb = mean + 0.45 * math.sqrt(math.log(total + 1) / tr)
        rows.append((mean, ucb, tr, st.get("best", 0.0), mid))
    rows.sort(key=lambda x: (x[0], x[2]), reverse=True)
    lines = [f"=== HYPERION MODEL SKILL BANDIT ({len(rows)} models, {total} trials{', domain=' + domain if domain else ''}) ==="]
    for idx, (mean, ucb, tr, best, mid) in enumerate(rows[:limit], 1):
        lines.append(f"  {idx:2d}. {mid:<46} mean={mean*100:5.1f}  best={best*100:5.1f}  ucb={ucb*100:5.1f}  n={tr}")
    return "\n".join(lines)


# ---------------- DUAL EPISODIC STRATEGY MEMORY ----------------

def _ensure_strategies() -> dict:
    TITAN_DIR.mkdir(parents=True, exist_ok=True)
    if STRATEGY_PATH.is_file():
        try:
            d = json.loads(STRATEGY_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("strategies"), list):
                return d
        except Exception:
            pass
    d = {"version": 5, "strategies": list(DEFAULT_STRATEGIES)}
    STRATEGY_PATH.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
    return d


def query_strategies(query: str = "", domain: str = "", limit: int = 5) -> list:
    d = _ensure_strategies()
    items = d.get("strategies", [])
    tokens = set(re.findall(r"[a-z0-9_]+", f"{query} {domain}".lower()))
    if not tokens:
        return items[:limit]
    scored = []
    for it in items:
        hay = " ".join([
            str(it.get("domain", "")), str(it.get("pattern", "")),
            str(it.get("when_to_use", "")), str(it.get("mechanism", "")),
            " ".join(str(t) for t in it.get("tags", [])),
        ]).lower()
        sc = sum(2 if t in str(it.get("domain", "")).lower() else 1 for t in tokens if t in hay)
        if sc > 0:
            scored.append((sc, it))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored[:limit]] if scored else items[:min(3, limit)]


def log_strategy(domain: str, pattern: str, when_to_use: str, mechanism: str, tags=None) -> dict:
    d = _ensure_strategies()
    items = d["strategies"]
    key = (domain.strip().lower(), pattern.strip().lower())
    for ex in items:
        if (str(ex.get("domain", "")).lower(), str(ex.get("pattern", "")).lower()) == key:
            ex["when_to_use"] = when_to_use.strip()
            ex["mechanism"] = mechanism.strip()
            ex["updated_at"] = _utc_now()
            STRATEGY_PATH.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
            return ex
    entry = {
        "id": f"strat-{len(items)+1:02d}",
        "domain": (domain or "general").strip().lower(),
        "pattern": pattern.strip(),
        "when_to_use": when_to_use.strip(),
        "mechanism": mechanism.strip(),
        "tags": [str(t).strip().lower() for t in (tags or []) if str(t).strip()],
        "created_at": _utc_now(),
    }
    items.append(entry)
    STRATEGY_PATH.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
    return entry


def _query_bug_traps(query: str, domain: str, limit: int = 4) -> str:
    if not LEDGER_PATH.is_file():
        return "None."
    try:
        lessons = json.loads(LEDGER_PATH.read_text(encoding="utf-8")).get("lessons", [])
    except Exception:
        return "None."
    tokens = set(re.findall(r"[a-z0-9_]+", f"{query} {domain}".lower()))
    scored = []
    for it in lessons:
        hay = f"{it.get('domain','')} {it.get('bug_class','')} {it.get('root_cause','')} {' '.join(it.get('tags',[]))}".lower()
        sc = sum(1 for t in tokens if t in hay)
        if sc > 0:
            scored.append((sc, it))
    scored.sort(key=lambda x: x[0], reverse=True)
    top = [x[1] for x in scored[:limit]] or lessons[:2]
    return "\n".join(f"- [{x.get('domain')}] {x.get('bug_class')}: {x.get('prevention')}" for x in top)


# ---------------- TRANSPORT ----------------

def _call_llm(prompt: str, mode: str, max_models: int = 1, system_prompt: str = THINKER_SYS, file_paths=None, timeout: int = 210, slot_offset: int = 0) -> tuple:
    if not REDTEAM_MCP.is_file():
        return f"[ERROR] Backend {REDTEAM_MCP} not found.", []
    args = {"mode": mode, "max_models": max(1, min(int(max_models), 10)), "prompt": prompt}
    if file_paths:
        args["file_paths"] = list(file_paths)
    payload = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "run_redteam", "arguments": args},
    }) + "\n"
    env = dict(os.environ)
    env["ORION_SYSTEM_PROMPT"] = system_prompt
    if int(slot_offset) > 0:
        env["ORION_SLOT_OFFSET"] = str(int(slot_offset))
    else:
        env.pop("ORION_SLOT_OFFSET", None)
    try:
        proc = subprocess.run([sys.executable, str(REDTEAM_MCP)], input=payload, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return f"[ERROR] Backend timed out after {timeout}s", []
    except Exception as exc:
        return f"[ERROR] Backend invocation failed: {exc}", []
    for ln in reversed(proc.stdout.splitlines()):
        s = ln.strip()
        if s.startswith("{"):
            try:
                obj = json.loads(s)
                if "result" in obj:
                    raw = str(obj["result"]["content"][0]["text"])
                    return _strip_redteam_header(raw), _extract_responding_models(raw)
                if "error" in obj:
                    return f"[ERROR] {obj['error']}", []
            except Exception:
                continue
    return f"[ERROR] Empty backend output: {proc.stderr.strip()[:300]}", []


# ---------------- SYMBOLIC PROOF & COUNTEREXAMPLE SANDBOX ----------------

def run_symbolic_probe(probe_code: str, timeout: int = 20) -> dict:
    '''Execute a Python verification / counterexample probe in an isolated temp directory.'''
    try:
        compile(probe_code, "<symbolic_probe>", "exec")
    except SyntaxError as exc:
        return {"verdict": "SYNTAX_ERROR", "exit_code": 2, "stdout": "", "stderr": str(exc), "duration_sec": 0.0}
    with tempfile.TemporaryDirectory(prefix="orion_sym_") as td:
        script = Path(td) / "probe.py"
        script.write_text(probe_code + "\n", encoding="utf-8")
        t0 = time.perf_counter()
        try:
            VENV_FORMAL_PY = str(HOME / 'titan-verify/.venv/bin/python') if (HOME / 'titan-verify/.venv/bin/python').is_file() else sys.executable
            p = subprocess.run([VENV_FORMAL_PY, str(script)], cwd=td, capture_output=True, text=True, timeout=timeout)
            dur = round(time.perf_counter() - t0, 3)
            out = p.stdout.strip()
            err = p.stderr.strip()
            verdict = "INCONCLUSIVE"
            for ln in reversed(out.splitlines()):
                if "SYMBOLIC_VERDICT:" in ln:
                    verdict = ln.split("SYMBOLIC_VERDICT:", 1)[1].strip()
                    break
            if verdict == "INCONCLUSIVE":
                if p.returncode == 0:
                    verdict = "VERIFIED (exit 0)"
                else:
                    verdict = f"FALSIFIED_OR_ERROR (exit {p.returncode})"
            return {"verdict": verdict, "exit_code": p.returncode, "stdout": out[-3000:], "stderr": err[-1500:], "duration_sec": dur}
        except subprocess.TimeoutExpired:
            return {"verdict": f"TIMEOUT(>{timeout}s)", "exit_code": 124, "stdout": "", "stderr": "Probe timed out", "duration_sec": float(timeout)}


def symbolic_check(claim: str, context: str = "", probe_code: str = "", mode: str = "auto", timeout: int = 20) -> dict:
    if probe_code and probe_code.strip():
        res = run_symbolic_probe(probe_code.strip(), timeout=timeout)
        res["generated_code"] = probe_code.strip()
        return res
    cmd_mode = _resolve_mode(mode, "commander")
    prompt = (
        f"CLAIM / INVARIANT / COMPLEXITY BOUND TO VERIFY OR FALSIFY:\n{claim}\n\n"
        + (f"CONTEXT:\n{context}\n\n" if context else "")
        + "Write ONE self-contained Python 3 script (standard library: math, fractions, itertools, random; do not require third-party packages) that:\n"
        "1. Tests the claim exhaustively on small/boundary cases (0, 1, negatives, degenerate shapes, prime/composite edge values) AND randomized stress inputs.\n"
        "2. Actively hunts for a counterexample.\n"
        "3. Prints `SYMBOLIC_VERDICT: FALSIFIED | counterexample=<exact failing case>` and exits with code 1 if ANY counterexample is found.\n"
        "4. Prints `SYMBOLIC_VERDICT: VERIFIED | tested=<count and domain>` and exits with code 0 if every check passes.\n"
        "Output ONLY a ```python ... ``` code block."
    )
    raw, models = _call_llm(prompt, mode=cmd_mode, max_models=1, system_prompt=SYMBOLIC_SYS, timeout=150)
    code = _extract_code(raw, "python")
    if not code:
        return {"verdict": "GENERATION_FAILED", "exit_code": 1, "stdout": raw[:500], "stderr": "No python block extracted", "models": models}
    res = run_symbolic_probe(code, timeout=timeout)
    if res["verdict"] == "SYNTAX_ERROR":
        # 1 automatic repair attempt
        fix_prompt = f"Fix this SyntaxError ({res['stderr']}) in the verification script and output ONLY a ```python block:\n```python\n{code}\n```"
        raw2, models2 = _call_llm(fix_prompt, mode=cmd_mode, max_models=1, system_prompt=SYMBOLIC_SYS, timeout=120)
        code2 = _extract_code(raw2, "python")
        if code2:
            res = run_symbolic_probe(code2, timeout=timeout)
            code = code2
            models = models2 or models
    res["generated_code"] = code
    res["models"] = models
    reward = 1.0 if ("VERIFIED" in res["verdict"] or "FALSIFIED" in res["verdict"]) and res["verdict"] != "SYNTAX_ERROR" else 0.1
    record_bandit_reward(models, reward, domain="symbolic")
    return res


# ---------------- SELF-BOOTSTRAPPING UNIVERSAL VERIFIER ----------------

def synth_verifier(name: str, task: str, target_language: str = "python", mode: str = "auto") -> dict:
    VERIFIERS_DIR.mkdir(parents=True, exist_ok=True)
    vname = _safe_id(name)
    vpath = VERIFIERS_DIR / f"{vname}_eval.py"
    cmd_mode = _resolve_mode(mode, "commander")

    prompt = (
        f"PROBLEM SPECIFICATION:\n{task}\n\n"
        f"TARGET SOLUTION LANGUAGE: {target_language}\n\n"
        "Write a standalone, deterministic Python 3 verifier/benchmark script (`sys.argv[1]` = path to compiled binary or `.py` script, "
        "optional `--cases N` defaulting to 10) that:\n"
        "1. Generates deterministic, realistic test inputs (including edge cases and realistic scale) matching the problem spec.\n"
        "2. Runs the target solution on each case with proper timeouts, checks ALL hard constraints strictly (format, bounds, invariants), "
        "and computes a continuous numeric `score` (higher is better; invalid/illegal/crash/TLE -> `valid: false, score: 0.0`).\n"
        "3. Prints a final machine-readable line:\n"
        '   `ORION_EVAL_JSON:{"score": <float>, "valid": <bool>, "cases": <int>, "valid_cases": <int>, "avg_time_ms": <float>, "diagnostics": "<short summary>"}`\n'
        "4. Uses Python standard library only. Output ONLY ONE ```python ... ``` code block."
    )
    raw, models = _call_llm(prompt, mode=cmd_mode, max_models=1, system_prompt=VERIFIER_SYS, timeout=180)
    code = _extract_code(raw, "python")
    if not code:
        return {"ok": False, "path": str(vpath), "error": "Failed to extract Python verifier block", "raw": raw[:400]}

    def _meta_validate(script_code: str) -> tuple:
        try:
            compile(script_code, str(vpath), "exec")
        except SyntaxError as exc:
            return False, f"SyntaxError: {exc}"
        vpath.write_text(script_code + "\n", encoding="utf-8")
        # Meta-test against an intentionally broken dummy target -> MUST reject (valid=False)
        with tempfile.TemporaryDirectory(prefix="orion_vmeta_") as td:
            tdp = Path(td)
            dummy = tdp / ("broken.py" if target_language == "python" else "broken.sh")
            if target_language == "python":
                dummy.write_text("print('BROKEN_GARBAGE_OUTPUT')\n", encoding="utf-8")
            else:
                dummy.write_text("#!/bin/sh\necho BROKEN_GARBAGE_OUTPUT\n", encoding="utf-8")
                dummy.chmod(0o755)
            try:
                p = subprocess.run([sys.executable, str(vpath), str(dummy), "--cases", "2"], capture_output=True, text=True, timeout=30)
            except subprocess.TimeoutExpired:
                return False, "Meta-validation timed out (>30s) on broken dummy target"
            jline = next((l for l in reversed(p.stdout.splitlines()) if l.strip().startswith("ORION_EVAL_JSON:")), "")
            if not jline:
                return False, f"Missing ORION_EVAL_JSON line. stdout={p.stdout[-250:]} stderr={p.stderr[-250:]}"
            try:
                parsed = json.loads(jline.split("ORION_EVAL_JSON:", 1)[1].strip())
            except Exception as exc:
                return False, f"Malformed ORION_EVAL_JSON: {exc}"
            if parsed.get("valid") is True:
                return False, f"Verifier FAILED negative meta-test: accepted broken dummy target ({parsed})"
            return True, f"Negative meta-test passed (rejected broken target cleanly: {parsed.get('diagnostics', '')[:140]})"

    ok, msg = _meta_validate(code)
    if not ok:
        # 1 self-repair pass
        rep_prompt = (
            f"The verifier script failed meta-validation:\n{msg}\n\n"
            f"Fix it so it compiles cleanly, accepts `sys.argv[1]` and `--cases N`, rejects broken output with `valid: false`, "
            f"and prints `ORION_EVAL_JSON:{{...}}`. Output ONLY a ```python block:\n```python\n{_trim(code, 10000)}\n```"
        )
        raw2, models2 = _call_llm(rep_prompt, mode=cmd_mode, max_models=1, system_prompt=VERIFIER_SYS, timeout=160)
        code2 = _extract_code(raw2, "python")
        if code2:
            ok, msg = _meta_validate(code2)
            models = models2 or models

    record_bandit_reward(models, 1.0 if ok else 0.1, domain="verifier")
    vpath.chmod(0o755)
    eval_cmd = f"python3 {vpath} {{src}} --cases 10" if target_language == "python" else f"python3 {vpath} {{bin}} --cases 10"
    return {"ok": ok, "path": str(vpath), "meta_validation": msg, "suggested_eval_cmd": eval_cmd, "models": models}


# ---------------- UCB1 MCTS THOUGHT-GRAPH REASONING ----------------

def ucb1_score(node: dict, parent_visits: int, c_explore: float = 1.41) -> float:
    if node.get("pruned"):
        return -1e9
    visits = int(node.get("visits", 0))
    if visits == 0:
        return 1e6 + float(node.get("prm_score", 50.0))
    mean_val = float(node.get("value_sum", 0.0)) / visits
    return mean_val + c_explore * math.sqrt(math.log(max(2, int(parent_visits))) / visits)


def _tree_path(session_id: str) -> Path:
    d = HYP_ROOT / _safe_id(session_id)
    d.mkdir(parents=True, exist_ok=True)
    return d / "tree.json"


def _save_tree(tree: dict) -> Path:
    p = _tree_path(tree["session_id"])
    tree["updated_at"] = _utc_now()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(tree, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def _select_ucb_frontier(tree: dict) -> dict:
    nodes = tree["nodes"]
    by_id = {n["id"]: n for n in nodes}
    active = [n for n in nodes if not n.get("pruned") and n.get("depth", 0) < int(tree.get("max_depth", 3))]
    if not active:
        return by_id["root"]
    best_node = None
    best_u = -1e18
    for n in active:
        # Prefer nodes that have not yet been expanded fully
        if len(n.get("children", [])) >= int(tree.get("branch_factor", 3)):
            continue
        p = by_id.get(n.get("parent_id"), n)
        u = ucb1_score(n, max(2, int(p.get("visits", 1)) + int(tree.get("total_expansions", 1))))
        if u > best_u:
            best_u = u
            best_node = n
    return best_node or max(active, key=lambda x: float(x.get("prm_score", 0.0)))


def _backpropagate(tree: dict, node_id: str, reward_0_to_1: float):
    by_id = {n["id"]: n for n in tree["nodes"]}
    cur = by_id.get(node_id)
    while cur is not None:
        cur["visits"] = int(cur.get("visits", 0)) + 1
        cur["value_sum"] = round(float(cur.get("value_sum", 0.0)) + reward_0_to_1, 4)
        pid = cur.get("parent_id")
        cur = by_id.get(pid) if pid else None


def _grade_thought_node(task: str, domain: str, node_text: str, cmd_mode: str, file_paths=None) -> dict:
    prompt = (
        f"PROBLEM:\n{_trim(task, 2200)}\n\n"
        f"CANDIDATE REASONING BRANCH TO GRADE:\n{_trim(node_text, 4500)}\n\n"
        "Grade this reasoning state strictly as an independent Process Reward Model (PRM) on 0..100:\n"
        "- `rigor` (0-100): mathematical/algorithmic soundness, zero hand-waving\n"
        "- `leverage` (0-100): strength of paradigm/asymptotics/score ceiling vs naive approaches\n"
        "- `completeness` (0-100): covers edge cases, invariants, and concrete implementation path\n"
        "- `fatal_flaw` (bool): true if it violates a hard constraint or contains a proven logical contradiction\n"
        "- `score` (0-100): overall weighted score (set <= 25 if fatal_flaw is true)\n"
        "- `critique`: 2 crisp sentences naming the exact strongest point and exact weakest gap.\n"
        "- `testable_invariant`: 1 concrete mathematical or behavioral invariant that can be empirically tested in Python.\n\n"
        "Output ONLY a ```json block with keys: score, rigor, leverage, completeness, fatal_flaw, critique, testable_invariant."
    )
    raw, models = _call_llm(prompt, mode=cmd_mode, max_models=1, system_prompt=PRM_SYS, file_paths=file_paths, timeout=140)
    parsed = _extract_json_block(raw)
    if isinstance(parsed, dict) and "score" in parsed:
        sc = max(0.0, min(100.0, float(parsed.get("score", 50.0))))
        if parsed.get("fatal_flaw"):
            sc = min(sc, 25.0)
        return {
            "score": sc,
            "fatal_flaw": bool(parsed.get("fatal_flaw", False)),
            "critique": str(parsed.get("critique", ""))[:400],
            "testable_invariant": str(parsed.get("testable_invariant", ""))[:300],
            "judge_models": models,
        }
    return {
        "score": 50.0,
        "fatal_flaw": False,
        "critique": f"Unstructured PRM reply: {raw[:220]}",
        "testable_invariant": "",
        "judge_models": models,
    }


def mcts_reason(
    session_id: str,
    task: str,
    domain: str = "general",
    iterations: int = 2,
    branch_factor: int = 3,
    max_depth: int = 3,
    file_paths=None,
    scout_mode: str = "auto",
    commander_mode: str = "auto",
) -> dict:
    sid = _safe_id(session_id)
    tp = _tree_path(sid)
    s_mode = _resolve_mode(scout_mode, "scout")
    c_mode = _resolve_mode(commander_mode, "commander")
    t0 = time.time()

    if tp.is_file():
        tree = json.loads(tp.read_text(encoding="utf-8"))
        tree["branch_factor"] = int(branch_factor)
        tree["max_depth"] = int(max_depth)
    else:
        strats = query_strategies(task, domain, limit=4)
        strat_txt = "\n".join(f"- [{s['domain']}] {s['pattern']}: {s['mechanism']}" for s in strats)
        traps_txt = _query_bug_traps(task, domain, limit=4)
        tree = {
            "version": 5,
            "session_id": sid,
            "created_at": _utc_now(),
            "task": task.strip(),
            "domain": domain.strip().lower() or "general",
            "branch_factor": max(2, min(int(branch_factor), 4)),
            "max_depth": max(1, min(int(max_depth), 4)),
            "total_expansions": 0,
            "strategies_injected": strat_txt,
            "traps_injected": traps_txt,
            "nodes": [
                {
                    "id": "root",
                    "parent_id": None,
                    "depth": 0,
                    "operator": "root",
                    "content": f"ROOT PROBLEM:\n{task.strip()}",
                    "prm_score": 50.0,
                    "visits": 1,
                    "value_sum": 0.5,
                    "pruned": False,
                    "critique": "Initial unexpanded problem state.",
                    "testable_invariant": "",
                    "children": [],
                    "models": [],
                }
            ],
        }
        _save_tree(tree)

    bf = int(tree["branch_factor"])
    for it in range(max(1, int(iterations))):
        parent = _select_ucb_frontier(tree)
        depth = int(parent["depth"]) + 1
        used_ops = {
            n["operator"] for n in tree["nodes"] if n.get("parent_id") == parent["id"]
        }
        avail_ops = [op for op in COGNITIVE_OPERATORS if op["id"] not in used_ops]
        if len(avail_ops) < bf:
            avail_ops = list(COGNITIVE_OPERATORS)
        # Depth 1 favors Reformulate, Rep-Shift, Relax/Tighten; deeper levels include Invert & Cross-Fuse
        if depth == 1:
            chosen_ops = avail_ops[:bf]
        else:
            deep_pref = [op for op in avail_ops if op["id"] in ("adversarial_invert", "cross_fuse", "decompose", "rep_shift", "relax_tighten")]
            chosen_ops = (deep_pref + avail_ops)[:bf]

        # Best rival node for cross-branch fusion
        rivals = sorted(
            [n for n in tree["nodes"] if n["id"] != parent["id"] and n["id"] != "root" and not n.get("pruned")],
            key=lambda x: float(x.get("prm_score", 0.0)),
            reverse=True,
        )
        rival_ctx = f"\nRIVAL HIGH-SCORING BRANCH ({rivals[0]['id']}, score={rivals[0]['prm_score']:.1f}):\n{_trim(rivals[0]['content'], 1800)}\n" if rivals else ""

        # ORION_V6_LISTWISE_MCTS: Expand siblings in parallel, then grade side-by-side via List-Wise MAV
        def _expand_only(idx_op):
            idx, op = idx_op
            nid = f"d{depth}_n{len(tree['nodes']) + idx}"
            use_mode = c_mode if (depth >= 2 or op["id"] in ("cross_fuse", "adversarial_invert")) else s_mode
            prompt = (
                f"=== HYPERION MCTS EXPANSION (depth={depth}, operator={op['name']}) ===\n"
                f"PROBLEM:\n{tree['task']}\n\n"
                f"TRANSFERABLE WINNING STRATEGIES:\n{tree['strategies_injected']}\n\n"
                f"KNOWN BUG TRAPS TO AVOID:\n{tree['traps_injected']}\n\n"
                f"PARENT STATE ({parent['id']}, PRM={parent['prm_score']:.1f}):\n{_trim(parent['content'], 2600)}\n"
                f"PARENT PRM CRITIQUE / GAP TO SOLVE:\n{parent.get('critique', '')}\n"
                + (rival_ctx if op["id"] == "cross_fuse" else "")
                + f"\nMANDATORY COGNITIVE OPERATOR ({op['name']}):\n{op['instruction']}\n\n"
                "OUTPUT (dense, concrete, technically rigorous, <= 450 words):\n"
                "1. **Core Breakthrough / Representation**\n"
                "2. **Exact Algorithm / Proof Steps & Asymptotic Complexity**\n"
                "3. **Critical Invariants & Edge-Case Defenses**\n"
                "4. **Key Testable Claim** (1 falsifiable statement we can verify in code)"
            )
            content, models = _call_llm(prompt, mode=use_mode, max_models=1, system_prompt=THINKER_SYS, file_paths=file_paths, timeout=180, slot_offset=((it * bf) + idx - 1) % 8)
            return {"id": nid, "op": op, "content": content, "models": models, "mode_used": use_mode}

        with concurrent.futures.ThreadPoolExecutor(max_workers=bf) as ex:
            expanded = list(ex.map(_expand_only, enumerate(chosen_ops, 1)))

        lw_map = {}
        try:
            import importlib.util as _ilu
            _ap = Path(__file__).resolve().parent / "orion_apex_v6_engine.py"
            if _ap.is_file():
                _sp = _ilu.spec_from_file_location("orion_apex_v6_engine", str(_ap))
                _amod = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_amod)
                _mav = _amod.listwise_mav_rank(
                    tree["task"],
                    [{"id": x["id"], "content": f"Operator: {x['op']['name']}\n{x['content']}"} for x in expanded],
                    criteria="Rank side-by-side on mathematical/algorithmic rigor, asymptotic leverage, edge-case defenses, and concrete falsifiable invariants.",
                    num_verifiers=2,
                    mode=c_mode,
                    file_paths=file_paths,
                )
                if _mav.get("parsed_verifiers", 0) > 0:
                    lw_map = {r["id"]: r for r in _mav["ranked"]}
        except Exception:
            lw_map = {}

        new_children = []
        for x in expanded:
            if x["id"] in lw_map:
                prm = lw_map[x["id"]]
            else:
                prm = _grade_thought_node(tree["task"], tree["domain"], x["content"], c_mode, file_paths=file_paths)
            pruned = bool(prm.get("fatal_flaw") or float(prm.get("score", 50.0)) < 35.0)
            record_bandit_reward(x["models"], float(prm.get("score", 50.0)) / 100.0, domain=tree["domain"])
            new_children.append({
                "id": x["id"],
                "parent_id": parent["id"],
                "depth": depth,
                "operator": x["op"]["id"],
                "operator_name": x["op"]["name"],
                "content": x["content"],
                "prm_score": float(prm.get("score", 50.0)),
                "fatal_flaw": bool(prm.get("fatal_flaw", False)),
                "pruned": pruned,
                "critique": str(prm.get("critique", "")),
                "testable_invariant": str(prm.get("testable_invariant", "")),
                "visits": 0,
                "value_sum": 0.0,
                "children": [],
                "models": x["models"],
                "mode_used": x["mode_used"],
            })

        for ch in new_children:
            tree["nodes"].append(ch)
            parent.setdefault("children", []).append(ch["id"])
            reward = (ch["prm_score"] / 100.0) if not ch["pruned"] else 0.05
            _backpropagate(tree, ch["id"], reward)
        tree["total_expansions"] = int(tree.get("total_expansions", 0)) + len(new_children)
        _save_tree(tree)

    non_root = [n for n in tree["nodes"] if n["id"] != "root"]
    non_root.sort(key=lambda x: (not x.get("pruned", False), float(x.get("prm_score", 0.0))), reverse=True)
    best = non_root[0] if non_root else tree["nodes"][0]
    pruned_cnt = sum(1 for n in non_root if n.get("pruned"))

    # Reconstruct winning reasoning chain from root -> best
    by_id = {n["id"]: n for n in tree["nodes"]}
    chain = []
    cur = best
    while cur and cur["id"] != "root":
        chain.append(f"{cur['id']}({cur['operator']}:{cur['prm_score']:.0f})")
        cur = by_id.get(cur.get("parent_id"))
    chain.reverse()

    return {
        "session_id": sid,
        "elapsed_sec": round(time.time() - t0, 1),
        "total_nodes": len(non_root),
        "pruned_dead_ends": pruned_cnt,
        "winning_path": " -> ".join(chain),
        "best_node": {
            "id": best["id"],
            "depth": best["depth"],
            "operator": best.get("operator_name") or best["operator"],
            "prm_score": best["prm_score"],
            "critique": best.get("critique", ""),
            "testable_invariant": best.get("testable_invariant", ""),
            "models": best.get("models", []),
            "content": best["content"],
        },
        "tree_file": str(tp),
        "leaderboard": [
            {"id": n["id"], "depth": n["depth"], "op": n["operator"], "score": n["prm_score"], "pruned": n["pruned"], "critique": n["critique"][:110]}
            for n in non_root[:6]
        ],
    }


# ---------------- META-COGNITIVE FLAGSHIP CONTROLLER ----------------

def _classify_problem(task: str) -> str:
    t = task.lower()
    if any(k in t for k in ("maximize", "minimize", "heuristic", "atcoder", "ahc", "score =", "simulated annealing", "tsp", "packing", "routing", "throughput", "latency")):
        return "optimization"
    if any(k in t for k in ("compiler", "parser", "database", "sqlite", "kernel", "distributed", "raft", "transaction", "filesystem", "os", "interpreter")):
        return "systems"
    if any(k in t for k in ("prove", "theorem", "lemma", "recurrence", "modulo", "combinatorics", "probability", "eigenvalue", "graph theory", "polynomial")):
        return "math"
    if any(k in t for k in ("traceback", "segfault", "race condition", "deadlock", "bug", "regression", "crash")):
        return "debugging"
    return "algorithms"


def hyperion_solve(
    task: str,
    session_id: str = "",
    domain: str = "",
    iterations: int = 2,
    branch_factor: int = 3,
    verify_invariant: bool = True,
    build_verifier: bool = False,
    target_language: str = "python",
    file_paths=None,
) -> str:
    dom = domain.strip().lower() or _classify_problem(task)
    sid = _safe_id(session_id or f"{dom}-{int(time.time())}")
    t0 = time.time()

    # Stage 1: Multi-depth MCTS Thought-Graph Search
    mcts = mcts_reason(
        session_id=sid,
        task=task,
        domain=dom,
        iterations=iterations,
        branch_factor=branch_factor,
        max_depth=3,
        file_paths=file_paths,
    )
    best = mcts["best_node"]

    # Stage 2: Optional Empirical Symbolic Verification of Winning Invariant
    sym_res = None
    if verify_invariant and best.get("testable_invariant"):
        sym_res = symbolic_check(
            claim=best["testable_invariant"],
            context=f"Task: {task[:800]}\nWinning Design:\n{best['content'][:1600]}",
        )

    # Stage 3: Optional Universal Self-Bootstrapping Verifier (for APEX-EVOLVE handoff)
    ver_res = None
    if build_verifier:
        ver_res = synth_verifier(name=sid, task=task, target_language=target_language)

    # Stage 4: Final Dialectical Flagship Synthesis
    cmd_mode = _resolve_mode("auto", "commander")
    pruned_summary = "\n".join(
        f"- {r['id']} ({r['op']}, PRM={r['score']:.0f}, pruned={r['pruned']}): {r['critique']}"
        for r in mcts["leaderboard"]
    )
    synth_prompt = (
        f"=== HYPERION V5.0 FINAL DIALECTICAL SYNTHESIS (domain={dom}) ===\n"
        f"TASK:\n{task}\n\n"
        f"WINNING MCTS PATH ({mcts['winning_path']}, PRM={best['prm_score']:.1f}/100):\n{best['content']}\n\n"
        f"PRM CRITIQUE OF WINNING BRANCH:\n{best['critique']}\n\n"
        f"OTHER EXPLORED / PRUNED BRANCHES:\n{pruned_summary}\n\n"
        + (f"EMPIRICAL SYMBOLIC PROBE RESULT:\nVerdict: {sym_res['verdict']}\nStdout: {sym_res.get('stdout','')[:600]}\n\n" if sym_res else "")
        + "Synthesize the definitive, flagship engineering/mathematical solution:\n"
        "1. **Definitive Solution Architecture / Proof** (incorporating the PRM critique's fix for any remaining gap).\n"
        "2. **Exact Invariants & Complexity Guarantees** (explicitly honoring any symbolic counterexample if found).\n"
        "3. **Why Rejected Branches Lost** (preventing downstream regression).\n"
        "4. **Concrete Execution / Implementation Plan** (ready for direct coding or APEX-EVOLVE)."
    )
    final_txt, synth_models = _call_llm(synth_prompt, mode=cmd_mode, max_models=1, system_prompt=THINKER_SYS, file_paths=file_paths, timeout=180)
    record_bandit_reward(synth_models, min(1.0, best["prm_score"] / 100.0), domain=dom)

    dt = time.time() - t0
    lines = [
        f"=== ORION INTELLIGENCE 5.0 (HYPERION COGNITIVE KERNEL) — {dt:.1f}s ===",
        f"Session: {sid} | Auto-Domain: {dom} | MCTS Nodes: {mcts['total_nodes']} ({mcts['pruned_dead_ends']} pruned) | Best Path: {mcts['winning_path']} (PRM={best['prm_score']:.1f}/100)",
    ]
    if sym_res:
        lines.append(f"Symbolic Grounding: {sym_res['verdict']} ({sym_res.get('duration_sec', 0)}s) — claim: {best.get('testable_invariant', '')[:120]}")
    if ver_res:
        lines.append(f"Auto-Verifier: ok={ver_res['ok']} | {ver_res['path']} | cmd: `{ver_res.get('suggested_eval_cmd', '')}`")
    lines.append("\n## MCTS BRANCH LEADERBOARD\n" + pruned_summary)
    lines.append("\n## FLAGSHIP DIALECTICAL SYNTHESIS\n" + final_txt)
    return "\n".join(lines)
