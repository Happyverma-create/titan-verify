#!/usr/bin/env python3
'''Orion V7.0 (SHINKA-APEX) — Frontier Evolutionary Algorithm-Engineering Engine.

Unifies:
- ShinkaEvolve: Surgical SEARCH/REPLACE diff mutations + full rewrites + novelty rejection + online meta-scratchpad
- TTT-Discover: PUCT parent selection with Q_max (peak outlier child reward) + rank prior P(s) + lineage blocking
- Sakana AI Self-Refine: Automatic targeted compile/constraint error repair before discarding near-miss mutants
- AlphaEvolve / AgenticEvolve: Heterogeneous multi-island search (ORION_SLOT_OFFSET) + 2-stage cascade + crossover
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
import time
from pathlib import Path

HOME = Path.home()
REDTEAM_MCP = Path(__file__).resolve().parent / "orion_redteam_mcp.py"
TITAN_DIR = HOME / ".titan-verify"
EVO_ROOT = TITAN_DIR / "evolution"
MODE_MODELS_PATH = TITAN_DIR / "mode_models.json"

DEFAULT_ISLANDS = [
    {
        "name": "MultiScale-LUT-SA",
        "strategy": (
            "Optimize multi-resolution grid initialization (including adaptive non-uniform quantile grids and shifted origins), "
            "fast O(1) simple-point topology LUT Simulated Annealing, block/strip moves, and temperature schedules to maximize global cluster capture."
        ),
    },
    {
        "name": "Exact-Coord-Refinement",
        "strategy": (
            "Push Phase-3 exact integer-coordinate polygon optimization: optimal 1-pixel edge sliding, targeted edge-splitting/notch-carving "
            "around dense boundary clusters, collinear/low-yield notch collapsing, and 1-pixel slit-carving of interior negative pockets."
        ),
    },
    {
        "name": "Steiner-Corridor-Packing",
        "strategy": (
            "Discover high-density positive clusters first (e.g., KDE/connected positive peaks) and link top disjoint clusters via "
            "minimum-loss narrow corridors or MST/Steiner bridges respecting perimeter and vertex budgets before fine refinement."
        ),
    },
    {
        "name": "Speed-Budget-Hybrid",
        "strategy": (
            "Maximize iterations-per-second via cache-friendly flat arrays, spatial buckets/prefix tables, faster conflict detection, "
            "and multi-start restarts so the solver exploits ~90% of the time limit with higher search throughput."
        ),
    },
]

ENGINEER_SYS_PROMPT = (
    "You are a Grandmaster Competitive Algorithm Engineer targeting #1 on AtCoder Heuristic Contests / ALE-Bench. "
    "Maximize the verified benchmark score with strict constraint validity and zero TLE. "
    "Prefer surgical SEARCH/REPLACE diffs when improving a strong parent solver so no working optimization is lost; "
    "use a full compilable code block only when doing a structural paradigm rewrite or when no parent exists. "
    "Never output bug-review chatter or NO_CRITICAL_BUGS."
)

REPAIR_SYS_PROMPT = (
    "You are a C++23/Python/Rust Debugging Specialist running Sakana-style Self-Refine repair. "
    "Fix the exact compile error, runtime crash, TLE, or geometric/constraint violation cleanly without stripping away the algorithmic upgrade. "
    "Output either surgical SEARCH/REPLACE blocks or ONE complete compilable code block."
)

REFLECTOR_SYS_PROMPT = (
    "You are a Principal Algorithm Scientist maintaining an online ShinkaEvolve Meta-Scratchpad. "
    "Synthesize concrete, quantitative causal findings (WHAT_GAINED_SCORE, WHAT_FAILED, REMAINING_HEADROOM, NEXT_BREAKTHROUGH). Zero filler."
)


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _safe_id(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(name or "").strip()).strip("-.")
    return s[:64] or f"evo-{int(time.time())}"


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


def _run_dir(run_id: str) -> Path:
    d = EVO_ROOT / _safe_id(run_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / "candidates").mkdir(exist_ok=True)
    return d


def _archive_path(run_id: str) -> Path:
    return _run_dir(run_id) / "archive.json"


def _scratchpad_path(run_id: str) -> Path:
    return _run_dir(run_id) / "meta_scratchpad.md"


def load_archive(run_id: str):
    p = _archive_path(run_id)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def save_archive(arc: dict) -> Path:
    p = _archive_path(arc["run_id"])
    arc["updated_at"] = _utc_now()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(arc, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def _ext_for_lang(lang: str) -> str:
    l = str(lang or "cpp").strip().lower()
    if l in ("cpp", "c++", "cxx", "cc", "cpp23"):
        return ".cpp"
    if l in ("rust", "rs"):
        return ".rs"
    return ".py"


def _extract_code_block(text: str, lang: str) -> str:
    l = str(lang or "cpp").strip().lower()
    tags = ["cpp", "c\\+\\+", "cxx", "cc"] if l in ("cpp", "c++", "cxx", "cc", "cpp23") else ["rust", "rs"] if l in ("rust", "rs") else ["python", "py"]
    pat = r"```(?:" + "|".join(tags) + r")\s*\n([\s\S]*?)```"
    blocks = re.findall(pat, str(text or ""), re.IGNORECASE)
    if not blocks:
        blocks = re.findall(r"```[a-zA-Z0-9_+#-]*\s*\n([\s\S]*?)```", str(text or ""))
    if not blocks:
        return ""
    blocks.sort(key=len, reverse=True)
    return blocks[0].strip()


def apply_search_replace_diffs(parent_code: str, llm_output: str) -> tuple:
    '''Apply ShinkaEvolve/AlphaEvolve SEARCH/REPLACE blocks cleanly. Returns (new_code, num_applied).'''
    if not parent_code or "<<<<<<< SEARCH" not in str(llm_output or ""):
        return "", 0
    blocks = re.findall(
        r"<<<<<<< SEARCH\s*\n([\s\S]*?)\n=======\s*\n([\s\S]*?)\n>>>>>>> REPLACE",
        str(llm_output),
    )
    if not blocks:
        return "", 0
    cur = parent_code
    applied = 0
    for search_txt, replace_txt in blocks:
        if search_txt in cur:
            cur = cur.replace(search_txt, replace_txt, 1)
            applied += 1
        else:
            # Whitespace-trimmed line-block fallback
            s_lines = [ln.rstrip() for ln in search_txt.splitlines()]
            c_lines = cur.splitlines()
            c_trim = [ln.rstrip() for ln in c_lines]
            n = len(s_lines)
            for idx in range(len(c_trim) - n + 1):
                if c_trim[idx : idx + n] == s_lines:
                    cur = "\n".join(c_lines[:idx] + replace_txt.splitlines() + c_lines[idx + n :])
                    applied += 1
                    break
    return (cur, applied) if applied > 0 else ("", 0)


def _code_shingles(code: str, k: int = 5) -> set:
    toks = re.findall(r"[A-Za-z_]\w*|\d+|==|!=|<=|>=|&&|\|\||[+\-*/%<>={}\[\]();]", str(code or ""))
    if len(toks) < k:
        return set(toks)
    return {" ".join(toks[i : i + k]) for i in range(0, len(toks) - k + 1, 2)}


def max_archive_similarity(code: str, arc: dict) -> float:
    sh = _code_shingles(code)
    if not sh:
        return 0.0
    best_sim = 0.0
    for n in (arc.get("nodes") or [])[-16:]:
        sp = n.get("src_path")
        if sp and Path(sp).is_file():
            osh = _code_shingles(Path(sp).read_text(encoding="utf-8", errors="replace"))
            if osh:
                inter = len(sh & osh)
                union = len(sh | osh)
                if union:
                    best_sim = max(best_sim, inter / union)
    return round(best_sim, 4)


def _call_llm(prompt: str, mode: str, max_models: int = 1, system_prompt: str = ENGINEER_SYS_PROMPT, timeout: int = 210, slot_offset: int = 0) -> str:
    if not REDTEAM_MCP.is_file():
        return f"[ERROR] Backend {REDTEAM_MCP} not found."
    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "run_redteam", "arguments": {"mode": mode, "max_models": max(1, min(int(max_models), 10)), "prompt": prompt}},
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
        return f"[ERROR] LLM call timed out after {timeout}s"
    except Exception as exc:
        return f"[ERROR] LLM call failed: {exc}"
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
    return f"[ERROR] Unparseable LLM output: {proc.stderr.strip()[:300]}"


def _parse_eval_output(stdout: str, stderr: str, rc: int) -> dict:
    for line in reversed(stdout.splitlines()):
        s = line.strip()
        if s.startswith("ORION_EVAL_JSON:"):
            try:
                return json.loads(s[len("ORION_EVAL_JSON:"):].strip())
            except Exception:
                pass
        if s.startswith("{") and s.endswith("}"):
            try:
                d = json.loads(s)
                if "score" in d:
                    return d
            except Exception:
                pass
    m = re.search(r"(?:SCORE|score)\s*[:=]\s*([-+]?\d+(?:\.\d+)?)", stdout)
    if m and rc == 0:
        return {"score": float(m.group(1)), "valid": True, "diagnostics": stdout[-500:]}
    return {"score": 0.0, "valid": False, "diagnostics": f"exit={rc} stdout={stdout[-300:]} stderr={stderr[-300:]}"}


def compile_and_evaluate(code: str, language: str, eval_cmd: str, fast_eval_cmd: str, workdir: str, run_dir: Path, cand_id: str, timeout: int = 180) -> dict:
    ext = _ext_for_lang(language)
    src_path = run_dir / "candidates" / f"{cand_id}{ext}"
    src_path.write_text(code + "\n", encoding="utf-8")
    bin_path = src_path

    lang = str(language or "cpp").strip().lower()
    if lang in ("cpp", "c++", "cxx", "cc", "cpp23"):
        bin_path = run_dir / "candidates" / f"{cand_id}.bin"
        gpp = shutil.which("g++") or shutil.which("clang++")
        if not gpp:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": "No g++/clang++ compiler found"}
        comp = subprocess.run([gpp, "-O3", "-march=native", "-std=gnu++23", "-pipe", str(src_path), "-o", str(bin_path)], capture_output=True, text=True, timeout=45)
        if comp.returncode != 0 and ("unrecognized command-line option" in comp.stderr or "gnu++23" in comp.stderr):
            comp = subprocess.run([gpp, "-O3", "-std=gnu++20", "-pipe", str(src_path), "-o", str(bin_path)], capture_output=True, text=True, timeout=45)
        if comp.returncode != 0:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"COMPILE_ERROR:\n{comp.stderr[-1200:]}"}
    elif lang in ("rust", "rs"):
        bin_path = run_dir / "candidates" / f"{cand_id}.bin"
        comp = subprocess.run(["rustc", "-O", str(src_path), "-o", str(bin_path)], capture_output=True, text=True, timeout=60)
        if comp.returncode != 0:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"COMPILE_ERROR:\n{comp.stderr[-1200:]}"}
    else:
        try:
            compile(code, str(src_path), "exec")
        except SyntaxError as exc:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"SYNTAX_ERROR: {exc}"}

    def _run_eval(template: str, lim: int) -> dict:
        cmd = template.replace("{bin}", str(bin_path)).replace("{src}", str(src_path))
        t0 = time.time()
        try:
            p = subprocess.run(cmd, shell=True, cwd=workdir or str(run_dir), capture_output=True, text=True, timeout=lim)
            res = _parse_eval_output(p.stdout, p.stderr, p.returncode)
            res["eval_wall_sec"] = round(time.time() - t0, 2)
            return res
        except subprocess.TimeoutExpired:
            return {"score": 0.0, "valid": False, "diagnostics": f"EVAL_TIMEOUT(>{lim}s)", "eval_wall_sec": lim}
        except Exception as exc:
            return {"score": 0.0, "valid": False, "diagnostics": f"EVAL_ERROR: {exc}", "eval_wall_sec": round(time.time() - t0, 2)}

    if fast_eval_cmd:
        fast = _run_eval(fast_eval_cmd, min(timeout, 60))
        if not fast.get("valid"):
            fast["src_path"] = str(src_path)
            fast["stage"] = "fast_rejected"
            return fast

    full = _run_eval(eval_cmd, timeout)
    full["src_path"] = str(src_path)
    full["stage"] = "full"
    return full


def select_puct_parent(arc: dict, island_idx: int, blocked_ids=None, c_puct: float = 0.85):
    '''TTT-Discover PUCT parent selection: Q_max (peak child reward) + linear rank prior P(s).'''
    blocked = set(blocked_ids or [])
    nodes = [n for n in (arc.get("nodes") or []) if n.get("valid") and n["id"] not in blocked]
    isl_nodes = [n for n in nodes if n.get("island") == island_idx]
    pool = isl_nodes if isl_nodes else nodes
    if not pool:
        return None
    pool.sort(key=lambda x: float(x.get("score", 0.0)), reverse=True)
    m = len(pool)
    scores = [float(n.get("score", 0.0)) for n in pool]
    delta_r = max(1.0, max(scores) - min(scores))
    total_exp = sum(int(n.get("puct_visits", 0)) for n in pool)

    best_node, best_val = pool[0], -1e18
    for rank, n in enumerate(pool):
        q_max = float(n.get("q_max", n.get("score", 0.0)))
        prior = (2.0 * (m - rank)) / (m * (m + 1.0))
        vis = int(n.get("puct_visits", 0))
        puct = q_max + c_puct * delta_r * prior * (math.sqrt(1.0 + total_exp) / (1.0 + vis))
        if puct > best_val:
            best_val = puct
            best_node = n
    return best_node


def _backprop_puct(arc: dict, parent_id: str, child_score: float, valid: bool):
    if not parent_id:
        return
    by_id = {n["id"]: n for n in (arc.get("nodes") or [])}
    cur = by_id.get(parent_id)
    while cur is not None:
        cur["puct_visits"] = int(cur.get("puct_visits", 0)) + 1
        if valid:
            cur["q_max"] = max(float(cur.get("q_max", cur.get("score", 0.0))), float(child_score))
        pid = cur.get("parent_id")
        cur = by_id.get(pid) if pid else None


def _select_migrant(arc: dict, island_idx: int):
    other = [n for n in (arc.get("nodes") or []) if n.get("valid") and n.get("island") != island_idx]
    if not other:
        return None
    other.sort(key=lambda x: float(x.get("score", 0.0)), reverse=True)
    return other[0]


def _island_stagnating(arc: dict, island_idx: int, window: int = 2) -> bool:
    isl = [n for n in (arc.get("nodes") or []) if n.get("island") == island_idx]
    if len(isl) < window + 1:
        return False
    best_before = max((float(n.get("score", 0.0)) for n in isl[:-window] if n.get("valid")), default=0.0)
    best_recent = max((float(n.get("score", 0.0)) for n in isl[-window:] if n.get("valid")), default=0.0)
    return best_recent <= best_before * 1.001


def _update_global_best(arc: dict, node: dict) -> bool:
    if not node.get("valid"):
        return False
    sc = float(node.get("score", 0.0))
    cur = arc.get("best")
    if cur is None or sc > float(cur.get("score", -1e18)):
        ext = _ext_for_lang(arc["language"])
        best_file = _run_dir(arc["run_id"]) / f"BEST{ext}"
        shutil.copy2(node["src_path"], best_file)
        arc["best"] = {
            "id": node["id"], "island": node["island"], "generation": node["generation"],
            "score": sc, "best_file": str(best_file), "src_path": node["src_path"],
            "diagnostics": node.get("diagnostics", ""),
        }
        return True
    return False


def init_run(run_id: str, task: str, eval_cmd: str, language: str = "cpp", fast_eval_cmd: str = "", workdir: str = "", islands=None, seed_code: str = "") -> dict:
    rid = _safe_id(run_id)
    rdir = _run_dir(rid)
    isl_defs = islands if (isinstance(islands, list) and islands) else list(DEFAULT_ISLANDS)
    arc = {
        "version": 7, "run_id": rid, "created_at": _utc_now(), "updated_at": _utc_now(),
        "task": task.strip(), "language": language.strip().lower(),
        "eval_cmd": eval_cmd.strip(), "fast_eval_cmd": (fast_eval_cmd or "").strip(),
        "workdir": (workdir or os.getcwd()).strip(), "generation": 0,
        "islands": isl_defs, "nodes": [], "reflections": [], "best": None,
    }
    if seed_code and seed_code.strip():
        res = compile_and_evaluate(seed_code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], rdir, "gen0_seed")
        node = {
            "id": "gen0_seed", "island": 0, "parent_id": None, "generation": 0,
            "strategy": "seed_baseline", "score": float(res.get("score", 0.0)), "q_max": float(res.get("score", 0.0)),
            "puct_visits": 0, "valid": bool(res.get("valid", False)),
            "metrics": {k: v for k, v in res.items() if k not in ("src_path", "diagnostics")},
            "diagnostics": str(res.get("diagnostics", ""))[:1200], "src_path": res.get("src_path", ""),
            "created_at": _utc_now(),
        }
        arc["nodes"].append(node)
        _update_global_best(arc, node)
    _scratchpad_path(rid).write_text(f"# SHINKA-APEX Meta-Scratchpad: {rid}\n\nSeed score: {arc['best']['score'] if arc.get('best') else 0.0}\n", encoding="utf-8")
    save_archive(arc)
    return arc


def _trim(s: str, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[:n] + "\n/* ... trimmed ... */"


def step_evolution(run_id: str, generations: int = 1, scout_mode: str = "auto", commander_mode: str = "auto", eval_timeout: int = 180) -> dict:
    arc = load_archive(run_id)
    if not arc:
        raise ValueError(f"Evolution run '{run_id}' not found in {EVO_ROOT}")
    rdir = _run_dir(arc["run_id"])
    s_mode = _resolve_mode(scout_mode, "scout")
    c_mode = _resolve_mode(commander_mode, "commander")
    n_islands = len(arc["islands"])
    gen_summaries = []

    for _ in range(max(1, int(generations))):
        arc["generation"] = int(arc.get("generation", 0)) + 1
        gen = arc["generation"]
        t_gen = time.time()

        scratchpad = _scratchpad_path(arc["run_id"]).read_text(encoding="utf-8", errors="replace") if _scratchpad_path(arc["run_id"]).is_file() else ""
        best_global = arc.get("best")
        global_str = f"{best_global['score']:.1f} (node {best_global['id']}, island {best_global['island']})" if best_global else "none yet"

        # Pre-select PUCT parents with cross-island diversity
        chosen_parents = []
        blocked = set()
        for isl_idx in range(n_islands):
            p = select_puct_parent(arc, isl_idx, blocked_ids=blocked if len(arc["nodes"]) > n_islands else None)
            chosen_parents.append(p)
            if p:
                blocked.add(p["id"])

        def _evolve_island(isl_idx: int) -> dict:
            isl = arc["islands"][isl_idx]
            parent = chosen_parents[isl_idx]
            migrant = _select_migrant(arc, isl_idx) if gen >= 2 else None
            stagnating = _island_stagnating(arc, isl_idx)
            use_mode = c_mode if (stagnating or gen % 2 == 0) else s_mode
            slot_off = (gen * 2 + isl_idx) % 8

            parent_code = ""
            if parent and parent.get("src_path") and Path(parent["src_path"]).is_file():
                parent_code = Path(parent["src_path"]).read_text(encoding="utf-8", errors="replace")

            use_diff = bool(parent_code) and (not stagnating) and (len(parent_code) >= 2500)
            migrant_block = ""
            if migrant and migrant.get("src_path") and Path(migrant["src_path"]).is_file() and (not parent or migrant["id"] != parent["id"]):
                m_code = Path(migrant["src_path"]).read_text(encoding="utf-8", errors="replace")
                migrant_block = (
                    f"\n=== ELITE MIGRANT FROM ISLAND {migrant['island']} (score={migrant['score']:.1f}) ===\n"
                    f"```{arc['language']}\n{_trim(m_code, 5500)}\n```\n"
                )

            edit_format_inst = (
                "EDIT FORMAT (PREFERRED — SURGICAL DIFF): Output 1 to 4 exact `<<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE` blocks "
                "against the parent code so all existing working phases/validators stay intact. (Or output a full ```"
                + arc["language"] + " block only if changing >50% of the file.)"
                if use_diff
                else f"OUTPUT FORMAT: 3-line plan + ONE complete, self-contained, immediately compilable ```{arc['language']} ... ``` block."
            )

            directive = (
                "STAGNATION PIVOT: Incremental parameter tweaks plateaued. Introduce a genuine algorithmic upgrade "
                "(e.g., richer SA neighborhood move, finer coordinate refinement, better initializer, or faster O(1) data structure)."
                if stagnating
                else "Engineer ONE high-leverage algorithmic or speed improvement that measurably beats the parent score while preserving strict validity and <1.9s max runtime."
            )

            prompt = (
                f"=== SHINKA-APEX V7.0 | GEN {gen} | ISLAND {isl_idx}: {isl['name']} ===\n"
                f"LANG: {arc['language']} | GLOBAL BEST: {global_str}\n\n"
                f"PROBLEM:\n{_trim(arc['task'], 2200)}\n\n"
                f"ISLAND MANDATE:\n{isl['strategy']}\n\n"
                f"DIRECTIVE:\n{directive}\n\n"
                f"ONLINE META-SCRATCHPAD (CUMULATIVE DISCOVERIES):\n{_trim(scratchpad, 2400)}\n\n"
                + (
                    f"PARENT (id={parent['id']}, score={parent['score']:.1f}, metrics={parent.get('metrics')}):\n"
                    f"DIAGNOSTICS: {parent.get('diagnostics', '')}\n"
                    f"```{arc['language']}\n{_trim(parent_code, 26000)}\n```\n"
                    if parent_code else "NO PARENT YET — build a complete high-scoring solver.\n"
                )
                + migrant_block + "\n" + edit_format_inst
            )

            raw = _call_llm(prompt, mode=use_mode, max_models=1, system_prompt=ENGINEER_SYS_PROMPT, timeout=210, slot_offset=slot_off)
            edit_kind = "diff"
            code, n_diff = apply_search_replace_diffs(parent_code, raw)
            if not code:
                edit_kind = "full"
                code = _extract_code_block(raw, arc["language"])
            cid = f"g{gen:02d}_i{isl_idx}"
            if not code:
                return {
                    "id": cid, "island": isl_idx, "parent_id": parent["id"] if parent else None,
                    "generation": gen, "strategy": f"{isl['name']}(no_code)", "score": 0.0, "q_max": 0.0,
                    "puct_visits": 0, "valid": False, "metrics": {}, "diagnostics": f"NO_CODE: {raw[:300]}",
                    "src_path": "", "mode_used": use_mode, "created_at": _utc_now(),
                }

            # Novelty check (ShinkaEvolve)
            sim = max_archive_similarity(code, arc)
            if sim >= 0.996 and parent_code:
                return {
                    "id": cid, "island": isl_idx, "parent_id": parent["id"] if parent else None,
                    "generation": gen, "strategy": f"{isl['name']}(dup_rejected)", "score": 0.0, "q_max": 0.0,
                    "puct_visits": 0, "valid": False, "metrics": {"similarity": sim},
                    "diagnostics": f"NOVELTY_REJECTED (similarity={sim} to existing archive node)",
                    "src_path": "", "mode_used": use_mode, "created_at": _utc_now(),
                }

            res = compile_and_evaluate(code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], rdir, cid, timeout=eval_timeout)

            # Sakana Self-Refine 1-shot automatic repair on compile / validity / TLE error
            repaired = False
            if not res.get("valid"):
                rep_prompt = (
                    f"Your mutated {arc['language']} solver failed verification:\n{res.get('diagnostics', '')[:1000]}\n\n"
                    f"Fix the bug cleanly (keep the algorithmic upgrade!) using `<<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE` blocks "
                    f"or a full ```{arc['language']} block:\n```{arc['language']}\n{_trim(code, 22000)}\n```"
                )
                rep_raw = _call_llm(rep_prompt, mode=c_mode, max_models=1, system_prompt=REPAIR_SYS_PROMPT, timeout=160, slot_offset=(slot_off + 1) % 8)
                code2, _ = apply_search_replace_diffs(code, rep_raw)
                if not code2:
                    code2 = _extract_code_block(rep_raw, arc["language"])
                if code2 and code2 != code:
                    res2 = compile_and_evaluate(code2, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], rdir, f"{cid}_fix", timeout=eval_timeout)
                    if res2.get("valid") or res2.get("score", 0) > res.get("score", 0):
                        res = res2
                        repaired = True

            sc = float(res.get("score", 0.0))
            return {
                "id": cid, "island": isl_idx, "parent_id": parent["id"] if parent else None,
                "migrant_id": migrant["id"] if migrant else None, "generation": gen,
                "strategy": f"{isl['name']}[{edit_kind}{'+fix' if repaired else ''}{'|pivot' if stagnating else ''}]",
                "score": sc, "q_max": sc, "puct_visits": 0, "valid": bool(res.get("valid", False)),
                "metrics": {**{k: v for k, v in res.items() if k not in ("src_path", "diagnostics")}, "novelty": round(1.0 - sim, 3)},
                "diagnostics": str(res.get("diagnostics", ""))[:1200], "src_path": res.get("src_path", ""),
                "mode_used": use_mode, "created_at": _utc_now(),
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, n_islands)) as ex:
            new_nodes = list(ex.map(_evolve_island, range(n_islands)))

        new_best_flag = False
        for nd in new_nodes:
            arc["nodes"].append(nd)
            _backprop_puct(arc, nd.get("parent_id"), nd["score"], nd["valid"])
            if _update_global_best(arc, nd):
                new_best_flag = True

        # Selective Online Meta-Scratchpad Update
        need_reflect = new_best_flag or any(not n.get("valid") for n in new_nodes) or any(_island_stagnating(arc, i) for i in range(n_islands)) or (gen == 1)
        refl_clean = "(skipped selective reflection)"
        if need_reflect:
            by_id = {n["id"]: n for n in arc["nodes"]}
            dlines = [
                f"- {nd['id']} ({nd['strategy']}): parent={(by_id[nd['parent_id']]['score'] if nd.get('parent_id') in by_id else 0.0):.1f} -> "
                f"child={nd['score']:.1f} valid={nd['valid']} | {nd.get('diagnostics','')[:180]}"
                for nd in new_nodes
            ]
            r_prompt = (
                f"Update the Meta-Scratchpad for Gen {gen} (Global Best: {arc['best']['score'] if arc.get('best') else 0.0:.1f}).\n"
                f"PREVIOUS SCRATCHPAD:\n{_trim(scratchpad, 1500)}\n\n"
                f"GEN {gen} RESULTS:\n" + "\n".join(dlines) + "\n\n"
                "Output a concise updated Markdown scratchpad (<= 180 words) with: WHAT_GAINED_SCORE, WHAT_FAILED, NEXT_HIGHEST_LEVERAGE_MOVES."
            )
            r_raw = _call_llm(r_prompt, mode=c_mode, max_models=1, system_prompt=REFLECTOR_SYS_PROMPT, timeout=90)
            refl_clean = "\n".join(ln for ln in r_raw.splitlines() if not ln.startswith("Red-Team completed") and not ln.startswith("### ")).strip()[:1400]
            if refl_clean and not refl_clean.startswith("[ERROR]"):
                _scratchpad_path(arc["run_id"]).write_text(f"# SHINKA-APEX Meta-Scratchpad (Gen {gen}, Best={arc['best']['score'] if arc.get('best') else 0.0:.1f})\n\n{refl_clean}\n", encoding="utf-8")
                arc.setdefault("reflections", []).append(f"Gen {gen}: {refl_clean[:260]}")

        save_archive(arc)
        gen_summaries.append({
            "generation": gen, "elapsed_sec": round(time.time() - t_gen, 1),
            "new_global_best": new_best_flag, "best_score": arc["best"]["score"] if arc.get("best") else 0.0,
            "nodes": [{"id": n["id"], "island": n["island"], "score": n["score"], "valid": n["valid"], "diag": n["diagnostics"][:120]} for n in new_nodes],
            "reflection": refl_clean[:280],
        })

    return {"run_id": arc["run_id"], "best": arc.get("best"), "generations": gen_summaries}


def crossover_elites(run_id: str, node_a: str = "", node_b: str = "", mode: str = "auto", eval_timeout: int = 180) -> dict:
    arc = load_archive(run_id)
    if not arc:
        raise ValueError(f"Evolution run '{run_id}' not found")
    valid = [n for n in arc.get("nodes", []) if n.get("valid") and n.get("src_path") and Path(n["src_path"]).is_file()]
    if len(valid) < 2:
        raise ValueError("Need at least 2 valid evaluated candidates for crossover")
    by_id = {n["id"]: n for n in valid}
    if node_a in by_id and node_b in by_id:
        pa, pb = by_id[node_a], by_id[node_b]
    else:
        best_by_isl = {}
        for n in valid:
            if n["island"] not in best_by_isl or n["score"] > best_by_isl[n["island"]]["score"]:
                best_by_isl[n["island"]] = n
        ranked = sorted(best_by_isl.values(), key=lambda x: x["score"], reverse=True)
        pa, pb = (ranked[0], ranked[1]) if len(ranked) >= 2 else sorted(valid, key=lambda x: x["score"], reverse=True)[:2]

    code_a = Path(pa["src_path"]).read_text(encoding="utf-8", errors="replace")
    code_b = Path(pb["src_path"]).read_text(encoding="utf-8", errors="replace")
    cmd_mode = _resolve_mode(mode, "commander")
    prompt = (
        f"=== SHINKA-APEX CROSS-ISLAND HYBRID CROSSOVER ({arc['language']}) ===\n"
        f"TASK:\n{_trim(arc['task'], 1800)}\n\n"
        f"ELITE A (id={pa['id']}, score={pa['score']:.1f}, diag={pa.get('diagnostics','')[:220]}):\n```{arc['language']}\n{_trim(code_a, 14000)}\n```\n\n"
        f"ELITE B (id={pb['id']}, score={pb['score']:.1f}, diag={pb.get('diagnostics','')[:220]}):\n```{arc['language']}\n{_trim(code_b, 14000)}\n```\n\n"
        f"Fuse the strongest algorithmic upgrades of BOTH Elite A and Elite B into ONE clean hybrid solver beating {max(pa['score'], pb['score']):.1f}. "
        f"Prefer surgical SEARCH/REPLACE diffs on Elite A (or ONE complete ```{arc['language']} block)."
    )
    raw = _call_llm(prompt, mode=cmd_mode, max_models=1, system_prompt=ENGINEER_SYS_PROMPT, timeout=210, slot_offset=0)
    code, _ = apply_search_replace_diffs(code_a, raw)
    if not code:
        code = _extract_code_block(raw, arc["language"])
    cid = f"xover_{len(arc['nodes']):03d}"
    if not code:
        return {"id": cid, "valid": False, "score": 0.0, "diagnostics": "NO_CODE_EXTRACTED"}
    res = compile_and_evaluate(code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], _run_dir(arc["run_id"]), cid, timeout=eval_timeout)
    node = {
        "id": cid, "island": pa["island"], "parent_id": pa["id"], "parent2_id": pb["id"],
        "generation": arc.get("generation", 0), "strategy": f"crossover({pa['id']}x{pb['id']})",
        "score": float(res.get("score", 0.0)), "q_max": float(res.get("score", 0.0)), "puct_visits": 0,
        "valid": bool(res.get("valid", False)),
        "metrics": {k: v for k, v in res.items() if k not in ("src_path", "diagnostics")},
        "diagnostics": str(res.get("diagnostics", ""))[:1200], "src_path": res.get("src_path", ""),
        "mode_used": cmd_mode, "created_at": _utc_now(),
    }
    arc["nodes"].append(node)
    _backprop_puct(arc, pa["id"], node["score"], node["valid"])
    new_best = _update_global_best(arc, node)
    save_archive(arc)
    return {"node": node, "new_global_best": new_best, "best": arc.get("best")}


def format_status(run_id: str) -> str:
    if not run_id:
        EVO_ROOT.mkdir(parents=True, exist_ok=True)
        runs = sorted(p.name for p in EVO_ROOT.iterdir() if p.is_dir() and (p / "archive.json").is_file())
        return f"Evolution runs ({len(runs)} in {EVO_ROOT}): " + (", ".join(runs) if runs else "none")
    arc = load_archive(run_id)
    if not arc:
        return f"[ERROR] Evolution run '{run_id}' not found."
    lines = [
        f"=== SHINKA-APEX V7.0 STATUS: {arc['run_id']} ({arc['language']}, gen={arc['generation']}, nodes={len(arc['nodes'])}) ===",
        f"Global Best: {arc['best']['score']:.1f} ({arc['best']['id']} -> {arc['best']['best_file']})" if arc.get("best") else "Global Best: none valid yet",
    ]
    for i, isl in enumerate(arc["islands"]):
        inodes = [n for n in arc["nodes"] if n.get("island") == i]
        ivalid = [n for n in inodes if n.get("valid")]
        top = max((n["score"] for n in ivalid), default=0.0)
        lines.append(f"  Island {i} [{isl['name']}]: best={top:.1f} ({len(ivalid)}/{len(inodes)} valid)")
    valid_top = sorted((n for n in arc["nodes"] if n.get("valid")), key=lambda x: x["score"], reverse=True)[:5]
    if valid_top:
        lines.append("Top Elites:")
        for n in valid_top:
            lines.append(f"  - {n['id']} ({n['strategy']}): score={n['score']:.1f} | {n.get('diagnostics','')[:100]}")
    return "\n".join(lines)
