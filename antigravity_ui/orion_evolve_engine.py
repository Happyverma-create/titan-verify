#!/usr/bin/env python3
"""Orion V8.0 (PHOENIX-FORGE) — Epochal Forgetting + Sparse-Swarm + Big-Code Evolutionary Engine.

Core breakthroughs (benchmarked on AHC014 & complex systems, Oct-Dec 2026):
1. Epochal Forgetting (arXiv:2610.20563): Periodically wipes scratchpad, session context, and lineage
   baggage, keeping ONLY the single verified BEST file + score, then forces fresh bold structural rewrites
   (breaking the 150-line -> 30-line edit-size collapse that causes long sessions to plateau).
2. Sparse Directed Ring Visibility (arXiv:2612.10221): Islands only inspect k=1 sparse ring neighbor
   instead of global-best broadcasting, preventing herd collapse and keeping distinct lineages alive.
3. Holdout Anti-Overfitting Gate: Optional holdout_eval_cmd verifies every new Global Best on unseen cases.
4. Zero-Truncation Big-Code Slicing + 2-Shot Targeted Self-Refine Repair.
Zero AI routing or model checker changes: preserves existing backend dispatch verbatim.
"""
import concurrent.futures
import datetime
import json
import math
import os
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
        "name": "Structural-Search-Beam",
        "strategy": (
            "Explore global combinatorial search paradigms: Beam Search / Chokudai Search, multi-step lookahead, "
            "DAG/order optimization, exact min-cut/DP subproblems, and novel state evaluation heuristics."
        ),
    },
    {
        "name": "Destroy-Repair-LNS",
        "strategy": (
            "Engineer Large Neighborhood Search (destroy-and-repair), ruin-and-recreate, multi-move Simulated Annealing, "
            "and structural escape operators that jump across deep local optima rather than tweaking tiny constants."
        ),
    },
    {
        "name": "Exact-Local-Geometry",
        "strategy": (
            "Push exact micro-refinement, incremental delta evaluation, conflict-free packing, boundary/coordinate "
            "optimization, and adaptive instance-specific strategies (e.g., dense vs sparse or small-N vs large-N regimes)."
        ),
    },
    {
        "name": "Systems-Bitboard-Speed",
        "strategy": (
            "Re-architect data layouts for 5x-20x higher search throughput: flat contiguous arrays, bitsets/bitboards, "
            "O(1) undo stacks, cache-aligned structs, and full time-budget utilization with zero TLE."
        ),
    },
]

ENGINEER_SYS_PROMPT = (
    "You are a Grandmaster Systems & Algorithm Architect targeting #1 on AtCoder Heuristic Contests / ALE-Bench and complex systems benchmarks. "
    "Maximize the verified benchmark score with strict constraint validity and zero TLE. "
    "When asked for a BOLD STRUCTURAL REWRITE, introduce a genuine architectural or algorithmic leap (not tiny constant tweaks). "
    "When refining a working solver, prefer surgical SEARCH/REPLACE blocks so working components stay intact."
)

