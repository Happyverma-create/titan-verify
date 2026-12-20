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
Uses the shared panel transport and preserves the user-configured model pool.
"""
import concurrent.futures
import datetime
import functools
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess  # nosec B404
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, ParamSpec

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import orion_runtime as runtime
from orion_commands import run as run_local_tool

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


def _detect_tiers() -> dict[str, Any]:
    return runtime.routing.detect_tiers(MODE_MODELS_PATH)


def _resolve_mode(req: str, tier: str, width: int = 1) -> str:
    return runtime.resolve_mode(MODE_MODELS_PATH, req, tier, width)


def _run_dir(run_id: str) -> Path:
    d = EVO_ROOT / _safe_id(run_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / "candidates").mkdir(exist_ok=True)
    (d / "epochs").mkdir(exist_ok=True)
    return d


def _archive_path(run_id: str) -> Path:
    return _run_dir(run_id) / "archive.json"


def load_archive(run_id: str) -> dict[str, Any] | None:
    p = _archive_path(run_id)
    if not p.is_file():
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Invalid evolution archive")
    return data


def save_archive(arc: dict[str, Any]) -> Path:
    p = _archive_path(arc["run_id"])
    arc["updated_at"] = _utc_now()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(arc, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def _ext_for_lang(lang: str) -> str:
    language_name = str(lang or "cpp").strip().lower()
    if language_name in ("cpp", "c++", "cxx", "cc", "cpp23"):
        return ".cpp"
    if language_name in ("rust", "rs"):
        return ".rs"
    if language_name in ("zig",):
        return ".zig"
    return ".py"


def _extract_code_block(text: str, lang: str) -> str:
    language_name = str(lang or "cpp").strip().lower()
    tags = (
        ["cpp", "c\\+\\+", "cxx", "cc"]
        if language_name in ("cpp", "c++", "cxx", "cc", "cpp23")
        else ["rust", "rs"]
        if language_name in ("rust", "rs")
        else ["zig"]
        if language_name == "zig"
        else ["python", "py"]
    )
    pat = r"```(?:" + "|".join(tags) + r")\s*\n([\s\S]*?)```"
    blocks = re.findall(pat, str(text or ""), re.IGNORECASE)
    if not blocks:
        blocks = re.findall(r"```[a-zA-Z0-9_+#-]*\s*\n([\s\S]*?)```", str(text or ""))
    if not blocks:
        return ""
    blocks.sort(key=len, reverse=True)
    return str(blocks[0]).strip()


def apply_search_replace_diffs(parent_code: str, llm_output: str) -> tuple[str, int]:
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


def _code_shingles(code: str, k: int = 5) -> set[str]:
    toks = re.findall(r"[A-Za-z_]\w*|\d+|==|!=|<=|>=|&&|\|\||[+\-*/%<>={}\[\]();]", str(code or ""))
    if len(toks) < k:
        return set(toks)
    return {" ".join(toks[i : i + k]) for i in range(0, len(toks) - k + 1, 2)}


def max_archive_similarity(code: str, arc: dict[str, Any]) -> float:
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
    raw = runtime.panel(prompt, mode, max_models, system_prompt, None, timeout, slot_offset)
    return raw


def _finite(x: object) -> bool:
    try:
        return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    except OverflowError:
        return False


def _parse_eval_output(stdout: str, stderr: str, rc: int) -> dict[str, Any]:
    bad = {"score": 0.0, "valid": False, "diagnostics": f"exit={rc} stdout={stdout[-300:]} stderr={stderr[-300:]}"}
    if rc:
        return bad
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        tagged = line.startswith("ORION_EVAL_JSON:")
        if not (tagged or line.startswith("{")):
            continue
        try:
            d = json.loads(line.removeprefix("ORION_EVAL_JSON:").strip())
        except ValueError:
            if tagged:
                return bad
            continue
        if not isinstance(d, dict) or "score" not in d:
            if tagged:
                return bad
            continue
        if d.get("valid") is not True or not _finite(d["score"]):
            return {**bad, "diagnostics": str(d.get("diagnostics") or bad["diagnostics"])[:1200]}
        if "case_scores" in d and (
            not isinstance(d["case_scores"], dict) or not all(_finite(v) for v in d["case_scores"].values())
        ):
            return bad
        return d
    match = re.search(r"(?im)^\s*score\s*[:=]\s*([-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?)\s*$", stdout)
    if match and _finite(float(match[1])):
        return {"score": float(match[1]), "valid": True, "diagnostics": stdout[-500:]}
    return bad


def paired_gate(baseline: dict[str, Any], candidate: dict[str, Any], min_gain: float = 0.0) -> dict[str, Any]:
    """Seed IDs must match. Strict median improvement rules out single-outlier wins."""
    if baseline.get("artifact_sha256") and baseline["artifact_sha256"] == candidate.get("artifact_sha256"):
        return {"ok": False, "reason": "identical artifact"}
    if baseline.get("parity") != candidate.get("parity"):
        return {"ok": False, "reason": "fixed-iteration parity changed"}
    a, b = baseline.get("case_scores"), candidate.get("case_scores")
    if not isinstance(a, dict) or not isinstance(b, dict) or len(a) < 3 or a.keys() != b.keys():
        return {"ok": False, "reason": "require at least three matching seed IDs"}
    if not all(_finite(x) for x in (*a.values(), *b.values(), min_gain)) or min_gain < 0:
        return {"ok": False, "reason": "invalid measurements"}
    deltas = [b[k] - a[k] for k in a]
    if not all(map(_finite, deltas)):
        return {"ok": False, "reason": "invalid deltas"}
    median = statistics.median(deltas)
    wins = sum(x > 0 for x in deltas)
    n = len(a)
    # One-sided binomial sign test. Ties count against promotion. 3-4 pairs need unanimity.
    log_scale = math.lgamma(n + 1) - n * math.log(2)
    p = math.fsum(math.exp(log_scale - math.lgamma(k + 1) - math.lgamma(n - k + 1)) for k in range(wins, n + 1))
    enough = wins == n if n < 5 else p <= 0.05
    return {
        "ok": _finite(median) and median > min_gain and enough,
        "median_gain": median,
        "wins": wins,
        "pairs": n,
        "sign_p": min(1.0, p),
        "reason": "paired median and one-sided sign test",
    }


def _render(template: str, bin_path: Path | str, src_path: Path | str) -> list[str]:
    """Split trusted command arguments before substituting potentially complex paths."""
    from orion_commands import arguments

    args = arguments(template)
    paths = {"{bin}": str(bin_path), "{src}": str(src_path)}
    return [re.sub(r"\{(?:src|bin)\}", lambda m: paths[m[0]], a) for a in args]


_Params = ParamSpec("_Params")


def _archive_lock(fn: Callable[_Params, dict[str, Any]]) -> Callable[_Params, dict[str, Any]]:
    """Serialize writers to the same run, including concurrent MCP and CLI writers."""

    @functools.wraps(fn)
    def writer(*args: _Params.args, **kwargs: _Params.kwargs) -> dict[str, Any]:
        run_id = args[0] if args else kwargs.get("run_id")
        if not isinstance(run_id, str) or not run_id.strip(" .-"):
            raise ValueError("An evolution run ID is required")
        rid = _safe_id(run_id)
        with (_run_dir(rid) / ".writer.lock").open("a") as lock:
            if sys.platform == "win32":
                import msvcrt

                lock.seek(0)
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    raise RuntimeError("Evolution run already has a writer") from exc
            else:
                import fcntl

                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise RuntimeError("Evolution run already has a writer") from exc
            return fn(*args, **kwargs)

    return writer


def _measure(arc: dict[str, Any], code: str, cid: str, timeout: int = 180) -> dict[str, Any]:
    result = compile_and_evaluate(
        code,
        arc["language"],
        arc["eval_cmd"],
        arc["fast_eval_cmd"],
        arc["workdir"],
        _run_dir(arc["run_id"]),
        cid,
        timeout=timeout,
        parity_cmd=arc.get("parity_cmd", ""),
        profile_cmd=arc.get("profile_cmd", ""),
    )
    return result


def _measured_feedback(metrics: dict[str, Any]) -> str:
    info = {
        k: metrics[k]
        for k in (
            "profile",
            "iterations",
            "stack_warnings",
            "cache_misses",
            "eval_wall_sec",
            "avg_time_ms",
            "max_time_ms",
            "throughput",
            "function_ms",
        )
        if k in metrics
    }
    return json.dumps(info, ensure_ascii=False)[:2500]


def _promotion_evidence(arc: dict[str, Any], cur: dict[str, Any] | None, node: dict[str, Any]) -> dict[str, Any]:
    metrics = node.get("metrics", {})
    if arc.get("parity_cmd") and not metrics.get("parity"):
        return {"ok": False, "reason": "missing fixed-iteration measurement"}
    if not cur:
        return {"ok": True, "reason": "initial valid candidate"}
    previous = cur.get("metrics", {})
    if (arc.get("paired", True) and not previous.get("case_scores")) or (
        arc.get("parity_cmd") and not previous.get("parity")
    ):
        # Archives created before per-seed scores existed need a fresh paired baseline.
        source = Path(cur["best_file"])
        if not source.is_file():
            return {"ok": False, "reason": "missing incumbent source"}
        if arc.get("paired", True) and not metrics.get("case_scores"):
            return {"ok": False, "reason": "evaluator must report case_scores keyed by seed"}
        previous = _measure(arc, source.read_text(encoding="utf-8"), "baseline_" + node["id"])
        if not previous.get("valid"):
            return {"ok": False, "reason": "baseline evaluation failed"}
        cur["metrics"] = previous
    if arc.get("parity_cmd") and metrics["parity"] != previous.get("parity"):
        return {"ok": False, "reason": "fixed-iteration parity changed"}
    if previous.get("artifact_sha256") and previous["artifact_sha256"] == metrics.get("artifact_sha256"):
        return {"ok": False, "reason": "identical artifact"}
    if arc.get("paired", True):
        return paired_gate(previous, metrics, arc.get("min_median_gain", 0))
    return {"ok": True, "reason": "aggregate only by explicit request"}


def compile_and_evaluate(
    code: str,
    language: str,
    eval_cmd: str,
    fast_eval_cmd: str,
    workdir: str,
    run_dir: Path,
    cand_id: str,
    timeout: int = 180,
    parity_cmd: str = "",
    profile_cmd: str = "",
) -> dict[str, Any]:
    ext = _ext_for_lang(language)
    src_path = run_dir / "candidates" / f"{cand_id}{ext}"
    src_path.write_text(code + "\n", encoding="utf-8")
    bin_path = src_path

    lang = str(language or "cpp").strip().lower()
    if lang in ("cpp", "c++", "cxx", "cc", "cpp23"):
        bin_path = run_dir / "candidates" / (cand_id + (".exe" if os.name == "nt" else ".bin"))
        gpp = shutil.which("g++") or shutil.which("clang++")
        if not gpp:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": "No g++/clang++ compiler found"}
        comp = run_local_tool(
            [gpp, "-O3", "-march=native", "-std=gnu++23", "-pipe", "-fstack-usage", str(src_path), "-o", str(bin_path)],
            capture_output=True,
            text=True,
            timeout=45,
        )
        if comp.returncode != 0 and ("unrecognized command-line option" in comp.stderr or "gnu++23" in comp.stderr):
            comp = run_local_tool(
                [gpp, "-O3", "-std=gnu++20", "-pipe", "-fstack-usage", str(src_path), "-o", str(bin_path)],
                capture_output=True,
                text=True,
                timeout=45,
            )
        if comp.returncode != 0:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"COMPILE_ERROR:\n{comp.stderr[-1500:]}"}
    elif lang in ("rust", "rs"):
        bin_path = run_dir / "candidates" / (cand_id + (".exe" if os.name == "nt" else ".bin"))
        comp = run_local_tool(["rustc", "-O", str(src_path), "-o", str(bin_path)], capture_output=True, text=True, timeout=60)
        if comp.returncode != 0:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"COMPILE_ERROR:\n{comp.stderr[-1500:]}"}
    elif lang == "zig":
        bin_path = run_dir / "candidates" / (cand_id + (".exe" if os.name == "nt" else ".bin"))
        comp = run_local_tool(["zig", "build-exe", "-OReleaseFast", str(src_path), f"-femit-bin={bin_path}"], capture_output=True, text=True, timeout=60)
        if comp.returncode != 0:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"COMPILE_ERROR:\n{comp.stderr[-1500:]}"}
    else:
        try:
            compile(code, str(src_path), "exec")
        except SyntaxError as exc:
            return {"score": 0.0, "valid": False, "src_path": str(src_path), "diagnostics": f"SYNTAX_ERROR: {exc}"}

    def _run_eval(template: str, lim: int) -> dict[str, Any]:
        t0 = time.time()
        try:
            cmd = _render(template, bin_path, src_path)
            p = run_local_tool(cmd, cwd=workdir or str(run_dir), capture_output=True, text=True, timeout=lim)
            res = _parse_eval_output(p.stdout, p.stderr, p.returncode)
            res["eval_wall_sec"] = round(time.time() - t0, 2)
            return res
        except subprocess.TimeoutExpired:
            return {"score": 0.0, "valid": False, "diagnostics": f"EVAL_TIMEOUT(>{lim}s)", "eval_wall_sec": lim}
        except Exception as exc:
            return {"score": 0.0, "valid": False, "diagnostics": f"EVAL_ERROR: {exc}", "eval_wall_sec": round(time.time() - t0, 2)}

    source_digest = hashlib.sha256(src_path.read_bytes()).hexdigest()
    artifact_digest = hashlib.sha256(bin_path.read_bytes()).hexdigest()
    if fast_eval_cmd:
        fast = _run_eval(fast_eval_cmd, min(timeout, 60))
        if not fast.get("valid"):
            fast["src_path"] = str(src_path)
            fast["bin_path"] = str(bin_path)
            fast["stage"] = "fast_rejected"
            return fast

    feedback: dict[str, Any] = {}
    if parity_cmd:
        try:
            check = run_local_tool(
                _render(parity_cmd, bin_path, src_path),
                cwd=workdir or run_dir,
                capture_output=True,
                timeout=min(60, timeout),
            )
            if check.returncode or not check.stdout.strip():
                raise ValueError("Fixed-iteration command failed or returned no fingerprint")
            feedback["parity"] = hashlib.sha256(check.stdout).hexdigest()
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            return {"valid": False, "score": 0.0, "src_path": str(src_path), "diagnostics": f"PARITY_ERROR: {exc}"}
    full = _run_eval(eval_cmd, timeout)
    if full["valid"] and profile_cmd:
        try:
            profile = run_local_tool(
                _render(profile_cmd, bin_path, src_path),
                cwd=workdir or run_dir,
                capture_output=True,
                text=True,
                timeout=min(60, timeout),
            )
            feedback["profile"] = (
                (profile.stdout or profile.stderr)[:2000] if not profile.returncode else "profiler failed"
            )
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            feedback["profile"] = f"profiler unavailable: {exc}"
    if full["valid"] and bin_path != src_path:
        warnings = []
        for stack in src_path.parent.glob(cand_id + "*.su"):
            if not (stack.stem == cand_id or stack.stem.startswith(cand_id + ".bin-")):
                continue
            for row in stack.read_text(errors="replace").splitlines():
                columns = row.split("\t")
                if len(columns) >= 2 and columns[1].isdigit() and int(columns[1]) >= 32768:
                    warnings.append(row[:180])
        if warnings:
            feedback["stack_warnings"] = warnings[:8]
    full.update(feedback)
    full["source_sha256"] = source_digest
    full["artifact_sha256"] = artifact_digest
    if (
        hashlib.sha256(bin_path.read_bytes()).hexdigest() != artifact_digest
        or hashlib.sha256(src_path.read_bytes()).hexdigest() != source_digest
    ):
        full.update(valid=False, score=0.0, diagnostics="Artifact changed during evaluation")
    full["src_path"] = str(src_path)
    full["bin_path"] = str(bin_path)
    full["stage"] = "full"
    return full


def select_puct_parent(
    arc: dict[str, Any], island_idx: int, blocked_ids: set[str] | None = None, c_puct: float = 0.85
) -> dict[str, Any] | None:
    """PUCT parent selection within the current epoch's island lineage (Q_max + rank prior)."""
    cur_epoch = int(arc.get("epoch", 0))
    blocked = set(blocked_ids or [])
    ep_nodes: list[dict[str, Any]] = [
        n
        for n in (arc.get("nodes") or [])
        if n.get("valid") and int(n.get("epoch", 0)) == cur_epoch and n["id"] not in blocked
    ]
    isl_nodes = [n for n in ep_nodes if n.get("island") == island_idx]
    pool = isl_nodes if isl_nodes else ep_nodes
    if not pool:
        # Fallback to epoch seed / global best only
        all_valid: list[dict[str, Any]] = [n for n in (arc.get("nodes") or []) if n.get("valid")]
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


