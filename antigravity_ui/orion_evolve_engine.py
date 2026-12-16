#!/usr/bin/env python3
'''Orion APEX-EVOLVE Engine (V12 / Intelligence 4.0)

Unifies frontier algorithm-engineering methods:
- AlphaEvolve / OpenEvolve: Multi-island archive, LLM ensemble, 2-stage evaluation cascade, crossover
- Sakana AI ALE-Agent: Compiled C++23/Rust/Python local benchmark harness + telemetry-guided optimization
- LoongFlow (PES): Plan -> Execute -> Abductive Reflection memory + Boltzmann selection
- AgenticEvolve & EvoTreeNAD: Concurrent islands, elite migration, top-percentile family-value routing
- GPT-6.2/6.3 Astra & Fable 5.2: Plateau detection -> forced paradigm pivots + strict validity gating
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
        "name": "Grid-SA-Contour",
        "strategy": (
            "Discretize the space on adaptive multi-scale grids, select a connected high-value region via "
            "fast Simulated Annealing with incremental O(1) delta evaluation (using xorshift PRNG and the full time budget), "
            "and trace its exact non-self-intersecting orthogonal outer boundary."
        ),
    },
    {
        "name": "Cluster-Steiner-Beam",
        "strategy": (
            "Identify high-net-gain positive clusters or sub-regions, connect top regions via narrow minimum-loss "
            "Steiner/MST corridors respecting total perimeter/vertex budgets, and use beam or multi-start greedy search "
            "to trade off corridor cost vs cluster capture."
        ),
    },
    {
        "name": "Coordinate-Refinement-Hybrid",
        "strategy": (
            "Combine fast multi-start initialization with direct boundary-edge shifting, corner pushing, notch insertion/removal, "
            "vertex compression, and hole-bridging under Simulated Annealing to squeeze maximum score out of every vertex and perimeter unit."
        ),
    },
]

ENGINEER_SYS_PROMPT = (
    "You are a World-Champion Competitive Algorithm Engineer (AtCoder Heuristic / ICPC / AlphaEvolve class). "
    "Your ONLY objective is maximizing the verified benchmark score with 100% constraint validity and high execution speed. "
    "Write complete, self-contained, zero-placeholder, production-grade code that fully compiles and exploits the available time budget. "
    "Never output bug-review commentary or NO_CRITICAL_BUGS; output a concise 4-line plan followed by ONE complete runnable code block."
)

REFLECTOR_SYS_PROMPT = (
    "You are a Principal Algorithm Scientist running LoongFlow Abductive Reflection. "
    "Compare parent vs child benchmark scores, validity errors, and resource telemetry to extract crisp, causal engineering insights "
    "(WHAT_WORKED, WHAT_FAILED, NEXT_HIGH_LEVERAGE_IDEA). Be concrete and quantitative; zero fluff."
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


def load_archive(run_id: str):
    p = _archive_path(run_id)
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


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


def _call_llm(prompt: str, mode: str, max_models: int = 1, system_prompt: str = ENGINEER_SYS_PROMPT, timeout: int = 210, slot_offset: int = 0) -> str:
    if not REDTEAM_MCP.is_file():
        return f"[ERROR] Backend {REDTEAM_MCP} not found."
    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "run_redteam",
            "arguments": {"mode": mode, "max_models": max(1, min(int(max_models), 10)), "prompt": prompt},
        },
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
    return {
        "score": 0.0,
        "valid": False,
        "diagnostics": f"exit={rc} stdout={stdout[-300:]} stderr={stderr[-300:]}",
    }


def compile_and_evaluate(code: str, language: str, eval_cmd: str, fast_eval_cmd: str, workdir: str, run_dir: Path, cand_id: str, timeout: int = 180) -> dict:
    ext = _ext_for_lang(language)
    src_path = run_dir / "candidates" / f"{cand_id}{ext}"
    src_path.write_text(code + "\n", encoding="utf-8")
    bin_path = src_path

    # 1. Compile step for C++ / Rust / Python syntax check
    lang = str(language or "cpp").strip().lower()
    if lang in ("cpp", "c++", "cxx", "cc", "cpp23"):
        bin_path = run_dir / "candidates" / f"{cand_id}.bin"
        gpp = shutil.which("g++") or shutil.which("clang++")
        if not gpp:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": "No g++/clang++ compiler found"}
        comp = subprocess.run([gpp, "-O3", "-std=gnu++23", "-pipe", str(src_path), "-o", str(bin_path)], capture_output=True, text=True, timeout=45)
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

    # 2. Stage-1 Fast Cascade Screen
    if fast_eval_cmd:
        fast = _run_eval(fast_eval_cmd, min(timeout, 60))
        if not fast.get("valid"):
            fast["src_path"] = str(src_path)
            fast["stage"] = "fast_rejected"
            return fast

    # 3. Stage-2 Full Benchmark Evaluation
    full = _run_eval(eval_cmd, timeout)
    full["src_path"] = str(src_path)
    full["stage"] = "full"
    return full


def _compute_family_values(nodes: list, island_idx: int, top_pct: float = 0.35) -> dict:
    '''EvoTreeNAD top-percentile family value over descendant subtrees.'''
    isl_nodes = [n for n in nodes if n.get("island") == island_idx and n.get("valid")]
    if not isl_nodes:
        return {}
    children = {n["id"]: [] for n in isl_nodes}
    by_id = {n["id"]: n for n in isl_nodes}
    for n in isl_nodes:
        pid = n.get("parent_id")
        if pid in children:
            children[pid].append(n["id"])

    memo = {}
    def descendants(nid):
        if nid in memo:
            return memo[nid]
        vals = [float(by_id[nid].get("score", 0.0))]
        for ch in children.get(nid, []):
            vals.extend(descendants(ch))
        memo[nid] = vals
        return vals

    fval = {}
    for nid in by_id:
        vals = sorted(descendants(nid), reverse=True)
        k = max(1, int(math.ceil(len(vals) * top_pct)))
        fval[nid] = sum(vals[:k]) / k
    return fval


def _select_parent(arc: dict, island_idx: int):
    '''Boltzmann sampling over EvoTreeNAD family values (LoongFlow + EvoTreeNAD).'''
    nodes = arc.get("nodes") or []
    fvals = _compute_family_values(nodes, island_idx)
    if not fvals:
        valid_any = [n for n in nodes if n.get("valid")]
        return max(valid_any, key=lambda x: float(x.get("score", 0.0))) if valid_any else None
    ids = list(fvals.keys())
    vals = [fvals[i] for i in ids]
    vmin, vmax = min(vals), max(vals)
    span = max(1e-9, vmax - vmin)
    temp = 0.28
    weights = [math.exp(((v - vmax) / span) / temp) for v in vals]
    chosen_id = random.choices(ids, weights=weights, k=1)[0]
    return next(n for n in nodes if n["id"] == chosen_id)


def _select_migrant(arc: dict, island_idx: int):
    '''AgenticEvolve cross-island elite migration.'''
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
    return best_recent <= best_before * 1.002


def _update_global_best(arc: dict, node: dict):
    if not node.get("valid"):
        return False
    sc = float(node.get("score", 0.0))
    cur = arc.get("best")
    if cur is None or sc > float(cur.get("score", -1e18)):
        ext = _ext_for_lang(arc["language"])
        best_file = _run_dir(arc["run_id"]) / f"BEST{ext}"
        shutil.copy2(node["src_path"], best_file)
        arc["best"] = {
            "id": node["id"],
            "island": node["island"],
            "generation": node["generation"],
            "score": sc,
            "best_file": str(best_file),
            "src_path": node["src_path"],
            "diagnostics": node.get("diagnostics", ""),
        }
        return True
    return False


def init_run(run_id: str, task: str, eval_cmd: str, language: str = "cpp", fast_eval_cmd: str = "", workdir: str = "", islands=None, seed_code: str = "") -> dict:
    rid = _safe_id(run_id)
    rdir = _run_dir(rid)
    isl_defs = islands if (isinstance(islands, list) and islands) else list(DEFAULT_ISLANDS)
    arc = {
        "version": 4,
        "run_id": rid,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "task": task.strip(),
        "language": language.strip().lower(),
        "eval_cmd": eval_cmd.strip(),
        "fast_eval_cmd": (fast_eval_cmd or "").strip(),
        "workdir": (workdir or os.getcwd()).strip(),
        "generation": 0,
        "islands": isl_defs,
        "nodes": [],
        "reflections": [],
        "best": None,
    }
    if seed_code and seed_code.strip():
        res = compile_and_evaluate(seed_code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], rdir, "gen0_seed")
        node = {
            "id": "gen0_seed",
            "island": 0,
            "parent_id": None,
            "generation": 0,
            "strategy": "seed_baseline",
            "score": float(res.get("score", 0.0)),
            "valid": bool(res.get("valid", False)),
            "metrics": {k: v for k, v in res.items() if k not in ("src_path", "diagnostics")},
            "diagnostics": str(res.get("diagnostics", ""))[:1200],
            "src_path": res.get("src_path", ""),
            "created_at": _utc_now(),
        }
        arc["nodes"].append(node)
        _update_global_best(arc, node)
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

        reflections_txt = "\n".join(f"- {r}" for r in (arc.get("reflections") or [])[-8:]) or "None yet — this is an early generation."
        best_global = arc.get("best")
        global_str = f"{best_global['score']:.2f} (node {best_global['id']}, island {best_global['island']})" if best_global else "none yet"

        def _evolve_island(isl_idx: int) -> dict:
            isl = arc["islands"][isl_idx]
            parent = _select_parent(arc, isl_idx)
            migrant = _select_migrant(arc, isl_idx) if gen >= 2 else None
            stagnating = _island_stagnating(arc, isl_idx)
            use_mode = c_mode if (stagnating or gen % 3 == 0) else s_mode

            parent_code = ""
            if parent and parent.get("src_path") and Path(parent["src_path"]).is_file():
                parent_code = Path(parent["src_path"]).read_text(encoding="utf-8", errors="replace")

            migrant_block = ""
            if migrant and migrant.get("src_path") and Path(migrant["src_path"]).is_file() and (not parent or migrant["id"] != parent["id"]):
                m_code = Path(migrant["src_path"]).read_text(encoding="utf-8", errors="replace")
                migrant_block = (
                    f"\n=== MIGRANT ELITE FROM ISLAND {migrant['island']} (score={migrant['score']:.2f}) ===\n"
                    f"Consider borrowing or hybridizing strong algorithmic ideas from this migrant:\n"
                    f"```{arc['language']}\n{_trim(m_code, 6500)}\n```\n"
                )

            pivot_inst = (
                "STAGNATION ALERT (ASTRA PARADIGM PIVOT): Incremental tweaks have plateaued on this island. "
                "Do NOT tweak constants! Invent a structurally stronger algorithm, richer neighborhood moves (e.g., multi-scale SA, "
                "block flips, corridor bridging, exact boundary shifts, faster O(1) incremental scoring), and use ~80% of the time limit."
                if stagnating
                else "Evolve a measurably HIGHER-SCORING implementation than the parent. Exploit unused runtime/constraint headroom, "
                "upgrade the algorithm and local search neighborhoods, and preserve 100% strict constraint validity."
            )

            prompt = (
                f"=== APEX-EVOLVE GENERATION {gen} | ISLAND {isl_idx}: {isl['name']} ===\n"
                f"TARGET LANGUAGE: {arc['language']} | GLOBAL BEST SCORE SO FAR: {global_str}\n\n"
                f"PROBLEM SPECIFICATION:\n{arc['task']}\n\n"
                f"ISLAND ALGORITHMIC MANDATE:\n{isl['strategy']}\n\n"
                f"DIRECTIVE:\n{pivot_inst}\n\n"
                f"ACCUMULATED ABDUCTIVE INSIGHTS FROM PRIOR GENERATIONS:\n{reflections_txt}\n\n"
                + (
                    f"PARENT SOLUTION (id={parent['id']}, score={parent['score']:.2f}, valid={parent['valid']}):\n"
                    f"PARENT TELEMETRY & DIAGNOSTICS:\n{json.dumps(parent.get('metrics') or {}, indent=2)}\n{parent.get('diagnostics', '')}\n"
                    f"```{arc['language']}\n{_trim(parent_code, 11000)}\n```\n"
                    if parent_code
                    else "NO PARENT YET — build a strong, fast, constraint-valid initial solver exploiting the full algorithm mandate and time budget.\n"
                )
                + migrant_block
                + f"\nOUTPUT FORMAT:\n1. 4-line Plan stating the exact algorithmic upgrade and expected score gain.\n"
                + f"2. ONE complete, self-contained, immediately compilable ```{arc['language']} ... ``` code block (zero TODOs or ellipses)."
            )

            raw = _call_llm(prompt, mode=use_mode, max_models=1, system_prompt=ENGINEER_SYS_PROMPT, timeout=210, slot_offset=(gen - 1 + isl_idx) % 8)
            code = _extract_code_block(raw, arc["language"])
            cid = f"g{gen:02d}_i{isl_idx}"
            if not code:
                return {
                    "id": cid, "island": isl_idx, "parent_id": parent["id"] if parent else None,
                    "generation": gen, "strategy": f"{isl['name']}{'(pivot)' if stagnating else ''}",
                    "score": 0.0, "valid": False, "metrics": {}, "diagnostics": f"NO_CODE_EXTRACTED: {raw[:400]}",
                    "src_path": "", "mode_used": use_mode, "created_at": _utc_now(),
                }
            res = compile_and_evaluate(code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], rdir, cid, timeout=eval_timeout)
            return {
                "id": cid,
                "island": isl_idx,
                "parent_id": parent["id"] if parent else None,
                "migrant_id": migrant["id"] if migrant else None,
                "generation": gen,
                "strategy": f"{isl['name']}{'(pivot)' if stagnating else ''}",
                "score": float(res.get("score", 0.0)),
                "valid": bool(res.get("valid", False)),
                "metrics": {k: v for k, v in res.items() if k not in ("src_path", "diagnostics")},
                "diagnostics": str(res.get("diagnostics", ""))[:1200],
                "src_path": res.get("src_path", ""),
                "mode_used": use_mode,
                "created_at": _utc_now(),
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, n_islands)) as ex:
            new_nodes = list(ex.map(_evolve_island, range(n_islands)))

        new_best_flag = False
        for nd in new_nodes:
            arc["nodes"].append(nd)
            if _update_global_best(arc, nd):
                new_best_flag = True

        # ORION_V6_SELECTIVE_REFLECT: Reflect selectively on new bests, invalid outputs, or island stagnation
        need_reflect = new_best_flag or any(not n.get("valid") for n in new_nodes) or any(_island_stagnating(arc, i) for i in range(n_islands)) or (gen == 1)
        refl_clean = ""
        if need_reflect:
            by_id = {n["id"]: n for n in arc["nodes"]}
            delta_lines = []
            for nd in new_nodes:
                par = by_id.get(nd.get("parent_id"))
                ps = par["score"] if par else 0.0
                delta_lines.append(
                    f"- {nd['id']} ({nd['strategy']}): parent={ps:.1f} -> child={nd['score']:.1f} "
                    f"(valid={nd['valid']}, metrics={nd.get('metrics')}, diag={nd.get('diagnostics', '')[:220]})"
                )
            refl_prompt = (
                f"Generation {gen} results for task:\n{arc['task'][:800]}\n\n"
                + "\n".join(delta_lines)
                + "\n\nExtract 2-3 ultra-concise bullet points (<=25 words each): "
                "WHAT_WORKED, WHAT_FAILED, and NEXT_HIGHEST_LEVERAGE_UPGRADE."
            )
            refl_raw = _call_llm(refl_prompt, mode=c_mode, max_models=1, system_prompt=REFLECTOR_SYS_PROMPT, timeout=90)
            refl_clean = "\n".join(
                ln.strip() for ln in refl_raw.splitlines()
                if ln.strip() and not ln.startswith("Red-Team completed") and not ln.startswith("### ")
            )[:600]
            if refl_clean and not refl_clean.startswith("[ERROR]"):
                arc.setdefault("reflections", []).append(f"Gen {gen}: {refl_clean}")
        else:
            refl_clean = "(skipped selective reflection — steady valid climb)"

        save_archive(arc)
        gen_summaries.append({
            "generation": gen,
            "elapsed_sec": round(time.time() - t_gen, 1),
            "new_global_best": new_best_flag,
            "best_score": arc["best"]["score"] if arc.get("best") else 0.0,
            "nodes": [{"id": n["id"], "island": n["island"], "score": n["score"], "valid": n["valid"], "diag": n["diagnostics"][:120]} for n in new_nodes],
            "reflection": refl_clean[:300],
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
        # Pick top valid elites from two distinct islands if possible
        best_by_isl = {}
        for n in valid:
            isl = n["island"]
            if isl not in best_by_isl or n["score"] > best_by_isl[isl]["score"]:
                best_by_isl[isl] = n
        ranked = sorted(best_by_isl.values(), key=lambda x: x["score"], reverse=True)
        if len(ranked) >= 2:
            pa, pb = ranked[0], ranked[1]
        else:
            valid.sort(key=lambda x: x["score"], reverse=True)
            pa, pb = valid[0], valid[1]

    code_a = Path(pa["src_path"]).read_text(encoding="utf-8", errors="replace")
    code_b = Path(pb["src_path"]).read_text(encoding="utf-8", errors="replace")
    cmd_mode = _resolve_mode(mode, "commander")

    prompt = (
        f"=== APEX-EVOLVE CROSS-ISLAND HYBRID CROSSOVER ({arc['language']}) ===\n"
        f"TASK:\n{arc['task']}\n\n"
        f"ELITE A (id={pa['id']}, island={pa['island']}, score={pa['score']:.2f}, metrics={pa.get('metrics')}):\n"
        f"```{arc['language']}\n{_trim(code_a, 9000)}\n```\n\n"
        f"ELITE B (id={pb['id']}, island={pb['island']}, score={pb['score']:.2f}, metrics={pb.get('metrics')}):\n"
        f"```{arc['language']}\n{_trim(code_b, 9000)}\n```\n\n"
        "Synthesize ONE unified hybrid solver combining the highest-scoring strengths of BOTH Elite A and Elite B "
        "(e.g., A's fast initializer/data structure + B's superior Simulated Annealing / boundary refinement) "
        f"to beat BOTH {pa['score']:.2f} and {pb['score']:.2f} with 100% validity.\n"
        f"Output a 3-line fusion rationale + ONE complete compilable ```{arc['language']} ... ``` code block."
    )
    raw = _call_llm(prompt, mode=cmd_mode, max_models=1, system_prompt=ENGINEER_SYS_PROMPT, timeout=210)
    code = _extract_code_block(raw, arc["language"])
    cid = f"xover_{len(arc['nodes']):03d}"
    if not code:
        return {"id": cid, "valid": False, "score": 0.0, "diagnostics": "NO_CODE_EXTRACTED"}

    res = compile_and_evaluate(code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], _run_dir(arc["run_id"]), cid, timeout=eval_timeout)
    node = {
        "id": cid, "island": pa["island"], "parent_id": pa["id"], "parent2_id": pb["id"],
        "generation": arc.get("generation", 0), "strategy": f"crossover({pa['id']}x{pb['id']})",
        "score": float(res.get("score", 0.0)), "valid": bool(res.get("valid", False)),
        "metrics": {k: v for k, v in res.items() if k not in ("src_path", "diagnostics")},
        "diagnostics": str(res.get("diagnostics", ""))[:1200],
        "src_path": res.get("src_path", ""), "mode_used": cmd_mode, "created_at": _utc_now(),
    }
    arc["nodes"].append(node)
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
        f"=== APEX-EVOLVE STATUS: {arc['run_id']} ({arc['language']}, gen={arc['generation']}, total_nodes={len(arc['nodes'])}) ===",
        f"Global Best: {arc['best']['score']:.2f} ({arc['best']['id']} -> {arc['best']['best_file']})" if arc.get("best") else "Global Best: none valid yet",
    ]
    for i, isl in enumerate(arc["islands"]):
        inodes = [n for n in arc["nodes"] if n.get("island") == i]
        ivalid = [n for n in inodes if n.get("valid")]
        top = max((n["score"] for n in ivalid), default=0.0)
        stag = "STAGNATING->PIVOT" if _island_stagnating(arc, i) else "active"
        lines.append(f"  Island {i} [{isl['name']}]: best={top:.2f} ({len(ivalid)}/{len(inodes)} valid, {stag})")
    valid_top = sorted((n for n in arc["nodes"] if n.get("valid")), key=lambda x: x["score"], reverse=True)[:5]
    if valid_top:
        lines.append("Top Elites:")
        for n in valid_top:
            lines.append(f"  - {n['id']} (isl {n['island']}, gen {n['generation']}): score={n['score']:.2f} | {n.get('metrics')}")
    if arc.get("reflections"):
        lines.append("Recent Abductive Reflections:")
        for r in arc["reflections"][-4:]:
            lines.append(f"  * {r}")
    return "\n".join(lines)