REPAIR_SYS_PROMPT = (
    "You are a C++23/Rust/Python Systems Debugging Specialist running multi-round Self-Refine repair. "
    "Fix the exact compiler error, segfault, TLE, or constraint/test failure WITHOUT reverting the new algorithmic upgrade. "
    "Output surgical SEARCH/REPLACE blocks or ONE complete compilable code block."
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
    (d / "epochs").mkdir(exist_ok=True)
    return d


def _archive_path(run_id: str) -> Path:
    return _run_dir(run_id) / "archive.json"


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
    if l in ("zig",):
        return ".zig"
    return ".py"


def _extract_code_block(text: str, lang: str) -> str:
    l = str(lang or "cpp").strip().lower()
    tags = ["cpp", "c\\+\\+", "cxx", "cc"] if l in ("cpp", "c++", "cxx", "cc", "cpp23") else ["rust", "rs"] if l in ("rust", "rs") else ["zig"] if l == "zig" else ["python", "py"]
    pat = r"```(?:" + "|".join(tags) + r")\s*\n([\s\S]*?)```"
    blocks = re.findall(pat, str(text or ""), re.IGNORECASE)
    if not blocks:
        blocks = re.findall(r"```[a-zA-Z0-9_+#-]*\s*\n([\s\S]*?)```", str(text or ""))
    if not blocks:
        return ""
    blocks.sort(key=len, reverse=True)
    return blocks[0].strip()


def apply_search_replace_diffs(parent_code: str, llm_output: str) -> tuple:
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


def _format_big_code(code: str, max_chars: int = 90000) -> str:
    """Zero-truncation up to 90KB; above 90KB preserve full symbol outline + head/tail safely."""
    s = str(code or "")
    if len(s) <= max_chars:
        return s
    lines = s.splitlines()
    outline = [f"// L{i}: {ln.strip()}" for i, ln in enumerate(lines, 1) if re.match(r"^(?:struct|class|def|fn|static|void|int|double|bool|vector|template)\b", ln.strip())]
    head = s[: max_chars // 2]
    tail = s[-(max_chars // 2) :]
    return head + "\n\n/* === FULL SYMBOL OUTLINE (MIDDLE OMITTED FOR SIZE) ===\n" + "\n".join(outline[:120]) + "\n*/\n\n" + tail


def _call_llm(prompt: str, mode: str, max_models: int = 1, system_prompt: str = ENGINEER_SYS_PROMPT, timeout: int = 210, slot_offset: int = 0) -> str:
    if not REDTEAM_MCP.is_file():
        return f"[ERROR] Backend {REDTEAM_MCP} not found."
    payload = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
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
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"COMPILE_ERROR:\n{comp.stderr[-1500:]}"}
    elif lang in ("rust", "rs"):
        bin_path = run_dir / "candidates" / f"{cand_id}.bin"
        comp = subprocess.run(["rustc", "-O", str(src_path), "-o", str(bin_path)], capture_output=True, text=True, timeout=60)
        if comp.returncode != 0:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"COMPILE_ERROR:\n{comp.stderr[-1500:]}"}
    elif lang == "zig":
        bin_path = run_dir / "candidates" / f"{cand_id}.bin"
        comp = subprocess.run(["zig", "build-exe", "-OReleaseFast", str(src_path), f"-femit-bin={bin_path}"], capture_output=True, text=True, timeout=60)
        if comp.returncode != 0:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"COMPILE_ERROR:\n{comp.stderr[-1500:]}"}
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
            fast["bin_path"] = str(bin_path)
            fast["stage"] = "fast_rejected"
            return fast

    full = _run_eval(eval_cmd, timeout)
    full["src_path"] = str(src_path)
    full["bin_path"] = str(bin_path)
    full["stage"] = "full"
    return full


def select_puct_parent(arc: dict, island_idx: int, blocked_ids=None, c_puct: float = 0.85):
    """PUCT parent selection within the current epoch's island lineage (Q_max + rank prior)."""
    cur_epoch = int(arc.get("epoch", 0))
    blocked = set(blocked_ids or [])
    ep_nodes = [n for n in (arc.get("nodes") or []) if n.get("valid") and int(n.get("epoch", 0)) == cur_epoch and n["id"] not in blocked]
    isl_nodes = [n for n in ep_nodes if n.get("island") == island_idx]
    pool = isl_nodes if isl_nodes else ep_nodes
    if not pool:
        # Fallback to epoch seed / global best only
        all_valid = [n for n in (arc.get("nodes") or []) if n.get("valid")]
        if not all_valid:
            return None
        all_valid.sort(key=lambda x: float(x.get("score", 0.0)), reverse=True)
        return all_valid[0]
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


def select_sparse_peer(arc: dict, island_idx: int):
    """Sparse Directed Ring Visibility (arXiv:2612.10221): each island sees ONLY 1 ring neighbor, NOT global best."""
    n_isl = len(arc.get("islands") or [])
    if n_isl < 2:
        return None
    cur_epoch = int(arc.get("epoch", 0))
    step = 1 + (cur_epoch % max(1, n_isl - 1))
    peer_isl = (island_idx - step) % n_isl
    peer_nodes = [
        n for n in (arc.get("nodes") or [])
        if n.get("valid") and n.get("island") == peer_isl and int(n.get("epoch", 0)) == cur_epoch
    ]
    if not peer_nodes:
        return None
    peer_nodes.sort(key=lambda x: float(x.get("score", 0.0)), reverse=True)
    return peer_nodes[0]


def forget_epoch(run_id: str, reason: str = "scheduled_forget") -> dict:
    """Epochal Forgetting (arXiv:2610.20563): Snapshot old epoch, wipe history & scratchpad,
    retain ONLY the single verified BEST file + score, and start a fresh epoch with empty context.
    """
    arc = load_archive(run_id)
    if not arc:
        raise ValueError(f"Evolution run '{run_id}' not found")
    rdir = _run_dir(arc["run_id"])
    old_ep = int(arc.get("epoch", 0))
    snap_dir = rdir / "epochs" / f"epoch_{old_ep:02d}"
    snap_dir.mkdir(parents=True, exist_ok=True)
    (snap_dir / "archive_snapshot.json").write_text(json.dumps(arc, indent=2) + "\n", encoding="utf-8")

    best = arc.get("best")
    new_ep = old_ep + 1
    arc["epoch"] = new_ep
    arc["epoch_gen"] = 0
    arc["reflections"] = []  # Wipe all stale reasoning / anchoring text!
    arc.setdefault("forget_log", []).append({
        "from_epoch": old_ep, "to_epoch": new_ep, "reason": reason,
        "carried_best_score": best["score"] if best else 0.0,
        "carried_best_id": best["id"] if best else None,
        "at": _utc_now(),
    })

    # Seed the fresh epoch with ONLY the single carried BEST file (clean slate)
    new_nodes = []
    if best and best.get("best_file") and Path(best["best_file"]).is_file():
        ext = _ext_for_lang(arc["language"])
        seed_copy = rdir / "candidates" / f"ep{new_ep:02d}_clean_seed{ext}"
        shutil.copy2(best["best_file"], seed_copy)
        new_nodes.append({
            "id": f"ep{new_ep:02d}_clean_seed", "island": -1, "parent_id": None,
            "generation": arc.get("generation", 0), "epoch": new_ep,
            "strategy": "phoenix_clean_seed", "score": float(best["score"]),
            "q_max": float(best["score"]), "puct_visits": 0, "valid": True,
            "metrics": {}, "diagnostics": best.get("diagnostics", ""),
            "src_path": str(seed_copy), "created_at": _utc_now(),
        })
    arc["nodes"] = new_nodes
    save_archive(arc)
    return {"run_id": arc["run_id"], "new_epoch": new_ep, "carried_score": best["score"] if best else 0.0, "snapshot": str(snap_dir)}


def _update_global_best(arc: dict, node: dict) -> bool:
    if not node.get("valid"):
        return False
    sc = float(node.get("score", 0.0))
    cur = arc.get("best")
    if cur is not None and sc <= float(cur.get("score", -1e18)):
        return False

    # Optional Anti-Overfitting Holdout Gate
    holdout_cmd = str(arc.get("holdout_eval_cmd") or "").strip()
    if holdout_cmd and node.get("src_path"):
        bin_p = node.get("bin_path") or node["src_path"]
        cmd = holdout_cmd.replace("{bin}", str(bin_p)).replace("{src}", str(node["src_path"]))
        try:
            p = subprocess.run(cmd, shell=True, cwd=arc.get("workdir") or str(_run_dir(arc["run_id"])), capture_output=True, text=True, timeout=180)
            hres = _parse_eval_output(p.stdout, p.stderr, p.returncode)
            node["holdout_score"] = float(hres.get("score", 0.0))
            node["holdout_valid"] = bool(hres.get("valid", False))
            if not node["holdout_valid"]:
                node["diagnostics"] = (node.get("diagnostics", "") + f" | HOLDOUT_REJECTED: {hres.get('diagnostics','')[:180]}")[:1200]
                return False
            if cur and cur.get("holdout_score") and node["holdout_score"] < float(cur["holdout_score"]) * 0.995:
                node["diagnostics"] = (node.get("diagnostics", "") + f" | HOLDOUT_OVERFIT_GUARD({node['holdout_score']:.1f}<{cur['holdout_score']:.1f})")[:1200]
                return False
        except Exception:
            return False

    ext = _ext_for_lang(arc["language"])
    best_file = _run_dir(arc["run_id"]) / f"BEST{ext}"
    shutil.copy2(node["src_path"], best_file)
    arc["best"] = {
        "id": node["id"], "island": node["island"], "generation": node["generation"],
        "epoch": int(arc.get("epoch", 0)), "score": sc,
        "holdout_score": node.get("holdout_score"),
        "best_file": str(best_file), "src_path": node["src_path"],
        "diagnostics": node.get("diagnostics", ""),
    }
    return True


def init_run(run_id: str, task: str, eval_cmd: str, language: str = "cpp", fast_eval_cmd: str = "", holdout_eval_cmd: str = "", workdir: str = "", islands=None, seed_code: str = "") -> dict:
    rid = _safe_id(run_id)
    rdir = _run_dir(rid)
    isl_defs = islands if (isinstance(islands, list) and islands) else list(DEFAULT_ISLANDS)
    arc = {
        "version": 8, "run_id": rid, "created_at": _utc_now(), "updated_at": _utc_now(),
        "task": task.strip(), "language": language.strip().lower(),
        "eval_cmd": eval_cmd.strip(), "fast_eval_cmd": (fast_eval_cmd or "").strip(),
        "holdout_eval_cmd": (holdout_eval_cmd or "").strip(),
        "workdir": (workdir or os.getcwd()).strip(),
        "generation": 0, "epoch": 0, "epoch_gen": 0, "stagnant_gens": 0,
        "islands": isl_defs, "nodes": [], "reflections": [], "forget_log": [], "best": None,
    }
    if seed_code and seed_code.strip():
        res = compile_and_evaluate(seed_code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], rdir, "gen0_seed")
        node = {
            "id": "gen0_seed", "island": 0, "parent_id": None, "generation": 0, "epoch": 0,
            "strategy": "seed_baseline", "score": float(res.get("score", 0.0)), "q_max": float(res.get("score", 0.0)),
            "puct_visits": 0, "valid": bool(res.get("valid", False)),
            "metrics": {k: v for k, v in res.items() if k not in ("src_path", "bin_path", "diagnostics")},
            "diagnostics": str(res.get("diagnostics", ""))[:1200], "src_path": res.get("src_path", ""),
            "bin_path": res.get("bin_path", ""), "created_at": _utc_now(),
        }
        arc["nodes"].append(node)
        _update_global_best(arc, node)
    save_archive(arc)
    return arc