def _backprop_puct(arc: dict[str, Any], parent_id: str | None, child_score: float, valid: bool) -> None:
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


def select_sparse_peer(arc: dict[str, Any], island_idx: int) -> dict[str, Any] | None:
    """Sparse Directed Ring Visibility (arXiv:2612.10221): each island sees ONLY 1 ring neighbor, NOT global best."""
    n_isl = len(arc.get("islands") or [])
    if n_isl < 2:
        return None
    cur_epoch = int(arc.get("epoch", 0))
    step = 1 + (cur_epoch % max(1, n_isl - 1))
    peer_isl = (island_idx - step) % n_isl
    peer_nodes: list[dict[str, Any]] = [
        n
        for n in (arc.get("nodes") or [])
        if n.get("valid") and n.get("island") == peer_isl and int(n.get("epoch", 0)) == cur_epoch
    ]
    if not peer_nodes:
        return None
    peer_nodes.sort(key=lambda x: float(x.get("score", 0.0)), reverse=True)
    return peer_nodes[0]


@_archive_lock
def forget_epoch(run_id: str, reason: str = "scheduled_forget") -> dict[str, Any]:
    return _forget_epoch_unlocked(run_id, reason)


def _forget_epoch_unlocked(run_id: str, reason: str) -> dict[str, Any]:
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
    arc["stagnant_gens"] = 0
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
        new_nodes.append(
            {
                "id": f"ep{new_ep:02d}_clean_seed",
                "island": -1,
                "parent_id": None,
                "generation": arc.get("generation", 0),
                "epoch": new_ep,
                "strategy": "phoenix_clean_seed",
                "score": float(best["score"]),
                "q_max": float(best["score"]),
                "puct_visits": 0,
                "valid": True,
                "metrics": best.get("metrics", {}),
                "diagnostics": best.get("diagnostics", ""),
                "src_path": str(seed_copy),
                "created_at": _utc_now(),
            }
        )
    arc["nodes"] = new_nodes
    save_archive(arc)
    return {"run_id": arc["run_id"], "new_epoch": new_ep, "carried_score": best["score"] if best else 0.0, "snapshot": str(snap_dir)}


def _update_global_best(arc: dict[str, Any], node: dict[str, Any]) -> bool:
    if node.get("valid") is not True or not _finite(node.get("score")):
        return False
    sc = float(node["score"])
    cur = arc.get("best")
    if cur is not None and (not _finite(cur.get("score")) or sc <= float(cur["score"])):
        return False

    node["promotion"] = _promotion_evidence(arc, cur, node)
    if not node["promotion"]["ok"]:
        node["diagnostics"] = f"PROMOTION_REJECTED: {node['promotion']} | " + node.get("diagnostics", "")[:800]
        return False

    # Optional Anti-Overfitting Holdout Gate
    holdout_cmd = str(arc.get("holdout_eval_cmd") or "").strip()
    if holdout_cmd and node.get("src_path"):
        bin_p = node.get("bin_path") or node["src_path"]
        try:
            cmd = _render(holdout_cmd, bin_p, node["src_path"])
            p = run_local_tool(
                cmd, cwd=arc.get("workdir") or str(_run_dir(arc["run_id"])), capture_output=True, text=True, timeout=180
            )
            hres = _parse_eval_output(p.stdout, p.stderr, p.returncode)
            node["holdout_score"] = float(hres.get("score", 0.0))
            node["holdout_valid"] = bool(hres.get("valid", False))
            if not node["holdout_valid"]:
                node["diagnostics"] = (node.get("diagnostics", "") + f" | HOLDOUT_REJECTED: {hres.get('diagnostics','')[:180]}")[:1200]
                return False
            if cur and (cur.get("holdout_score") is None or node["holdout_score"] < float(cur["holdout_score"])):
                node["diagnostics"] = (
                    node.get("diagnostics", "")
                    + f" | HOLDOUT_OVERFIT_GUARD({node['holdout_score']:.1f}<{cur.get('holdout_score')})"
                )[:1200]
                return False
        except Exception:
            return False

    ext = _ext_for_lang(arc["language"])
    best_file = _run_dir(arc["run_id"]) / f"BEST{ext}"
    if best_file.exists() and not cur:
        raise FileExistsError("Refusing to replace an untracked BEST file")
    src = Path(node["src_path"])
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    if node.get("metrics", {}).get("source_sha256") != digest:
        node["diagnostics"] = "Candidate changed after evaluation"
        return False
    temp = best_file.with_suffix(".pending")
    shutil.copy2(src, temp)
    os.replace(temp, best_file)
    arc["best"] = {
        "id": node["id"],
        "island": node["island"],
        "generation": node["generation"],
        "epoch": int(arc.get("epoch", 0)),
        "score": sc,
        "holdout_score": node.get("holdout_score"),
        "metrics": node.get("metrics", {}),
        "best_file": str(best_file),
        "src_path": node["src_path"],
        "diagnostics": node.get("diagnostics", ""),
    }
    return True