def step_evolution(run_id: str, generations: int = 1, scout_mode: str = "auto", commander_mode: str = "auto", eval_timeout: int = 180, forget_every: int = 3) -> dict:
    arc = load_archive(run_id)
    if not arc:
        raise ValueError(f"Evolution run '{run_id}' not found in {EVO_ROOT}")
    rdir = _run_dir(arc["run_id"])
    s_mode = _resolve_mode(scout_mode, "scout")
    c_mode = _resolve_mode(commander_mode, "commander")
    n_islands = len(arc["islands"])
    gen_summaries = []

    for _ in range(max(1, int(generations))):
        # Automatic Epochal Forgetting on schedule or 2-gen plateau (arXiv:2610.20563)
        ep_gen = int(arc.get("epoch_gen", 0))
        stag = int(arc.get("stagnant_gens", 0))
        forgot_this_step = False
        if arc.get("best") and ((forget_every > 0 and ep_gen >= forget_every) or stag >= 2):
            reason = "plateau_auto_forget" if stag >= 2 else f"epoch_schedule({forget_every})"
            forget_epoch(arc["run_id"], reason=reason)
            arc = load_archive(arc["run_id"])
            arc["stagnant_gens"] = 0
            forgot_this_step = True

        arc["generation"] = int(arc.get("generation", 0)) + 1
        arc["epoch_gen"] = int(arc.get("epoch_gen", 0)) + 1
        gen = arc["generation"]
        ep = int(arc.get("epoch", 0))
        ep_gen = arc["epoch_gen"]
        t_gen = time.time()

        # Gen 1 of any new epoch is BOLD STRUCTURAL REWRITE mode (bans small constant tweaks!)
        bold_epoch_start = (ep_gen == 1 and ep > 0) or (gen == 1 and not arc.get("best"))
        chosen_parents = []
        blocked = set()
        for isl_idx in range(n_islands):
            p = select_puct_parent(arc, isl_idx, blocked_ids=blocked if len(arc["nodes"]) > n_islands else None)
            chosen_parents.append(p)
            if p and len(arc["nodes"]) > n_islands:
                blocked.add(p["id"])

        def _evolve_island(isl_idx: int) -> dict:
            isl = arc["islands"][isl_idx]
            parent = chosen_parents[isl_idx]
            # Sparse k=1 ring peer ONLY (never global broadcast)
            peer = select_sparse_peer(arc, isl_idx) if ep_gen >= 2 else None
            use_mode = c_mode if (bold_epoch_start or ep_gen % 2 == 1) else s_mode
            slot_off = (gen * 3 + ep * 2 + isl_idx) % 8

            parent_code = ""
            if parent and parent.get("src_path") and Path(parent["src_path"]).is_file():
                parent_code = Path(parent["src_path"]).read_text(encoding="utf-8", errors="replace")

            use_diff = bool(parent_code) and (not bold_epoch_start) and (len(parent_code) >= 2500)
            peer_block = ""
            if peer and peer.get("src_path") and Path(peer["src_path"]).is_file() and (not parent or peer["id"] != parent["id"]):
                p_code = Path(peer["src_path"]).read_text(encoding="utf-8", errors="replace")
                peer_block = (
                    f"\n=== SPARSE RING PEER (ISLAND {peer['island']}, score={peer['score']:.1f}) ===\n"
                    f"Inspect ONLY for complementary algorithmic ideas—keep your own distinct lineage:\n"
                    f"```{arc['language']}\n{_format_big_code(p_code, 18000)}\n```\n"
                )

            if bold_epoch_start:
                directive = (
                    "FRESH EPOCH — BOLD STRUCTURAL REWRITE MANDATE: Previous history has been intentionally forgotten. "
                    "Do NOT tweak constants or small parameters. Design ONE major algorithmic/architectural leap "
                    "(>=80 lines changed: e.g., beam/Chokudai search, destroy-and-repair LNS, incremental bitboard/O(1) undo, "
                    "or new evaluation heuristic) that unlocks a +5% to +25% score jump."
                )
                fmt_inst = f"OUTPUT FORMAT: 3-line architectural thesis + ONE complete, self-contained, compilable ```{arc['language']} ... ``` block."
            else:
                directive = (
                    "Engineer ONE high-leverage algorithmic or throughput upgrade over your island parent while preserving strict validity and zero TLE."
                )
                fmt_inst = (
                    "EDIT FORMAT (SURGICAL DIFF): Output 1 to 5 exact `<<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE` blocks "
                    "against the parent code (or a full ```" + arc["language"] + " block if rewriting >45% of the solver)."
                    if use_diff
                    else f"OUTPUT FORMAT: 3-line plan + ONE complete compilable ```{arc['language']} ... ``` block."
                )

            prompt = (
                f"=== PHOENIX-FORGE V8.0 | EPOCH {ep} GEN {ep_gen} (GLOBAL GEN {gen}) | ISLAND {isl_idx}: {isl['name']} ===\n"
                f"LANG: {arc['language']} | CURRENT BEST: {arc['best']['score'] if arc.get('best') else 0.0:.1f}\n\n"
                f"PROBLEM:\n{arc['task'][:4000]}\n\n"
                f"ISLAND MANDATE:\n{isl['strategy']}\n\n"
                f"DIRECTIVE:\n{directive}\n\n"
                + (
                    f"SEED / PARENT (id={parent['id']}, score={parent['score']:.1f}):\n"
                    f"DIAGNOSTICS: {parent.get('diagnostics', '')}\n"
                    f"```{arc['language']}\n{_format_big_code(parent_code, 85000)}\n```\n"
                    if parent_code else "NO PARENT YET — build a complete high-scoring solver.\n"
                )
                + peer_block + "\n" + fmt_inst
            )

            raw = _call_llm(prompt, mode=use_mode, max_models=1, system_prompt=ENGINEER_SYS_PROMPT, timeout=220, slot_offset=slot_off)
            edit_kind = "diff"
            code, _ = apply_search_replace_diffs(parent_code, raw)
            if not code:
                edit_kind = "full"
                code = _extract_code_block(raw, arc["language"])
            cid = f"e{ep:02d}_g{gen:02d}_i{isl_idx}"
            if not code:
                return {
                    "id": cid, "island": isl_idx, "parent_id": parent["id"] if parent else None,
                    "generation": gen, "epoch": ep, "strategy": f"{isl['name']}(no_code)",
                    "score": 0.0, "q_max": 0.0, "puct_visits": 0, "valid": False,
                    "metrics": {}, "diagnostics": f"NO_CODE: {raw[:260]}", "src_path": "", "created_at": _utc_now(),
                }

            sim = max_archive_similarity(code, arc)
            if sim >= 0.996 and parent_code:
                return {
                    "id": cid, "island": isl_idx, "parent_id": parent["id"] if parent else None,
                    "generation": gen, "epoch": ep, "strategy": f"{isl['name']}(dup)",
                    "score": 0.0, "q_max": 0.0, "puct_visits": 0, "valid": False,
                    "metrics": {"similarity": sim}, "diagnostics": f"NOVELTY_REJECTED(sim={sim})",
                    "src_path": "", "created_at": _utc_now(),
                }

            res = compile_and_evaluate(code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], rdir, cid, timeout=eval_timeout)

            # 2-Shot Targeted Self-Refine Repair (preserves bold rewrites instead of throwing them away)
            rep_rounds = 0
            cur_code = code
            while not res.get("valid") and rep_rounds < 2:
                rep_rounds += 1
                rep_prompt = (
                    f"Self-Refine Repair Round {rep_rounds}/2. Your {arc['language']} solver failed:\n"
                    f"{res.get('diagnostics', '')[:1400]}\n\n"
                    f"Fix the bug cleanly WITHOUT stripping away the algorithmic upgrade. "
                    f"Output `<<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE` blocks or one full ```{arc['language']} block:\n"
                    f"```{arc['language']}\n{_format_big_code(cur_code, 75000)}\n```"
                )
                rep_raw = _call_llm(rep_prompt, mode=c_mode, max_models=1, system_prompt=REPAIR_SYS_PROMPT, timeout=170, slot_offset=(slot_off + rep_rounds) % 8)
                code2, _ = apply_search_replace_diffs(cur_code, rep_raw)
                if not code2:
                    code2 = _extract_code_block(rep_raw, arc["language"])
                if not code2 or code2 == cur_code:
                    break
                cur_code = code2
                res = compile_and_evaluate(cur_code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], rdir, f"{cid}_r{rep_rounds}", timeout=eval_timeout)

            sc = float(res.get("score", 0.0))
            tag = f"{isl['name']}[{edit_kind}{'|BOLD' if bold_epoch_start else ''}{f'+fix{rep_rounds}' if rep_rounds else ''}]"
            return {
                "id": cid, "island": isl_idx, "parent_id": parent["id"] if parent else None,
                "peer_id": peer["id"] if peer else None, "generation": gen, "epoch": ep,
                "strategy": tag, "score": sc, "q_max": sc, "puct_visits": 0,
                "valid": bool(res.get("valid", False)),
                "metrics": {**{k: v for k, v in res.items() if k not in ("src_path", "bin_path", "diagnostics")}, "novelty": round(1.0 - sim, 3)},
                "diagnostics": str(res.get("diagnostics", ""))[:1200],
                "src_path": res.get("src_path", ""), "bin_path": res.get("bin_path", ""),
                "created_at": _utc_now(),
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, n_islands)) as ex:
            new_nodes = list(ex.map(_evolve_island, range(n_islands)))

        new_best_flag = False
        for nd in new_nodes:
            arc["nodes"].append(nd)
            _backprop_puct(arc, nd.get("parent_id"), nd["score"], nd["valid"])
            if _update_global_best(arc, nd):
                new_best_flag = True

        arc["stagnant_gens"] = 0 if new_best_flag else int(arc.get("stagnant_gens", 0)) + 1
        save_archive(arc)
        gen_summaries.append({
            "generation": gen, "epoch": ep, "forgot_before_gen": forgot_this_step,
            "elapsed_sec": round(time.time() - t_gen, 1),
            "new_global_best": new_best_flag, "best_score": arc["best"]["score"] if arc.get("best") else 0.0,
            "nodes": [{"id": n["id"], "island": n["island"], "score": n["score"], "valid": n["valid"], "diag": n["diagnostics"][:120]} for n in new_nodes],
        })

    return {"run_id": arc["run_id"], "best": arc.get("best"), "generations": gen_summaries}