@_archive_lock
def init_run(
    run_id: str,
    task: str,
    eval_cmd: str,
    language: str = "cpp",
    fast_eval_cmd: str = "",
    holdout_eval_cmd: str = "",
    workdir: str = "",
    islands: list[dict[str, str]] | None = None,
    seed_code: str = "",
    *,
    parity_cmd: str = "",
    profile_cmd: str = "",
    paired: bool = True,
    min_median_gain: float = 0.0,
) -> dict[str, Any]:
    rid = _safe_id(run_id)
    rdir = _run_dir(rid)
    if (rdir / "archive.json").exists() or any(rdir.glob("BEST.*")):
        raise FileExistsError(f"Run already exists: {rid}")
    if not _finite(min_median_gain) or min_median_gain < 0:
        raise ValueError("min_median_gain must be finite and nonnegative")
    isl_defs = islands if (isinstance(islands, list) and islands) else list(DEFAULT_ISLANDS)
    arc: dict[str, Any] = {
        "parity_cmd": parity_cmd,
        "profile_cmd": profile_cmd,
        "paired": paired,
        "min_median_gain": min_median_gain,
        "version": 10,
        "run_id": rid,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "task": task.strip(),
        "language": language.strip().lower(),
        "eval_cmd": eval_cmd.strip(),
        "fast_eval_cmd": (fast_eval_cmd or "").strip(),
        "holdout_eval_cmd": (holdout_eval_cmd or "").strip(),
        "workdir": (workdir or os.getcwd()).strip(),
        "generation": 0,
        "epoch": 0,
        "epoch_gen": 0,
        "stagnant_gens": 0,
        "islands": isl_defs,
        "nodes": [],
        "reflections": [],
        "forget_log": [],
        "best": None,
    }
    if seed_code and seed_code.strip():
        res = _measure(arc, seed_code, "gen0_seed")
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


@_archive_lock
def step_evolution(
    run_id: str,
    generations: int = 1,
    scout_mode: str = "auto",
    commander_mode: str = "auto",
    eval_timeout: int = 180,
    forget_every: int = 3,
) -> dict[str, Any]:
    arc = load_archive(run_id)
    if not arc:
        raise ValueError(f"Evolution run '{run_id}' not found in {EVO_ROOT}")
    s_mode = _resolve_mode(scout_mode, "scout", len(arc["islands"]))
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
            _forget_epoch_unlocked(arc["run_id"], reason=reason)
            arc = load_archive(arc["run_id"])
            if not arc:
                raise RuntimeError("Archive missing after epoch change")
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
        blocked: set[str] = set()
        for isl_idx in range(n_islands):
            p = select_puct_parent(arc, isl_idx, blocked_ids=blocked if len(arc["nodes"]) > n_islands else None)
            chosen_parents.append(p)
            if p and len(arc["nodes"]) > n_islands:
                blocked.add(p["id"])

        def _evolve_island(
            isl_idx: int,
            *,
            arc: dict[str, Any] = arc,
            chosen_parents: list[dict[str, Any] | None] = chosen_parents,
            gen: int = gen,
            ep: int = ep,
            ep_gen: int = ep_gen,
            bold_epoch_start: bool = bold_epoch_start,
        ) -> dict[str, Any]:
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
                    f"MEASURED PROFILE: {_measured_feedback(parent.get('metrics', {}))}\n"
                    f"DIAGNOSTICS: {parent.get('diagnostics', '')}\n"
                    f"```{arc['language']}\n{_format_big_code(parent_code, 85000)}\n```\n"
                    if parent_code and parent is not None
                    else "NO PARENT YET — build a complete high-scoring solver.\n"
                )
                + peer_block
                + "\n"
                + fmt_inst
            )

            raw = _call_llm(prompt, mode=use_mode, max_models=1, system_prompt=ENGINEER_SYS_PROMPT, timeout=220, slot_offset=slot_off)
            authors = runtime.models(raw)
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

            res = _measure(arc, code, cid, timeout=eval_timeout)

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
                authors = runtime.models(rep_raw)
                cur_code = code2
                res = _measure(arc, cur_code, f"{cid}_r{rep_rounds}", timeout=eval_timeout)

            sc = float(res.get("score", 0.0))
            tag = f"{isl['name']}[{edit_kind}{'|BOLD' if bold_epoch_start else ''}{f'+fix{rep_rounds}' if rep_rounds else ''}]"
            return {
                "id": cid,
                "island": isl_idx,
                "parent_id": parent["id"] if parent else None,
                "peer_id": peer["id"] if peer else None,
                "generation": gen,
                "epoch": ep,
                "models": authors,
                "strategy": tag,
                "score": sc,
                "q_max": sc,
                "puct_visits": 0,
                "valid": bool(res.get("valid", False)),
                "metrics": {
                    **{k: v for k, v in res.items() if k not in ("src_path", "bin_path", "diagnostics")},
                    "novelty": round(1.0 - sim, 3),
                },
                "diagnostics": str(res.get("diagnostics", ""))[:1200],
                "src_path": res.get("src_path", ""),
                "bin_path": res.get("bin_path", ""),
                "created_at": _utc_now(),
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, n_islands)) as ex:
            new_nodes = list(ex.map(_evolve_island, range(n_islands)))

        new_best_flag = False
        for nd in new_nodes:
            arc["nodes"].append(nd)
            _backprop_puct(arc, nd.get("parent_id"), nd["score"], nd["valid"])
            improved = _update_global_best(arc, nd)
            if nd.get("models"):
                import orion_hyperion_engine as feedback

                feedback.record_bandit_reward(nd["models"], float(improved), "optimization")
            if improved:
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


@_archive_lock
def crossover_elites(
    run_id: str, node_a: str = "", node_b: str = "", mode: str = "auto", eval_timeout: int = 180
) -> dict[str, Any]:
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
        best_by_isl: dict[int, dict[str, Any]] = {}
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
    res = _measure(arc, code, cid, timeout=eval_timeout)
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
    runtime.reward(raw, float(new_best), "optimization")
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