def crossover_elites(run_id: str, node_a: str = "", node_b: str = "", mode: str = "auto", eval_timeout: int = 180) -> dict:
    arc = load_archive(run_id)
    if not arc:
        raise ValueError(f"Evolution run '{run_id}' not found")
    valid = [n for n in arc.get("nodes", []) if n.get("valid") and n.get("src_path") and Path(n["src_path"]).is_file()]
    if len(valid) < 2:
        raise ValueError("Need at least 2 valid evaluated candidates in current epoch for crossover")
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
        f"=== PHOENIX-FORGE V8.0 CROSS-LINEAGE SYNTHESIS ({arc['language']}) ===\n"
        f"TASK:\n{arc['task'][:2500]}\n\n"
        f"LINEAGE A (id={pa['id']}, score={pa['score']:.1f}):\n```{arc['language']}\n{_format_big_code(code_a, 36000)}\n```\n\n"
        f"LINEAGE B (id={pb['id']}, score={pb['score']:.1f}):\n```{arc['language']}\n{_format_big_code(code_b, 36000)}\n```\n\n"
        f"Synthesize the strongest distinct mechanisms of BOTH lineages into ONE clean solver beating {max(pa['score'], pb['score']):.1f}. "
        f"Output surgical SEARCH/REPLACE diffs on Lineage A or ONE complete ```{arc['language']} block."
    )
    raw = _call_llm(prompt, mode=cmd_mode, max_models=1, system_prompt=ENGINEER_SYS_PROMPT, timeout=220, slot_offset=0)
    code, _ = apply_search_replace_diffs(code_a, raw)
    if not code:
        code = _extract_code_block(raw, arc["language"])
    cid = f"e{int(arc.get('epoch', 0)):02d}_xover_{len(arc['nodes']):03d}"
    if not code:
        return {"id": cid, "valid": False, "score": 0.0, "diagnostics": "NO_CODE_EXTRACTED"}
    res = compile_and_evaluate(code, arc["language"], arc["eval_cmd"], arc["fast_eval_cmd"], arc["workdir"], _run_dir(arc["run_id"]), cid, timeout=eval_timeout)
    node = {
        "id": cid, "island": pa["island"], "parent_id": pa["id"], "parent2_id": pb["id"],
        "generation": arc.get("generation", 0), "epoch": int(arc.get("epoch", 0)),
        "strategy": f"crossover({pa['id']}x{pb['id']})",
        "score": float(res.get("score", 0.0)), "q_max": float(res.get("score", 0.0)), "puct_visits": 0,
        "valid": bool(res.get("valid", False)),
        "metrics": {k: v for k, v in res.items() if k not in ("src_path", "bin_path", "diagnostics")},
        "diagnostics": str(res.get("diagnostics", ""))[:1200], "src_path": res.get("src_path", ""),
        "bin_path": res.get("bin_path", ""), "created_at": _utc_now(),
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
        f"=== PHOENIX-FORGE V8.0 STATUS: {arc['run_id']} ({arc['language']}, epoch={arc.get('epoch', 0)}, gen={arc['generation']}, active_nodes={len(arc['nodes'])}) ===",
        f"Global Best: {arc['best']['score']:.1f} ({arc['best']['id']} -> {arc['best']['best_file']})" if arc.get("best") else "Global Best: none valid yet",
    ]
    for i, isl in enumerate(arc["islands"]):
        inodes = [n for n in arc["nodes"] if n.get("island") == i]
        ivalid = [n for n in inodes if n.get("valid")]
        top = max((n["score"] for n in ivalid), default=0.0)
        lines.append(f"  Island {i} [{isl['name']}]: best={top:.1f} ({len(ivalid)}/{len(inodes)} valid)")
    valid_top = sorted((n for n in arc["nodes"] if n.get("valid")), key=lambda x: x["score"], reverse=True)[:5]
    if valid_top:
        lines.append("Active Epoch Top Elites:")
        for n in valid_top:
            lines.append(f"  - {n['id']} ({n['strategy']}): score={n['score']:.1f} | {n.get('diagnostics','')[:100]}")
    return "\n".join(lines)
