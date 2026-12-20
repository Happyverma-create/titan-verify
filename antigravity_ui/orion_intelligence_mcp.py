#!/usr/bin/env python3
"""Orion Intelligence 12.0 — Adaptive search and verification MCP server.

Architecture:
- Tiered Model Router (Scout pool for wide parallel recon/candidates vs Commander pool for synthesis/judging)
- Parallel ThreadPool fan-out over the shared panel transport
- Persistent Mission Spine (~/.titan-verify/missions/) with assumption-challenging & anti-loop memory
- Machine-Checkable DAG Decomposition (Fable 5.2 pattern)
- Execution-Guided Best-of-N Candidate Tournament (Astra 6.3 + inference-time compute pattern)
- Live Local Verification Receipts (verify_sandbox_gate) + Epistemic Honesty Gate (epistemic_audit)
- 2-Round Signal-First Adversarial Debate Audit + Anti-Tunnel-Vision Root-Cause Council + Bug Ledger
"""
import concurrent.futures
import datetime
import json
import os
import re
import subprocess  # nosec B404
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import orion_adaptive as adaptive
import orion_runtime as runtime
import orion_v11 as v11
from orion_commands import run as run_local_tool

HOME = Path.home()
REDTEAM_MCP = Path(__file__).resolve().parent / "orion_redteam_mcp.py"
TITAN_DIR = HOME / ".titan-verify"
LEDGER_PATH = TITAN_DIR / "bug_ledger.json"
MISSIONS_DIR = TITAN_DIR / "missions"
MODE_MODELS_PATH = TITAN_DIR / "mode_models.json"
MAX_CHUNK_BYTES = 38000

DEFAULT_LESSONS = [
    {
        "id": "seed-01",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "stateful",
        "bug_class": "Nested transaction rollback leak",
        "root_cause": "Derived indexes or reverse-dependency sets cleared/mutated inside nested transactions without full snapshot or undo restoration.",
        "prevention": "Test nested BEGIN/DELETE/ROLLBACK sequences against a reference oracle and assert auxiliary indexes equal primary state.",
        "tags": ["transaction", "rollback", "index", "cache", "database", "spreadsheet"],
    },
    {
        "id": "seed-02",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "compiler",
        "bug_class": "ABI stack alignment & register clobbering",
        "root_cause": "Missing 16-byte stack alignment prior to CALL instructions or clobbering callee-saved registers across nested expressions.",
        "prevention": "Verify stack pointer modulo 16 before every call site and test deep nested calls with mixed args against gcc.",
        "tags": ["compiler", "codegen", "abi", "x86", "stack", "c", "assembly"],
    },
    {
        "id": "seed-03",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "logic",
        "bug_class": "Boundary off-by-one & signedness trap",
        "root_cause": "Using > instead of >= on expiry/capacity checks, unchecked signed overflow, or INT_MIN negation.",
        "prevention": "Always probe exact boundary values (0, -1, 1, N-1, N, N+1, INT_MIN, INT_MAX) and empty/singleton collections.",
        "tags": ["boundary", "overflow", "signed", "parser", "auth", "math"],
    },
    {
        "id": "seed-04",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "performance",
        "bug_class": "Unbounded watcher / tombstone accumulation",
        "root_cause": "Repeated reads, retries, or deletions append listeners/tombstones without compaction, causing silent O(N^2) latency or memory leaks.",
        "prevention": "Run high-iteration soak tests (10k-50k repeated operations) asserting bounded memory and linear elapsed time.",
        "tags": ["memory", "leak", "watcher", "compaction", "complexity", "scale"],
    },
    {
        "id": "seed-05",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "persistence",
        "bug_class": "Non-atomic multi-step commit",
        "root_cause": "Updating multiple files or tables sequentially without a transaction or atomic rename leaves half-written state on crash.",
        "prevention": "Wrap multi-table updates in a single transaction or write temp file + fsync + os.replace.",
        "tags": ["atomic", "crash", "sqlite", "queue", "wal", "persistence"],
    },
    {
        "id": "seed-06",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "verification",
        "bug_class": "Plausible-checkpoint premature stop",
        "root_cause": "Stopping after happy-path smoke tests pass while ignoring edge cases, concurrency, error paths, or unmeasured performance claims.",
        "prevention": "Run verify_sandbox_gate on full edge/stress suites and run epistemic_audit before declaring completion.",
        "tags": ["testing", "verification", "epistemic", "benchmark", "completeness"],
    },
    {
        "id": "seed-07",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "sql",
        "bug_class": "Join fan-out double-counting in aggregations",
        "root_cause": "Joining one-to-many tables before SUM/COUNT multiplies parent summary rows by child cardinality.",
        "prevention": "Pre-aggregate child tables in CTEs/subqueries before joining and cross-check totals against unjoined source sums.",
        "tags": ["sql", "join", "aggregation", "sum", "analytics", "database"],
    },
    {
        "id": "seed-08",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "agents",
        "bug_class": "Silent fallback masking real failures",
        "root_cause": "Broad try/except blocks swallow exceptions and return default/empty values so bugs look like valid output.",
        "prevention": "Surface explicit error states, assert postconditions, and verify failure paths explicitly in tests.",
        "tags": ["exception", "fallback", "error", "silent", "reliability"],
    },
]


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _detect_router_tiers() -> dict[str, Any]:
    tiers = runtime.routing.detect_tiers(MODE_MODELS_PATH)
    return {"scout_mode": tiers["scout"], "commander_mode": tiers["commander"], "pools": tiers["pools"]}


def _resolve_tier_mode(req: str | None, tier: str, width: int = 1) -> str:
    return runtime.resolve_mode(MODE_MODELS_PATH, req, tier, width)


def _ensure_ledger() -> dict[str, Any]:
    TITAN_DIR.mkdir(parents=True, exist_ok=True)
    if not LEDGER_PATH.is_file():
        data: dict[str, Any] = {"version": 3, "lessons": list(DEFAULT_LESSONS)}
        LEDGER_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("lessons"), list):
            raise ValueError("malformed")
        existing_ids = {str(x.get("id", "")) for x in data["lessons"]}
        added = False
        for seed in DEFAULT_LESSONS:
            if seed["id"] not in existing_ids:
                data["lessons"].append(seed)
                added = True
        if added:
            data["version"] = 3
            LEDGER_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data
    except Exception:
        data = {"version": 3, "lessons": list(DEFAULT_LESSONS)}
        LEDGER_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data


def _query_ledger(query: str = "", domain: str = "", limit: int = 6) -> list[dict[str, Any]]:
    data = _ensure_ledger()
    lessons: list[dict[str, Any]] = data.get("lessons", [])
    tokens = set(re.findall(r"[a-z0-9_]+", f"{query} {domain}".lower()))
    if not tokens:
        return lessons[-limit:]
    scored = []
    for item in lessons:
        hay = " ".join([
            str(item.get("domain", "")),
            str(item.get("bug_class", "")),
            str(item.get("root_cause", "")),
            str(item.get("prevention", "")),
            " ".join(str(t) for t in item.get("tags", [])),
        ]).lower()
        score = sum(2 if t in str(item.get("domain", "")).lower() else 1 for t in tokens if t in hay)
        if score > 0:
            scored.append((score, item))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored[:limit]] if scored else lessons[:min(4, limit)]


def _format_ledger_context(lessons: list[dict[str, Any]]) -> str:
    if not lessons:
        return "None recorded."
    return "\n".join(
        f"- [{it.get('domain', 'general')}] {it.get('bug_class', '')}: "
        f"{it.get('root_cause', '')} -> Prevent: {it.get('prevention', '')}"
        for it in lessons
    )


def _log_lesson(
    domain: str, bug_class: str, root_cause: str, prevention: str, tags: list[str] | None = None
) -> dict[str, Any]:
    data = _ensure_ledger()
    lessons: list[dict[str, Any]] = data["lessons"]
    norm_key = (domain.strip().lower(), bug_class.strip().lower())
    for existing in lessons:
        if (str(existing.get("domain", "")).lower(), str(existing.get("bug_class", "")).lower()) == norm_key:
            existing["root_cause"] = root_cause.strip()
            existing["prevention"] = prevention.strip()
            existing["timestamp"] = _utc_now()
            LEDGER_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            return existing
    entry = {
        "id": f"bug-{len(lessons) + 1:03d}",
        "timestamp": _utc_now(),
        "domain": (domain or "general").strip().lower(),
        "bug_class": bug_class.strip(),
        "root_cause": root_cause.strip(),
        "prevention": prevention.strip(),
        "tags": [str(t).strip().lower() for t in (tags or []) if str(t).strip()],
    }
    lessons.append(entry)
    LEDGER_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return entry


def _safe_id(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(name or "").strip()).strip("-.")
    return cleaned[:64] or f"mission-{int(time.time())}"


def _mission_path(mission_id: str) -> Path:
    MISSIONS_DIR.mkdir(parents=True, exist_ok=True)
    return MISSIONS_DIR / f"{_safe_id(mission_id)}.json"


def _load_mission(mission_id: str) -> dict[str, Any] | None:
    if not mission_id:
        return None
    p = _mission_path(mission_id)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _save_mission(mission: dict[str, Any]) -> Path:
    p = _mission_path(mission["mission_id"])
    mission["updated_at"] = _utc_now()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(mission, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def _format_mission_brief(mission: dict[str, Any] | None) -> str:
    if not mission:
        return ""
    lines = [
        f"Mission ID: {mission.get('mission_id')} (status={mission.get('status')}, iter={mission.get('iteration', 0)})",
        f"Goal: {mission.get('goal')}",
        f"Outcome Predicate: {mission.get('outcome_predicate')}",
    ]
    failed = mission.get("failed_attempts") or []
    if failed:
        lines.append("Previously Failed Approaches (DO NOT REPEAT): " + " | ".join(str(x) for x in failed[-5:]))
    receipts = mission.get("verification_receipts") or []
    if receipts:
        last = receipts[-3:]
        lines.append("Recent Measured Verification Receipts:")
        for r in last:
            lines.append(f"  - [{r.get('status')}] `{r.get('command')}` (exit={r.get('returncode')}, {r.get('duration_sec')}s)")
    return "\n".join(lines)


REASONING_SYSTEM_PROMPT = (
    "You are an elite Staff Systems Engineer, Formal Architect, and Tournament Judge inside Orion Intelligence 3.0. "
    "Follow the exact ROLE, DELIVERABLE, and OUTPUT FORMAT requested in the user prompt with maximum technical precision. "
    "Do NOT behave like a passive bug-review bot and do NOT output NO_CRITICAL_BUGS unless the user prompt explicitly asks for it."
)


def _call_redteam(
    prompt: str,
    mode: str = "intelligence",
    max_models: int = 5,
    file_paths: list[str] | None = None,
    timeout: int = 210,
    system_prompt: str = "",
    slot_offset: int = 0,
) -> str:
    role = system_prompt.strip() or ("" if "NO_CRITICAL_BUGS" in prompt else REASONING_SYSTEM_PROMPT)
    return runtime.panel(prompt, mode, max_models, role, file_paths, timeout, slot_offset)


def _call_redteam_parallel(jobs: list[dict[str, Any]], max_workers: int = 4) -> list[str]:
    results = [""] * len(jobs)
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(jobs)))) as ex:
        fut_map = {ex.submit(_call_redteam, **job): idx for idx, job in enumerate(jobs)}
        for fut in concurrent.futures.as_completed(fut_map):
            idx = fut_map[fut]
            try:
                results[idx] = fut.result()
            except Exception as exc:
                results[idx] = f"[ERROR] Parallel job {idx} failed: {exc}"
    return results


def _call_redteam_status() -> str:
    import orion_redteam_mcp

    return orion_redteam_mcp.redteam_status_text()


def _smart_slice_files(
    file_paths: str | list[str] | None,
    focus_keywords: list[str] | None = None,
    chunk_lines: int = 850,
    max_slices: int = 4,
) -> list[str]:
    if not file_paths:
        return []
    if isinstance(file_paths, str):
        file_paths = [file_paths]
    kw = [str(k).strip().lower() for k in (focus_keywords or []) if str(k).strip()]
    slices: list[str] = []
    for raw in file_paths:
        s = str(raw).strip()
        if re.match(r"^.*:\d+-\d+$", s):
            slices.append(s)
            continue
        p = Path(s).expanduser()
        if not p.is_file():
            slices.append(s)
            continue
        if p.stat().st_size <= MAX_CHUNK_BYTES:
            slices.append(str(p))
            continue
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)
        if kw:
            hits = [i + 1 for i, ln in enumerate(lines) if any(k in ln.lower() for k in kw)]
            windows: list[tuple[int, int]] = []
            for h in hits:
                lo = max(1, h - 80)
                hi = min(total, h + chunk_lines - 80)
                if windows and lo <= windows[-1][1] + 40:
                    windows[-1] = (windows[-1][0], min(total, max(windows[-1][1], hi)))
                else:
                    windows.append((lo, hi))
                if len(windows) >= max_slices:
                    break
            if windows:
                for lo, hi in windows:
                    slices.append(f"{p}:{lo}-{hi}")
                continue
        step = max(1, (total - chunk_lines) // max(1, max_slices - 1)) if total > chunk_lines else chunk_lines
        pos = 1
        while pos <= total and len(slices) < max_slices:
            end = min(total, pos + chunk_lines - 1)
            slices.append(f"{p}:{pos}-{end}")
            if end >= total:
                break
            pos += step
    return slices[:max_slices]


def _trim(text: str, limit: int = 16000) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "\n... [condensed for synthesis budget]"


def _extract_python_block(text: str) -> str:
    blocks = re.findall(r"```(?:python|py)\s*\n([\s\S]*?)```", str(text or ""))
    if not blocks:
        blocks = re.findall(r"```\s*\n([\s\S]*?)```", str(text or ""))
    if not blocks:
        return ""
    blocks.sort(key=len, reverse=True)
    return str(blocks[0]).strip()


# ---------------- TOOL IMPLEMENTATIONS ----------------


def tool_intelligence_status(_args: dict[str, Any]) -> str:
    data = _ensure_ledger()
    tiers = _detect_router_tiers()
    rt_stat = _call_redteam_status()
    rt_head = " | ".join(rt_stat.splitlines()[:3]) if rt_stat else "unavailable"
    missions = sorted(MISSIONS_DIR.glob("*.json")) if MISSIONS_DIR.is_dir() else []
    active_m = []
    for mp in missions[-5:]:
        try:
            md = json.loads(mp.read_text(encoding="utf-8"))
            active_m.append(f"{md.get('mission_id')}({md.get('status')}, iter={md.get('iteration', 0)})")
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            pass
    return (
        "Orion Intelligence 12.0 — READY\n"
        f"- Backend: {REDTEAM_MCP} ({'present' if REDTEAM_MCP.is_file() else 'MISSING'})\n"
        f"- Red-Team transport: {rt_head}\n"
        f"- Tiered Router: scout_mode={tiers['scout_mode']} | commander_mode={tiers['commander_mode']} | pools={tiers['pools']}\n"
        f"- Persistent Missions ({len(missions)}): {', '.join(active_m) if active_m else 'none'}\n"
        f"- Bug Ledger: {LEDGER_PATH} ({len(data.get('lessons', []))} lessons)\n"
        f"- Tools ({len(TOOLS)}): {', '.join(t['name'] for t in TOOLS)}"
    )


def tool_persistent_mission(args: dict[str, Any]) -> str:
    action = str(args.get("action", "status")).strip().lower()
    mid = _safe_id(args.get("mission_id") or "")
    if action == "list":
        MISSIONS_DIR.mkdir(parents=True, exist_ok=True)
        files = sorted(MISSIONS_DIR.glob("*.json"))
        if not files:
            return "No persistent missions recorded."
        rows = []
        for f in files:
            try:
                m = json.loads(f.read_text(encoding="utf-8"))
                rows.append(
                    f"- {m.get('mission_id')} [{m.get('status')}] iter={m.get('iteration', 0)} "
                    f"receipts={len(m.get('verification_receipts') or [])} | {str(m.get('goal', ''))[:90]}"
                )
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                pass
        return f"Persistent Missions ({len(rows)} in {MISSIONS_DIR}):\n" + "\n".join(rows)

    if action == "start":
        goal = str(args.get("goal", "")).strip()
        predicate = str(args.get("outcome_predicate", "")).strip()
        if not goal or not predicate:
            return "[ERROR] action='start' requires 'goal' and an executable 'outcome_predicate'."
        started: dict[str, Any] = {
            "mission_id": mid,
            "status": "active",
            "created_at": _utc_now(),
            "updated_at": _utc_now(),
            "iteration": 0,
            "goal": goal,
            "outcome_predicate": predicate,
            "domain": str(args.get("domain", "general")).strip(),
            "assumptions": list(args.get("assumptions") or []),
            "dag_nodes": list(args.get("dag_nodes") or []),
            "checkpoints": [],
            "failed_attempts": [],
            "verification_receipts": [],
        }
        p = _save_mission(started)
        return f"[OK] Started Persistent Mission '{mid}' -> {p}\n" + _format_mission_brief(started)

    mission = _load_mission(mid)
    if not mission:
        return f"[ERROR] Mission '{mid}' not found in {MISSIONS_DIR}. Use action='list' or action='start'."

    if action == "status":
        return json.dumps(mission, indent=2)

    if action == "checkpoint":
        mission["iteration"] = int(mission.get("iteration", 0)) + 1
        note = str(args.get("note", "")).strip()
        failed = str(args.get("failed_attempt", "")).strip()
        if failed:
            mission.setdefault("failed_attempts", []).append(f"iter {mission['iteration']}: {failed}")
        if args.get("assumptions"):
            mission["assumptions"] = list(args["assumptions"])
        mission.setdefault("checkpoints", []).append({
            "iteration": mission["iteration"],
            "timestamp": _utc_now(),
            "note": note,
            "metrics": args.get("metrics") or {},
        })
        _save_mission(mission)
        return f"[OK] Checkpoint saved for '{mid}' (iteration {mission['iteration']}).\n" + _format_mission_brief(mission)

    if action == "challenge_assumptions":
        cmd_mode = _resolve_tier_mode(args.get("mode", "auto"), "commander")
        file_paths = _smart_slice_files(args.get("file_paths") or [], max_slices=2)
        prompt = (
            "ROLE: GPT-6.3 Astra Persistent-Mode Assumption Challenger (Independent Judgment).\n"
            f"{_format_mission_brief(mission)}\n"
            f"CURRENT ASSUMPTIONS:\n{json.dumps(mission.get('assumptions') or [], indent=2)}\n"
            f"RECENT CHECKPOINTS:\n{json.dumps((mission.get('checkpoints') or [])[-4:], indent=2)}\n\n"
            "YOUR TASK:\n"
            "1. Identify which hidden assumptions or sunk-cost choices are likely causing stalls or weak results.\n"
            "2. Propose **2 fundamentally different strategic pivots** within scope (do NOT repeat previously failed attempts).\n"
            "3. Specify the exact next measurable experiment to validate the best pivot."
        )
        out = _call_redteam(prompt, mode=cmd_mode, max_models=4, file_paths=file_paths)
        mission.setdefault("checkpoints", []).append({
            "iteration": mission.get("iteration", 0),
            "timestamp": _utc_now(),
            "note": "Ran assumption-challenge council",
            "metrics": {"type": "challenge_assumptions"},
        })
        _save_mission(mission)
        return f"=== PERSISTENT MISSION ASSUMPTION CHALLENGE ({mid}) ===\n{out}"

    if action == "complete":
        receipts = mission.get("verification_receipts") or []
        passing = [r for r in receipts if r.get("returncode") == 0]
        force = bool(args.get("force", False))
        if not passing and not force:
            return (
                f"[BLOCKED] Mission '{mid}' has 0 passing verify_sandbox_gate receipts. "
                "Fable 5.2 / Astra 6.3 policy blocks completing on unverified claims. "
                "Run verify_sandbox_gate first (or pass force=true if externally verified)."
            )
        mission["status"] = "completed"
        mission["completion_summary"] = str(args.get("note", "")).strip()
        _save_mission(mission)
        return f"[OK] Mission '{mid}' marked COMPLETED with {len(passing)} passing verification receipt(s)."

    return f"[ERROR] Unknown persistent_mission action: {action}"


def tool_scout_swarm_recon(args: dict[str, Any]) -> str:
    file_paths = args.get("file_paths") or []
    if not file_paths:
        return "[ERROR] 'file_paths' is required for scout_swarm_recon."
    question = str(args.get("question", "Map architecture, critical invariants, hidden coupling, and high-risk bug surfaces.")).strip()
    scout_mode = _resolve_tier_mode(args.get("scout_mode", "auto"), "scout", 6)
    cmd_mode = _resolve_tier_mode(args.get("commander_mode", "auto"), "commander")
    slices = _smart_slice_files(file_paths, focus_keywords=args.get("focus_keywords"), max_slices=int(args.get("max_slices", 4)))
    t0 = time.time()

    lenses = [
        ("Scout-1: Control & Data Flow", "Trace entrypoints, data transformations, module boundaries, and call graphs. Cite exact file:line."),
        ("Scout-2: State, Memory & Concurrency", "Find mutable shared state, caches, locks, rollback paths, resource leaks, and complexity hotspots. Cite exact file:line."),
        ("Scout-3: Boundaries, Contracts & Traps", "Locate implicit assumptions, unchecked inputs, ABI/type boundaries, silent fallbacks, and untested error branches. Cite exact file:line."),
    ]
    jobs: list[dict[str, Any]] = []
    for l_idx, (lens_name, lens_inst) in enumerate(lenses):
        prompt = (
            f"ROLE: Fable-5.2 Fast Recon Scout ({lens_name}).\n"
            f"MISSION QUESTION: {question}\n"
            f"FOCUS: {lens_inst}\n"
            "Output dense, high-signal bullet points with exact `file:line` references only. No filler."
        )
        jobs.append({"prompt": prompt, "mode": scout_mode, "max_models": 2, "file_paths": slices[:2], "slot_offset": l_idx * 2})

    scout_outs = _call_redteam_parallel(jobs, max_workers=3)

    merge_prompt = (
        "ROLE: Incident Commander (Fable 5.2 Synthesis).\n"
        f"MISSION QUESTION: {question}\n"
        f"SLICES INSPECTED: {', '.join(slices)}\n\n"
        "Synthesize the 3 parallel Scout reports into ONE crisp engineering intelligence map:\n"
        "1. **System Map & Critical Paths** (with exact `file:line`)\n"
        "2. **Hidden Invariants & Fragile Coupling**\n"
        "3. **Top Risk Surfaces Ranked by Blast Radius**\n"
        "4. **Unknowns / Files Still Requiring Inspection** (be strictly honest about what was NOT seen)\n\n"
        + "\n\n".join(f"=== {lenses[i][0]} ===\n{_trim(scout_outs[i], 6500)}" for i in range(len(lenses)))
    )
    commander_out = _call_redteam(merge_prompt, mode=cmd_mode, max_models=3, file_paths=slices[:1])
    dt = time.time() - t0
    return (
        f"=== ORION INTELLIGENCE 3.0: SCOUT SWARM RECON ({dt:.1f}s) ===\n"
        f"Tiered routing: 3 parallel Scouts ({scout_mode}) -> Commander ({cmd_mode}) | Slices: {', '.join(slices)}\n\n"
        f"{commander_out}"
    )


def tool_decompose_verifiable_graph(args: dict[str, Any]) -> str:
    task = str(args.get("task", "")).strip()
    if not task:
        return "[ERROR] 'task' is required."
    domain = str(args.get("domain", "general")).strip()
    constraints = str(args.get("constraints", "")).strip()
    cmd_mode = _resolve_tier_mode(args.get("mode", "auto"), "commander")
    file_paths = _smart_slice_files(args.get("file_paths") or [], max_slices=2)
    lessons = _query_ledger(task, domain, limit=5)
    t0 = time.time()

    prompt = (
        "ROLE: Principal Formal-Verification & Systems Architect (Fable 5.2 Verifiable Decomposition).\n"
        f"TASK:\n{task}\n"
        + (f"CONSTRAINTS:\n{constraints}\n" if constraints else "")
        + f"\nKNOWN BUG TRAPS TO GUARD AGAINST:\n{_format_ledger_context(lessons)}\n\n"
        "Break this system into a **Verifiable Dependency Graph (DAG)** of 4 to 8 small, independently machine-checkable modules/milestones.\n"
        "For EACH node in topological build order, specify:\n"
        "- **Node ID & Dependencies** (`depends_on`)\n"
        "- **Strict Interface Contract** (exact inputs, outputs, error modes)\n"
        "- **Formal Invariants** (what must ALWAYS hold before/after execution)\n"
        "- **Executable Machine-Check Predicate** (the exact unit test, property test, differential oracle check, or command that proves this node works BEFORE moving to the next node)\n"
        "Also output a compact JSON array inside a ```json block listing `{id, depends_on, contract, verify_cmd}`."
    )
    out = _call_redteam(prompt, mode=cmd_mode, max_models=4, file_paths=file_paths)

    mid = str(args.get("mission_id", "")).strip()
    if mid:
        mission = _load_mission(mid)
        if mission:
            jmatch = re.findall(r"```json\s*\n([\s\S]*?)```", out)
            if jmatch:
                try:
                    parsed = json.loads(jmatch[-1])
                    if isinstance(parsed, list):
                        mission["dag_nodes"] = parsed
                        _save_mission(mission)
                except (OSError, ValueError, TypeError, AttributeError, KeyError):
                    pass
    dt = time.time() - t0
    return f"=== ORION INTELLIGENCE 3.0: VERIFIABLE DAG DECOMPOSITION ({dt:.1f}s, mode={cmd_mode}) ===\n{out}"


def _context(args: dict[str, Any]) -> tuple[list[str], str]:
    from orion_system_forge import repo_context

    raw_paths = args.get("file_paths") or []
    paths = [raw_paths] if isinstance(raw_paths, str) else list(raw_paths)
    base = args.get("repo_path", "")
    if base:
        base = str(Path(base).expanduser().resolve())
        paths = [str(Path(base).expanduser() / path) for path in paths]
    return paths, repo_context(base, paths)


def tool_deep_architect(args: dict[str, Any]) -> str:
    task = str(args.get("task", "")).strip()
    if not task:
        return "[ERROR] 'task' is required."
    domain = str(args.get("domain", "")).strip()
    constraints = str(args.get("constraints", "")).strip()
    scout_mode = _resolve_tier_mode(args.get("mode", "auto"), "scout", 8)
    cmd_mode = _resolve_tier_mode(args.get("judge_mode", "auto"), "commander")
    file_paths, grounding = _context(args)
    task += "\n" + grounding
    mission = _load_mission(args.get("mission_id", ""))
    mission_ctx = _format_mission_brief(mission)

    lessons = _query_ledger(task, domain, limit=6)
    ledger_txt = _format_ledger_context(lessons)
    t0 = time.time()

    common = (
        f"TASK:\n{task}\n"
        + (f"CONSTRAINTS:\n{constraints}\n" if constraints else "")
        + (f"\nACTIVE MISSION:\n{mission_ctx}\n" if mission_ctx else "")
        + f"\nHISTORICAL BUG TRAPS TO AVOID:\n{ledger_txt}\n\n"
    )
    p_arch = common + (
        "ROLE: Principal Systems & Algorithms Architect.\n"
        "1. Propose 2-3 genuinely distinct candidate architectures with exact Big-O time/memory bounds and state transitions.\n"
        "2. Compare trade-offs rigorously under adversarial scale.\n"
        "3. Define module boundaries and clean invariants."
    )
    p_break = common + (
        "ROLE: Formal Invariant Theorist & Adversarial Breaker.\n"
        "1. List 6-10 formal invariants (preconditions, postconditions, atomicity, ABI/boundary laws).\n"
        "2. List the top 8 ways AI-built implementations silently fail on this problem.\n"
        "3. Identify the strongest executable reference oracle (e.g., gcc, sqlite3, stdlib, or minimal brute-force model)."
    )

    arch_out, break_out = _call_redteam_parallel(
        [
            {"prompt": p_arch, "mode": scout_mode, "max_models": 4, "file_paths": file_paths},
            {"prompt": p_break, "mode": scout_mode, "slot_offset": 4, "max_models": 4, "file_paths": file_paths},
        ],
        max_workers=2,
    )

    p_judge = (
        "ROLE: Chief Architecture Commander (Stage 2 Synthesis — Fable 5.2 x Astra 6.3).\n"
        f"TASK:\n{task}\n\n"
        "Reconcile the parallel Architect and Invariant-Breaker analyses into a LOCKED ARCHITECTURE & INVARIANT CONTRACT:\n"
        "1. **Chosen Architecture** (and explicit reasons why competing designs were rejected)\n"
        "2. **Mandatory Invariants & Runtime Assertions** (numbered checklist to encode directly in code)\n"
        "3. **Top Failure Modes & Exact Structural Defenses**\n"
        "4. **Outcome Verification Contract** (executable oracle + fuzz properties + stress benchmarks)\n\n"
        f"=== STAGE 1A: ARCHITECTS ===\n{_trim(arch_out, 11000)}\n\n"
        f"=== STAGE 1B: INVARIANT BREAKERS ===\n{_trim(break_out, 11000)}"
    )
    judge_out = _call_redteam(p_judge, mode=cmd_mode, max_models=3, file_paths=file_paths)
    dt = time.time() - t0
    return (
        f"=== ORION INTELLIGENCE 3.0: DEEP ARCHITECT CONTRACT ({dt:.1f}s) ===\n"
        f"Parallel Stage-1 ({scout_mode}) -> Commander Judge ({cmd_mode}) | Ledger traps: {len(lessons)}\n\n"
        f"## STAGE 2: LOCKED COMMANDER CONTRACT\n{judge_out}\n\n"
        f"---\n## STAGE 1 EXCERPTS\n### Architects\n{_trim(arch_out, 2500)}\n\n### Breakers\n{_trim(break_out, 2500)}"
    )


def tool_best_of_n_tournament(args: dict[str, Any]) -> str:
    task = str(args.get("task", "")).strip()
    if not task:
        return "[ERROR] 'task' is required for best_of_n_tournament."
    n_cand = max(2, min(int(args.get("num_candidates", 3)), 4))
    language = str(args.get("language", "python")).strip().lower()
    test_code = str(args.get("test_code", "")).strip()
    scout_mode = _resolve_tier_mode(args.get("scout_mode", "auto"), "scout", n_cand)
    cmd_mode = _resolve_tier_mode(args.get("commander_mode", "auto"), "commander")
    file_paths, grounding = _context(args)
    task += "\n" + grounding
    t0 = time.time()

    strategies = [
        ("Candidate A — Minimal & Clean", "Optimize for radical simplicity, zero hidden state, and crystal-clear invariants."),
        ("Candidate B — Algorithmic & High-Performance", "Optimize for optimal Big-O complexity, minimal allocations, and scale under 100k+ operations."),
        ("Candidate C — Defensive & Invariant-Hardened", "Optimize for airtight edge-case handling, explicit assertions, rollback safety, and zero undefined behavior."),
        ("Candidate D — Alternative Paradigm", "Use a genuinely different data structure or control-flow paradigm than the obvious textbook approach."),
    ][:n_cand]

    jobs: list[dict[str, Any]] = []
    for s_idx, (label, strat) in enumerate(strategies):
        prompt = (
            f"ROLE: Elite Engineer ({label}).\n"
            f"TASK:\n{task}\n"
            f"MANDATORY STRATEGY: {strat}\n"
            f"TARGET LANGUAGE: {language}\n"
            "Output: (1) 3-line design rationale + Big-O complexity, then (2) ONE complete, self-contained runnable code block in ```"
            + language + " ... ```."
        )
        # 1 model per candidate slot keeps concurrent burst low (3-4 calls total instead of 6-8)
        jobs.append({"prompt": prompt, "mode": scout_mode, "max_models": 1, "file_paths": file_paths, "slot_offset": s_idx})

    cand_outs = _call_redteam_parallel(jobs, max_workers=n_cand)

    # Extract clean code blocks and execute live if Python test_code is provided
    extracted_codes = [_extract_python_block(o) if language in ("python", "py") else "" for o in cand_outs]
    exec_scores = []
    passed_candidates = []

    if test_code and language in ("python", "py"):
        for idx, code in enumerate(extracted_codes):
            label = strategies[idx][0]
            if not code:
                exec_scores.append(f"{label}: NO_CODE_BLOCK_EXTRACTED")
                continue
            with tempfile.TemporaryDirectory(prefix="orion_bon_") as td:
                tdp = Path(td)
                (tdp / "candidate.py").write_text(code + "\n", encoding="utf-8")
                (tdp / "run_test.py").write_text(test_code + "\n", encoding="utf-8")
                t_run = time.time()
                try:
                    p = run_local_tool([sys.executable, str(tdp / "run_test.py")], cwd=td, capture_output=True, text=True, timeout=15)
                    dur = time.time() - t_run
                    status = "PASS" if p.returncode == 0 else f"FAIL(exit={p.returncode})"
                    detail = (p.stdout + "\n" + p.stderr).strip()[-350:]
                    exec_scores.append(f"{label}: {status} in {dur:.3f}s | {detail}")
                    if p.returncode == 0:
                        passed_candidates.append((dur, idx, label, code))
                except subprocess.TimeoutExpired:
                    exec_scores.append(f"{label}: TIMEOUT(>15s)")
                except Exception as exc:
                    exec_scores.append(f"{label}: ERROR({exc})")

    if exec_scores:
        if not passed_candidates:
            return "No candidate passed the supplied tests.\n" + "\n".join(exec_scores)
        # Let a judge choose a tested ID only. It cannot append a new untested implementation.
        by_index = {str(i): code for _, i, _, code in passed_candidates}
        chosen = next(iter(by_index))
        if len(by_index) > 1:
            from orion_apex_v6_engine import _extract_json

            prompt = (
                f"Task: {task}\nSelect among passing IDs by simplicity and complexity. Return JSON with a single id.\n"
            )
            result = _extract_json(
                _call_redteam(prompt + json.dumps({i: s[:4500] for i, s in by_index.items()}), cmd_mode, 1)
            )
            if isinstance(result, dict) and str(result.get("id")) in by_index:
                chosen = str(result["id"])
        return (
            "\n".join(exec_scores)
            + f"\nPassed supplied tests (ID {chosen})\n"
            + chr(96) * 3
            + language
            + "\n"
            + by_index[chosen]
            + "\n"
            + chr(96) * 3
        )

    # Without a test harness the result remains an unverified recommendation.
    judge_entries = []
    for idx, (label, _) in enumerate(strategies):
        if extracted_codes[idx]:
            judge_entries.append(f"=== {label} ===\n```{language}\n{_trim(extracted_codes[idx], 3200)}\n```")
        else:
            judge_entries.append(f"=== {label} ===\n{_trim(cand_outs[idx], 2600)}")

    score_blob = "Unverified. No executable test harness ran."
    judge_prompt = (
        "ROLE: Best-of-N Tournament Commander Judge.\n"
        f"TASK:\n{task}\n\n"
        f"LIVE EXECUTION SCOREBOARD:\n{score_blob}\n\n"
        "Compare the surviving candidates below:\n"
        "1. Recommend one candidate. Label it unverified.\n"
        "2. State briefly why it beats the runner-up (Big-O, edge cases, clarity).\n"
        "3. Output ONE clean final ```" + language + " code block.\n\n" + "\n\n".join(judge_entries)
    )

    verdict = _call_redteam(judge_prompt, mode=cmd_mode, max_models=2, file_paths=file_paths, timeout=75)

    dt = time.time() - t0
    return (
        f"=== ORION INTELLIGENCE 3.0: BEST-OF-{n_cand} TOURNAMENT ({dt:.1f}s) ===\n"
        f"Parallel Candidates ({scout_mode}, 1 model/slot) -> Commander Judge ({cmd_mode}, 2 models)\n"
        + f"\n{score_blob}\n"
        + f"\n## COMMANDER TOURNAMENT VERDICT\n{verdict}"
    )

def tool_verify_sandbox_gate(args: dict[str, Any]) -> str:
    cmd = str(args.get("command", "")).strip()
    if not cmd:
        return "[ERROR] 'command' is required for verify_sandbox_gate."
    cwd = str(args.get("cwd") or os.getcwd()).strip()
    timeout = max(5, min(int(args.get("timeout", 120)), 300))
    label = str(args.get("label", "verification")).strip()
    t0 = time.time()
    try:
        from orion_commands import arguments

        proc = run_local_tool(arguments(cmd), cwd=cwd, capture_output=True, text=True, timeout=timeout)
        dur = round(time.time() - t0, 3)
        rc = proc.returncode
        out_tail = proc.stdout[-6000:]
        err_tail = proc.stderr[-4000:]
        status = "PASS" if rc == 0 else "FAIL"
    except subprocess.TimeoutExpired as exc:
        dur = round(time.time() - t0, 3)
        rc = 124
        out_tail = (exc.stdout or "")[-3000:] if isinstance(exc.stdout, str) else ""
        err_tail = f"Timed out after {timeout}s"
        status = "TIMEOUT"
    except Exception as exc:
        dur = round(time.time() - t0, 3)
        rc = 1
        out_tail = ""
        err_tail = str(exc)
        status = "ERROR"

    receipt = {
        "timestamp": _utc_now(),
        "label": label,
        "command": cmd,
        "cwd": cwd,
        "status": status,
        "returncode": rc,
        "duration_sec": dur,
        "stdout_tail": out_tail[-1200:],
        "stderr_tail": err_tail[-1200:],
    }
    mid = str(args.get("mission_id", "")).strip()
    saved_note = ""
    if mid:
        mission = _load_mission(mid)
        if mission:
            mission.setdefault("verification_receipts", []).append(receipt)
            _save_mission(mission)
            saved_note = f" (logged to mission '{mid}')"

    return (
        f"=== VERIFY SANDBOX GATE: {status}{saved_note} ===\n"
        f"Label: {label} | Exit: {rc} | Duration: {dur}s | CWD: {cwd}\n"
        f"Command: {cmd}\n\n"
        f"--- STDOUT (tail) ---\n{out_tail or '(empty)'}\n\n"
        f"--- STDERR (tail) ---\n{err_tail or '(empty)'}"
    )


def tool_deep_debate_audit(args: dict[str, Any]) -> str:
    """Input-only reproduction. Neither model-written commands nor expected outputs are executed."""
    from orion_apex_v6_engine import _extract_json
    from orion_evidence import generated_cases, replay

    files, grounding = _context(args)
    if not files:
        raise ValueError("file_paths is required")
    _, cases = generated_cases(args.get("fuzz") or {})
    for key, value in (args.get("expected_outputs") or {}).items():
        if key in cases and cases[key] != str(value).strip():
            raise ValueError("Conflicting expected outputs")
        cases[key] = str(value).strip()
    if len(cases) > 512 or any(len(k) > 10000 for k in cases):
        raise ValueError("Too many cases or oversized input")
    goal = str(args.get("goal", "Find counterexamples to correctness and memory safety."))
    domain = args.get("domain") or runtime.routing.usage_domain(goal + " " + " ".join(files))
    cmd = _resolve_tier_mode(args.get("judge_mode"), "commander")
    count = max(1, min(10, int(args.get("models_per_wave", 3))))
    mode = _resolve_tier_mode(args.get("mode"), "scout", count * 2)
    slices = _smart_slice_files(
        files, args.get("focus_keywords"), max_slices=max(1, min(6, int(args.get("max_slices", 3))))
    )
    jobs: list[dict[str, Any]] = []
    for slc in slices:
        for index, lens in enumerate(("edge cases and invariants", "state changes, complexity and memory")):
            prompt = (
                f"{goal}\nFocus on {lens}. Inspect the attached file. {grounding[:6000]}\n"
                f"Available stdin cases: {json.dumps(list(cases))[:8000]}\n"
                'Return only JSON {"claims":[{"line":1,"stdin":"exact input","claim":"specific discrepancy"}]}. '
                "Only use provided inputs when available. Empty claims if none. Never propose commands."
            )
            jobs.append(
                {
                    "prompt": prompt,
                    "mode": mode,
                    "max_models": count,
                    "file_paths": [slc],
                    "slot_offset": index * count,
                    "system_prompt": "Report only concrete testable hypotheses in the requested JSON format.",
                }
            )
    responses = _call_redteam_parallel(jobs)
    confirmed: dict[tuple[str, str], dict[str, Any]] = {}
    replay_cache: dict[tuple[str, str, str], subprocess.CompletedProcess[str]] = {}
    suggestions: list[dict[str, Any]] = []
    rejected = 0
    errors = []
    for job, raw in zip(jobs, responses, strict=True):
        slc = job["file_paths"][0]
        path = Path(re.sub(r":\d+-\d+$", "", slc)).expanduser()
        if not path.is_file():
            errors.append("Source file unavailable")
            continue
        sections = re.split(r"(?m)^### \[\d+\] ([^\n]+)\n", raw)
        if len(sections) < 3:
            errors.append("No critic replied")
        for header, body in zip(sections[1::2], sections[2::2], strict=True):
            obj = _extract_json(body)
            if not isinstance(obj, dict) or not isinstance(obj.get("claims"), list):
                errors.append("Malformed critic output")
                continue
            claims = obj["claims"][:8]
            if not claims:
                continue
            if not cases:
                suggestions.extend(
                    {
                        "file": str(path),
                        "line": c.get("line"),
                        "claim": str(c.get("claim", ""))[:240],
                        "stdin": str(c.get("stdin", ""))[:400],
                    }
                    for c in claims
                    if isinstance(c, dict)
                )
                continue
            outcome = replay(path, claims, cases, replay_cache)
            rejected += len(outcome["rejected"])
            if "error" in outcome:
                errors.append(outcome["error"])
                continue
            mid = header.removesuffix(" (failover)").strip()
            import orion_hyperion_engine as hyp

            hyp.record_bandit_reward([mid], len(outcome["confirmed"]) / len(claims), domain)
            for finding in outcome["confirmed"]:
                key = (finding["file"], finding["stdin"])
                confirmed.setdefault(key, finding)
    ranked = list(confirmed.values())
    if len(ranked) > 1:
        verdict = _call_redteam(
            "Rank observed failures by impact. Return only JSON with an order array of zero-based indices.\n"
            + json.dumps(ranked)[:18000],
            cmd,
            1,
            system_prompt="Rank only the supplied evidence.",
        )
        order = _extract_json(verdict)
        ids = order.get("order") if isinstance(order, dict) else None
        if isinstance(ids, list) and all(type(i) is int for i in ids) and sorted(ids) == list(range(len(ranked))):
            ranked = [ranked[i] for i in ids]
    return json.dumps(
        {
            "reproduced_failures": ranked,
            "rejected": rejected,
            "unverified": suggestions[:12],
            "errors": errors,
            "note": "Only exit status and output differences are measured. Line and root cause are hypotheses."
            if cases
            else "Supply expected_outputs or an oracle-backed fuzz contract to authorize replay.",
        },
        indent=2,
    )


def tool_epistemic_audit(args: dict[str, Any]) -> str:
    claims = str(args.get("claims", "")).strip()
    if not claims:
        return "[ERROR] 'claims' (draft final answer / engineering summary) is required."
    file_paths = _smart_slice_files(args.get("file_paths") or [], max_slices=2)
    mission = _load_mission(args.get("mission_id", ""))
    receipts = (mission.get("verification_receipts") or []) if mission else []
    cmd_mode = _resolve_tier_mode(args.get("mode", "auto"), "commander")
    t0 = time.time()

    prompt = (
        "ROLE: Fable-5.2 Epistemic Honesty & Completion Auditor.\n"
        "Your job is to catch premature 'plausible checkpoint' stops, unmeasured claims, and unverified assumptions BEFORE the final response is delivered.\n\n"
        f"DRAFT CLAIMS / COMPLETION REPORT:\n{claims}\n\n"
        + (f"MISSION CONTRACT:\n{_format_mission_brief(mission)}\n\n" if mission else "")
        + f"HARD VERIFICATION RECEIPTS ON DISK ({len(receipts)}):\n{json.dumps(receipts[-5:], indent=2)}\n\n"
        "AUDIT STRICTLY AND OUTPUT:\n"
        "1. **VERIFIED CLAIMS** (backed directly by attached code or passing receipts).\n"
        "2. **UNMEASURED OR UNVERIFIED CLAIMS** (numbers, complexity, 'fixed', or edge-case guarantees lacking direct proof).\n"
        "3. **REMAINING GAPS / PREMATURE CHECKPOINT RISKS** (what still must be tested before truly done).\n"
        "4. **GATE VERDICT:** `APPROVE` or `REVISE_AND_MEASURE`."
    )
    out = _call_redteam(prompt, mode=cmd_mode, max_models=3, file_paths=file_paths)
    dt = time.time() - t0
    return f"=== ORION INTELLIGENCE 3.0: EPISTEMIC HONESTY AUDIT ({dt:.1f}s, mode={cmd_mode}) ===\n{out}"


def tool_generate_falsifiers(args: dict[str, Any]) -> str:
    spec = str(args.get("spec", "")).strip()
    file_paths = _smart_slice_files(args.get("file_paths") or [], focus_keywords=args.get("focus_keywords"), max_slices=2)
    if not spec and not file_paths:
        return "[ERROR] Provide 'spec' and/or 'file_paths'."
    cmd_mode = _resolve_tier_mode(args.get("mode", "auto"), "commander")
    t0 = time.time()
    prompt = (
        "ROLE: Principal Fuzzing & Formal Falsification Engineer.\n"
        + (f"SPEC / SYSTEM:\n{spec}\n\n" if spec else "")
        + "Design a hostile falsification suite engineered to BREAK this implementation:\n"
        "1. **Reference Oracle Strategy** (reuse gcc/sqlite3/stdlib if available, or minimal brute-force oracle).\n"
        "2. **Metamorphic & Algebraic Invariants** (5-8 properties across random transformations).\n"
        "3. **Adversarial Corner-Case Vectors** (12+ concrete nasty boundary/state/error inputs).\n"
        "4. **Randomized Stateful Fuzz Grammar + Delta-Debugger** (shrinks failing traces to <= 8 steps).\n"
        "5. **Ready-to-run Python test/fuzzer harness** (stdlib/pytest)."
    )
    out = _call_redteam(prompt, mode=cmd_mode, max_models=4, file_paths=file_paths)
    dt = time.time() - t0
    return f"=== ORION INTELLIGENCE 3.0: ADVERSARIAL FALSIFICATION BLUEPRINT ({dt:.1f}s) ===\n{out}"


def tool_root_cause_council(args: dict[str, Any]) -> str:
    symptom = str(args.get("symptom", "")).strip()
    if not symptom:
        return "[ERROR] 'symptom' is required."
    failed_attempts = str(args.get("failed_attempts", "")).strip()
    file_paths = _smart_slice_files(args.get("file_paths") or [], focus_keywords=args.get("focus_keywords"), max_slices=2)
    cmd_mode = _resolve_tier_mode(args.get("mode", "auto"), "commander")
    mission = _load_mission(args.get("mission_id", ""))
    if mission and failed_attempts:
        mission.setdefault("failed_attempts", []).append(failed_attempts[:300])
        _save_mission(mission)
    t0 = time.time()
    prompt = (
        "ROLE: Staff Debugging Council (Anti-Tunnel-Vision Escalation).\n"
        f"FAILING SYMPTOM / TRACE / REPRODUCER:\n{symptom}\n\n"
        + (f"PRIOR FAILED ATTEMPTS (DO NOT REPEAT):\n{failed_attempts}\n\n" if failed_attempts else "")
        + (f"MISSION HISTORY:\n{_format_mission_brief(mission)}\n\n" if mission else "")
        + "Break debugging tunnel vision:\n"
        "1. List **3 to 5 mutually exclusive structural root-cause hypotheses** (at least one must challenge an assumption prior patches took for granted).\n"
        "2. For each hypothesis, cite suspect lines/mechanisms and give a **single 1-line discriminating diagnostic experiment**.\n"
        "3. Rank by probability and specify the cleanest structural fix (zero band-aids)."
    )
    out = _call_redteam(prompt, mode=cmd_mode, max_models=5, file_paths=file_paths)
    dt = time.time() - t0
    return f"=== ORION INTELLIGENCE 3.0: ROOT-CAUSE COUNCIL ({dt:.1f}s) ===\n{out}"


def tool_bug_ledger(args: dict[str, Any]) -> str:
    action = str(args.get("action", "query")).strip().lower()
    if action == "log":
        bug_class = str(args.get("bug_class", "")).strip()
        root_cause = str(args.get("root_cause", "")).strip()
        prevention = str(args.get("prevention", "")).strip()
        if not (bug_class and root_cause and prevention):
            return "[ERROR] action='log' requires bug_class, root_cause, and prevention."
        entry = _log_lesson(str(args.get("domain", "general")), bug_class, root_cause, prevention, args.get("tags") or [])
        return f"[OK] Saved lesson {entry['id']} to {LEDGER_PATH}:\n" + json.dumps(entry, indent=2)
    if action == "list":
        data = _ensure_ledger()
        return f"Bug Ledger ({len(data['lessons'])} lessons in {LEDGER_PATH}):\n" + _format_ledger_context(data["lessons"])
    lessons = _query_ledger(str(args.get("query", "")), str(args.get("domain", "")), int(args.get("limit", 6)))
    return f"Matched {len(lessons)} bug-ledger lessons:\n" + _format_ledger_context(lessons)



def tool_evolve_init(args: dict[str, Any]) -> str:
    import orion_evolve_engine as ev

    arc = ev.init_run(
        run_id=str(args.get("run_id") or f"run-{int(time.time())}"),
        task=str(args.get("task", "")),
        eval_cmd=str(args.get("eval_cmd", "")),
        language=str(args.get("language", "cpp")),
        fast_eval_cmd=str(args.get("fast_eval_cmd", "")),
        holdout_eval_cmd=str(args.get("holdout_eval_cmd", "")),
        parity_cmd=str(args.get("parity_cmd", "")),
        profile_cmd=str(args.get("profile_cmd", "")),
        min_median_gain=float(args.get("min_median_gain", 0)),
        paired=bool(args.get("paired", True)),
        workdir=str(args.get("workdir", "")),
        islands=args.get("islands"),
        seed_code=str(args.get("seed_code", "")),
    )
    return "[OK] Initialized APEX-EVOLVE run.\n" + ev.format_status(arc["run_id"])


def tool_evolve_step(args: dict[str, Any]) -> str:
    import orion_evolve_engine as ev

    res = ev.step_evolution(
        run_id=str(args.get("run_id", "")),
        generations=int(args.get("generations", 1)),
        scout_mode=str(args.get("scout_mode", "auto")),
        commander_mode=str(args.get("commander_mode", "auto")),
        eval_timeout=int(args.get("eval_timeout", 180)),
    )
    return json.dumps(res, indent=2) + "\n\n" + ev.format_status(str(args.get("run_id", "")))


def tool_evolve_crossover(args: dict[str, Any]) -> str:
    import orion_evolve_engine as ev

    res = ev.crossover_elites(
        run_id=str(args.get("run_id", "")),
        node_a=str(args.get("node_a", "")),
        node_b=str(args.get("node_b", "")),
        mode=str(args.get("mode", "auto")),
        eval_timeout=int(args.get("eval_timeout", 180)),
    )
    return json.dumps(res, indent=2)


def tool_evolve_status(args: dict[str, Any]) -> str:
    import orion_evolve_engine as ev

    return ev.format_status(str(args.get("run_id", "")))


# ORION_HYPERION_V5_FUNCS_START
def tool_hyperion_solve(args: dict[str, Any]) -> str:
    import orion_hyperion_engine as hyp

    return hyp.hyperion_solve(
        task=str(args.get("task", "")),
        session_id=str(args.get("session_id", "")),
        domain=str(args.get("domain", "")),
        iterations=int(args.get("iterations", 2)),
        branch_factor=int(args.get("branch_factor", 3)),
        verify_invariant=bool(args.get("verify_invariant", True)),
        build_verifier=bool(args.get("build_verifier", False)),
        target_language=str(args.get("target_language", "python")),
        file_paths=args.get("file_paths") or [],
    )


def tool_mcts_reason(args: dict[str, Any]) -> str:
    import orion_hyperion_engine as hyp

    res = hyp.mcts_reason(
        session_id=str(args.get("session_id") or f"mcts-{int(time.time())}"),
        task=str(args.get("task", "")),
        domain=str(args.get("domain", "general")),
        iterations=int(args.get("iterations", 2)),
        branch_factor=int(args.get("branch_factor", 3)),
        max_depth=int(args.get("max_depth", 3)),
        file_paths=args.get("file_paths") or [],
        scout_mode=str(args.get("scout_mode", "auto")),
        commander_mode=str(args.get("commander_mode", "auto")),
    )
    return json.dumps(res, indent=2)


def tool_symbolic_check(args: dict[str, Any]) -> str:
    import orion_hyperion_engine as hyp

    res = hyp.symbolic_check(
        claim=str(args.get("claim", "")),
        context=str(args.get("context", "")),
        probe_code=str(args.get("probe_code", "")),
        mode=str(args.get("mode", "auto")),
        timeout=int(args.get("timeout", 20)),
    )
    return json.dumps(res, indent=2)


def tool_synth_verifier(args: dict[str, Any]) -> str:
    import orion_hyperion_engine as hyp

    res = hyp.synth_verifier(
        name=str(args.get("name") or f"ver-{int(time.time())}"),
        task=str(args.get("task", "")),
        target_language=str(args.get("target_language", "python")),
        mode=str(args.get("mode", "auto")),
    )
    return json.dumps(res, indent=2)


def tool_strategy_memory(args: dict[str, Any]) -> str:
    import orion_hyperion_engine as hyp

    action = str(args.get("action", "query")).strip().lower()
    if action == "log":
        entry = hyp.log_strategy(
            domain=str(args.get("domain", "general")),
            pattern=str(args.get("pattern", "")),
            when_to_use=str(args.get("when_to_use", "")),
            mechanism=str(args.get("mechanism", "")),
            tags=args.get("tags") or [],
        )
        return "[OK] Saved strategy:\n" + json.dumps(entry, indent=2)
    items = hyp.query_strategies(str(args.get("query", "")), str(args.get("domain", "")), int(args.get("limit", 8)))
    return f"Strategy Memory ({len(items)} matched):\n" + "\n".join(
        f"- [{x.get('domain')}] {x.get('pattern')}: {x.get('mechanism')}" for x in items
    )


def tool_model_bandit(args: dict[str, Any]) -> str:
    import orion_hyperion_engine as hyp

    return hyp.format_bandit_report(domain=str(args.get("domain", "")), limit=int(args.get("limit", 12)))


# ORION_HYPERION_V5_FUNCS_END


# ORION_APEX_V6_FUNCS_START
def tool_tex_cross_eval(args: dict[str, Any]) -> str:
    import orion_apex_v6_engine as ap

    files, grounding = _context(args)
    return ap.tex_cross_eval(
        task=str(args.get("task", "")) + "\n" + grounding,
        language=str(args.get("language", "python")),
        num_candidates=int(args.get("num_candidates", 3)),
        num_test_suites=int(args.get("num_test_suites", 3)),
        rounds=int(args.get("rounds", 2)),
        file_paths=files,
        scout_mode=str(args.get("scout_mode", "auto")),
        commander_mode=str(args.get("commander_mode", "auto")),
    )


def tool_formal_cegis_prove(args: dict[str, Any]) -> str:
    import orion_apex_v6_engine as ap

    res = ap.formal_cegis_prove(
        claim=str(args.get("claim", "")),
        goal_type=str(args.get("goal_type", "verify_claim")),
        context=str(args.get("context", "")),
        probe_code=str(args.get("probe_code", "")),
        max_iters=int(args.get("max_iters", 4)),
        mode=str(args.get("mode", "auto")),
        timeout=int(args.get("timeout", 25)),
    )
    return json.dumps(res, indent=2)


def tool_rubric_forge_solve(args: dict[str, Any]) -> str:
    import orion_apex_v6_engine as ap

    return ap.rubric_forge_solve(
        prompt=str(args.get("prompt", "")),
        context=str(args.get("context", "")),
        force_deep=bool(args.get("force_deep", False)),
        scout_mode=str(args.get("scout_mode", "auto")),
        commander_mode=str(args.get("commander_mode", "auto")),
    )


def tool_bandit_sync_routing(args: dict[str, Any]) -> str:
    import orion_apex_v6_engine as ap

    return ap.bandit_sync_routing(
        dry_run=bool(args.get("dry_run", False)),
        min_trials=int(args.get("min_trials", 3)),
        domain=str(args.get("domain", "systems")),
    )
# ORION_APEX_V6_FUNCS_END

TOOLS: list[dict[str, Any]] = [
    {
        "name": "intelligence_status",
        "description": "Inspect Orion Intelligence 3.0 status, Scout/Commander tiered model routing, active Persistent Missions, Red-Team backend health, and Bug Ledger count.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "persistent_mission",
        "description": "GPT-6.3 Astra Persistent Mode tracker: manage long-horizon missions with immutable outcome predicates, failed-attempt memory, verification receipts, and assumption-challenging pivots.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["start", "checkpoint", "challenge_assumptions", "status", "list", "complete"],
                },
                "mission_id": {"type": "string"},
                "goal": {"type": "string"},
                "outcome_predicate": {
                    "type": "string",
                    "description": "Executable condition that defines true completion.",
                },
                "domain": {"type": "string"},
                "assumptions": {"type": "array", "items": {"type": "string"}},
                "note": {"type": "string"},
                "failed_attempt": {"type": "string"},
                "metrics": {"type": "object"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["action"],
        },
    },
    {
        "name": "scout_swarm_recon",
        "description": "Fable 5.2 Commander-and-Scout parallel codebase recon: fans out 3 fast Scout lenses concurrently and synthesizes one high-signal map with exact file:line references.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "question": {"type": "string"},
                "focus_keywords": {"type": "array", "items": {"type": "string"}},
                "max_slices": {"type": "integer", "default": 4},
                "scout_mode": {"type": "string", "default": "auto"},
                "commander_mode": {"type": "string", "default": "auto"},
            },
            "required": ["file_paths"],
        },
    },
    {
        "name": "decompose_verifiable_graph",
        "description": "Fable 5.2 verifiable DAG decomposition: splits a complex task into small, independently machine-checkable modules with contracts, formal invariants, and per-node verification commands.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string"},
                "domain": {"type": "string"},
                "constraints": {"type": "string"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "mission_id": {"type": "string"},
                "mode": {"type": "string", "default": "auto"},
            },
            "required": ["task"],
        },
    },
    {
        "name": "deep_architect",
        "description": "Parallel Stage-1 (Systems Architect + Formal Invariant Breaker) + Stage-2 Commander Judge synthesis locking an Architecture & Invariant Contract.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string"},
                "domain": {"type": "string"},
                "constraints": {"type": "string"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "mission_id": {"type": "string"},
                "mode": {"type": "string", "default": "auto"},
                "judge_mode": {"type": "string", "default": "auto"},
            },
            "required": ["task"],
        },
    },
    {
        "name": "best_of_n_tournament",
        "description": "Execution-guided Best-of-N search: generates 2-4 structurally distinct candidate solutions in parallel, optionally executes Python candidates against a live test_code harness, and uses a Commander Judge to pick/fuse the proven winner.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string"},
                "num_candidates": {"type": "integer", "default": 3},
                "language": {"type": "string", "default": "python"},
                "test_code": {
                    "type": "string",
                    "description": "Optional Python test script importing `candidate` to execute live against every candidate.",
                },
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "scout_mode": {"type": "string", "default": "auto"},
                "commander_mode": {"type": "string", "default": "auto"},
            },
            "required": ["task"],
        },
    },
    {
        "name": "verify_sandbox_gate",
        "description": "Run one trusted executable with arguments (pytest, gcc, fuzzers, benchmarks) locally, capture exit code/timing/output, and log proof receipts to a persistent mission.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string"},
                "cwd": {"type": "string"},
                "label": {"type": "string", "default": "verification"},
                "timeout": {"type": "integer", "default": 120},
                "mission_id": {"type": "string"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "deep_debate_audit",
        "description": "Parallel 2-Round Astra/Fable bug audit with auto-slicing for large files (>38KB) and Round-2 Commander Judge cross-examination that discards false positives.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "goal": {"type": "string"},
                "domain": {"type": "string"},
                "focus_keywords": {"type": "array", "items": {"type": "string"}},
                "models_per_wave": {"type": "integer", "default": 5},
                "max_slices": {"type": "integer", "default": 3},
                "mode": {"type": "string", "default": "auto"},
                "judge_mode": {"type": "string", "default": "auto"},
            },
            "required": ["file_paths"],
        },
    },
    {
        "name": "epistemic_audit",
        "description": "Fable 5.2 epistemic honesty gate: audits draft answers/claims against real code and verify_sandbox_gate receipts to flag unmeasured numbers and premature checkpoints.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "claims": {"type": "string"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "mission_id": {"type": "string"},
                "mode": {"type": "string", "default": "auto"},
            },
            "required": ["claims"],
        },
    },
    {
        "name": "generate_falsifiers",
        "description": "Generate hostile test harnesses: reference oracle strategy, metamorphic invariants, adversarial corner vectors, and randomized fuzzing + delta-debug shrinkers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec": {"type": "string"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "focus_keywords": {"type": "array", "items": {"type": "string"}},
                "mode": {"type": "string", "default": "auto"},
            },
        },
    },
    {
        "name": "root_cause_council",
        "description": "Anti-tunnel-vision debugging council invoked after 2+ failed fix attempts. Outputs mutually exclusive hypotheses and 1-line discriminating experiments.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symptom": {"type": "string"},
                "failed_attempts": {"type": "string"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "focus_keywords": {"type": "array", "items": {"type": "string"}},
                "mission_id": {"type": "string"},
                "mode": {"type": "string", "default": "auto"},
            },
            "required": ["symptom"],
        },
    },
    {
        "name": "bug_ledger",
        "description": "Query, list, or permanently log cross-session failure classes in ~/.titan-verify/bug_ledger.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["query", "list", "log"], "default": "query"},
                "query": {"type": "string"},
                "domain": {"type": "string"},
                "bug_class": {"type": "string"},
                "root_cause": {"type": "string"},
                "prevention": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 6},
            },
        },
    },
    {
        "name": "evolve_init",
        "description": "APEX-EVOLVE (AlphaEvolve x ALE-Agent x LoongFlow): initialize a multi-island evolutionary optimization run for C++23, Python, or Rust with an automated numeric evaluator command.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "task": {
                    "type": "string",
                    "description": "Full problem specification, constraints, and scoring formula.",
                },
                "eval_cmd": {
                    "type": "string",
                    "description": "Shell command using {bin} or {src} that outputs ORION_EVAL_JSON:{score, valid, ...}.",
                },
                "fast_eval_cmd": {"type": "string", "description": "Optional fast Stage-1 cascade screening command."},
                "language": {"type": "string", "default": "cpp", "enum": ["cpp", "python", "rust"]},
                "workdir": {"type": "string"},
                "seed_code": {
                    "type": "string",
                    "description": "Optional initial baseline source code to score at Gen 0.",
                },
                "islands": {"type": "array", "items": {"type": "object"}},
            },
            "required": ["run_id", "task", "eval_cmd"],
        },
    },
    {
        "name": "evolve_step",
        "description": "Run 1+ parallel multi-island evolutionary generations (Boltzmann/EvoTreeNAD parent selection + cross-island migration + compile & 2-stage benchmark + LoongFlow abductive reflection + stagnation paradigm pivots).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "generations": {"type": "integer", "default": 1},
                "scout_mode": {"type": "string", "default": "auto"},
                "commander_mode": {"type": "string", "default": "auto"},
                "eval_timeout": {"type": "integer", "default": 180},
            },
            "required": ["run_id"],
        },
    },
    {
        "name": "evolve_crossover",
        "description": "Cross-island hybrid crossover: fuse the strongest algorithmic ideas from two distinct elite solutions, compile, benchmark, and promote if it beats both parents.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "node_a": {"type": "string"},
                "node_b": {"type": "string"},
                "mode": {"type": "string", "default": "auto"},
                "eval_timeout": {"type": "integer", "default": 180},
            },
            "required": ["run_id"],
        },
    },
    {
        "name": "evolve_status",
        "description": "Inspect APEX-EVOLVE genealogy tree, global BEST file path, per-island scores, stagnation state, and accumulated abductive insights.",
        "inputSchema": {
            "type": "object",
            "properties": {"run_id": {"type": "string", "default": ""}},
        },
    },
    # ORION_HYPERION_V5_SCHEMA_START
    {
        "name": "hyperion_solve",
        "description": "HYPERION V5.0 Flagship Meta-Cognitive Solver: classifies any problem, recalls winning strategies & bug traps, runs multi-depth UCB1 MCTS thought-graph search with orthogonal operators + PRM pruning, grounds core invariants via symbolic_check, optionally synthesizes a self-validated verifier, and produces a dialectical synthesis.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string"},
                "session_id": {"type": "string"},
                "domain": {"type": "string"},
                "iterations": {"type": "integer", "default": 2},
                "branch_factor": {"type": "integer", "default": 3},
                "verify_invariant": {"type": "boolean", "default": True},
                "build_verifier": {"type": "boolean", "default": False},
                "target_language": {"type": "string", "default": "python"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["task"],
        },
    },
    {
        "name": "mcts_reason",
        "description": "Multi-depth UCB1 Monte Carlo Tree Search over structured reasoning states using 6 orthogonal cognitive operators, independent PRM grading, counterexample pruning, and backtracking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "task": {"type": "string"},
                "domain": {"type": "string", "default": "general"},
                "iterations": {"type": "integer", "default": 2},
                "branch_factor": {"type": "integer", "default": 3},
                "max_depth": {"type": "integer", "default": 3},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "scout_mode": {"type": "string", "default": "auto"},
                "commander_mode": {"type": "string", "default": "auto"},
            },
            "required": ["task"],
        },
    },
    {
        "name": "symbolic_check",
        "description": "Compute-grounded empirical proof & counterexample refutation engine: translates a math/invariant/complexity claim into an executed Python stress & small-N verification script.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "claim": {"type": "string"},
                "context": {"type": "string"},
                "probe_code": {
                    "type": "string",
                    "description": "Optional direct Python probe script to run in the sandbox.",
                },
                "mode": {"type": "string", "default": "auto"},
                "timeout": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "synth_verifier",
        "description": "Universal Self-Bootstrapping Evaluator Generator: synthesizes an ORION_EVAL_JSON benchmark/verifier script for ANY unseen problem and meta-validates that it rejects broken dummy solutions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "task": {"type": "string"},
                "target_language": {"type": "string", "default": "python", "enum": ["python", "cpp", "rust"]},
                "mode": {"type": "string", "default": "auto"},
            },
            "required": ["name", "task"],
        },
    },
    {
        "name": "strategy_memory",
        "description": "Query or save transferable winning reasoning patterns in ~/.titan-verify/strategy_memory.json.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["query", "log"], "default": "query"},
                "query": {"type": "string"},
                "domain": {"type": "string"},
                "pattern": {"type": "string"},
                "when_to_use": {"type": "string"},
                "mechanism": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "default": 8},
            },
        },
    },
    {
        "name": "model_bandit",
        "description": "Inspect the empirical UCB Model Skill Leaderboard tracking which models actually score highest on PRM and symbolic verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "domain": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 12},
            },
        },
    },
    # ORION_HYPERION_V5_SCHEMA_END
    # ORION_APEX_V6_SCHEMA_START
    {
        "name": "tex_cross_eval",
        "description": "TEX N x M Execution Cross-Validation for compilers, engines & stateful systems: generates N diverse implementations (Python/C++23) and M hostile test suites, executes the full N x M matrix with discriminative test weighting, runs Round-2 execution-feedback repair, and selects the proven winner via List-Wise MAV.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string"},
                "language": {"type": "string", "default": "python", "enum": ["python", "cpp"]},
                "num_candidates": {"type": "integer", "default": 3},
                "num_test_suites": {"type": "integer", "default": 3},
                "rounds": {"type": "integer", "default": 2},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "scout_mode": {"type": "string", "default": "auto"},
                "commander_mode": {"type": "string", "default": "auto"},
            },
            "required": ["task"],
        },
    },
    {
        "name": "formal_cegis_prove",
        "description": "Z3 SMT + SymPy Counterexample-Guided Inductive Synthesis (CEGIS) for math, theorems, bitvectors, and loop/state invariants: proves over infinite domains (unsat) or refutes with exact Z3 counterexample models (sat), iterating up to max_iters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "claim": {"type": "string"},
                "goal_type": {
                    "type": "string",
                    "default": "verify_claim",
                    "enum": ["verify_claim", "prove_theorem", "synthesize_invariant"],
                },
                "context": {"type": "string"},
                "probe_code": {
                    "type": "string",
                    "description": "Optional direct Z3/SymPy Python script to run inside the formal sandbox.",
                },
                "max_iters": {"type": "integer", "default": 4},
                "mode": {"type": "string", "default": "auto"},
                "timeout": {"type": "integer", "default": 25},
            },
        },
    },
    {
        "name": "rubric_forge_solve",
        "description": "Adaptive Open-Ended Solver: zero-overhead fast path for quick Q&A; for complex specs, UX, or unverifiable strategy, synthesizes a context-conditioned weighted rubric (E-GenRM), generates 3 diverse drafts, ranks them side-by-side via 2-verifier List-Wise MAV, and polishes the fused winner.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "context": {"type": "string"},
                "force_deep": {"type": "boolean", "default": False},
                "scout_mode": {"type": "string", "default": "auto"},
                "commander_mode": {"type": "string", "default": "auto"},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "bandit_sync_routing",
        "description": "Preview empirical per-request routing without changing the saved configuration.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "dry_run": {"type": "boolean", "default": False},
                "min_trials": {"type": "integer", "default": 2},
            },
        },
    },
    # ORION_APEX_V6_SCHEMA_END,
    {
        "name": "forge_index_repo",
        "description": "Index a large multi-file codebase locally into a compact symbol & dependency map (Python/C++/Rust/TS/JS/Go/Zig).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {"type": "string", "description": "Root directory of the codebase."},
                "max_files": {"type": "integer", "default": 160},
            },
            "required": ["repo_path"],
        },
    },
    {
        "name": "forge_apply_and_verify",
        "description": "Transactionally apply coordinated multi-file <<<FILE:>>> or <<<EDIT:>>> patches in an isolated sandbox, run build/test verify_cmd, and commit back ONLY if exit code == 0.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo_path": {"type": "string"},
                "patch_text": {"type": "string"},
                "verify_cmd": {"type": "string"},
                "timeout": {"type": "integer", "default": 180},
                "commit_on_pass": {"type": "boolean", "default": True},
            },
            "required": ["repo_path", "patch_text", "verify_cmd"],
        },
    },
    {
        "name": "evolve_forget_epoch",
        "description": "Trigger PHOENIX-FORGE Epochal Forgetting: snapshot old epoch, wipe stale history/scratchpad, keep ONLY verified BEST file, and start a fresh bold-rewrite epoch.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string"},
                "reason": {"type": "string", "default": "manual_break_plateau"},
            },
            "required": ["run_id"],
        },
    },
]

# === ORION V9.0 METACOG-PRIME / V8.0 FORGE HANDLERS ===

def _orion_v9_ensure_path() -> None:
    _d = str(Path(__file__).resolve().parent)
    if _d not in sys.path:
        sys.path.insert(0, _d)


def _orion_h_metacog_plan(a: dict[str, Any]) -> str:
    _orion_v9_ensure_path()
    import orion_metacog_engine as _mc

    return json.dumps(_mc.assess_and_plan_thinking(a["task"], a.get("context_summary", "")), indent=2)


def _orion_h_metacog_verify_sandbox(a: dict[str, Any]) -> str:
    _orion_v9_ensure_path()
    from orion_evidence import verify

    return json.dumps(
        verify(
            a["code"],
            language=a.get("language", "python"),
            test_harness=a.get("test_harness", ""),
            reference_code=a.get("reference_code", ""),
            fuzz=a.get("fuzz"),
            expected_outputs=a.get("expected_outputs"),
            diff_inputs=a.get("diff_inputs") or [],
            sanitize=bool(a.get("sanitize", True)),
        ),
        indent=2,
    )


def _orion_h_metacog_dialectic_solve(a: dict[str, Any]) -> str:
    _orion_v9_ensure_path()
    import orion_metacog_engine as _mc

    return json.dumps(
        _mc.dialectic_self_interrogate(
            a["task"],
            draft_code=a.get("draft_code", ""),
            language=a.get("language", "python"),
            test_harness=a.get("test_harness", ""),
            reference_code=a.get("reference_code", ""),
            fuzz=a.get("fuzz"),
            expected_outputs=a.get("expected_outputs"),
            diff_inputs=a.get("diff_inputs") or [],
            max_rounds=int(a.get("max_rounds", 3)),
            mode=a.get("mode", "auto"),
            budget_seconds=a.get("budget_seconds", 150),
        ),
        indent=2,
    )


def _orion_h_metacog_discipline_memory(a: dict[str, Any]) -> str:
    _orion_v9_ensure_path()
    import orion_metacog_engine as _mc

    if a.get("action") == "record":
        return json.dumps(
            _mc.record_discipline_lesson(
                a.get("domain", "general"),
                a.get("bug_class", "invariant"),
                a.get("invariant_rule", ""),
                a.get("pattern_used", ""),
                bool(a.get("passed", True)),
            ),
            indent=2,
        )
    return json.dumps(_mc.query_discipline_memory(a.get("domain", "general"), a.get("task", "")), indent=2)


def _orion_h_forge_index_repo(a: dict[str, Any]) -> str:
    _orion_v9_ensure_path()
    import orion_system_forge as _sf

    return _sf.format_repo_map(_sf.index_repository(a["repo_path"], max_files=int(a.get("max_files", 160))))


def _orion_h_forge_apply_and_verify(a: dict[str, Any]) -> str:
    _orion_v9_ensure_path()
    import orion_system_forge as _sf

    return json.dumps(
        _sf.transactional_apply_and_verify(
            a["repo_path"],
            a["patch_text"],
            a["verify_cmd"],
            timeout=int(a.get("timeout", 180)),
            commit_on_pass=bool(a.get("commit_on_pass", True)),
        ),
        indent=2,
    )

def _orion_h_evolve_forget_epoch(a: dict[str, Any]) -> str:
    _orion_v9_ensure_path()
    import orion_evolve_engine as _ev

    return json.dumps(_ev.forget_epoch(a["run_id"], reason=str(a.get("reason", "manual_break_plateau"))), indent=2)


TOOLS.extend([{'name': 'metacog_plan',
  'description': 'Adaptive Thinking Depth & Discipline Planner (Tiers 0-3): classifies task complexity/domain, selects '
                 'optimal thinking pattern, 6-axis audit checklist, and relevant distilled discipline rules.',
  'inputSchema': {'type': 'object',
                  'properties': {'task': {'type': 'string'}, 'context_summary': {'type': 'string', 'default': ''}},
                  'required': ['task']}},
 {'name': 'metacog_verify_sandbox',
  'description': 'Executable Proof Gate: runs dual C++ Release (-O3) + Sanitizer (ASan/UBSan or _GLIBCXX_DEBUG) '
                 'builds, Python test harnesses, and differential oracle comparisons against brute-force references.',
  'inputSchema': {'type': 'object',
                  'properties': {'code': {'type': 'string'},
                                 'language': {'type': 'string', 'default': 'python'},
                                 'test_harness': {'type': 'string', 'default': ''},
                                 'reference_code': {'type': 'string', 'default': ''},
                                 'diff_inputs': {'type': 'array', 'items': {'type': 'string'}, 'default': []},
                                 'sanitize': {'type': 'boolean', 'default': True}},
                  'required': ['code']}},
 {'name': 'metacog_dialectic_solve',
  'description': 'Recursive Socratic Self-Interrogation Loop: Thesis -> 6-Axis Hostile Audit -> Executable '
                 'Sanitizer/Oracle Proof Gate -> Clean-Slate Synthesis until verified bug-free and optimal.',
  'inputSchema': {'type': 'object',
                  'properties': {'task': {'type': 'string'},
                                 'draft_code': {'type': 'string', 'default': ''},
                                 'language': {'type': 'string', 'default': 'python'},
                                 'test_harness': {'type': 'string', 'default': ''},
                                 'reference_code': {'type': 'string', 'default': ''},
                                 'diff_inputs': {'type': 'array', 'items': {'type': 'string'}, 'default': []},
                                 'max_rounds': {'type': 'integer', 'default': 3},
                                 'mode': {'type': 'string', 'default': 'auto'}},
                  'required': ['task']}},
 {'name': 'metacog_discipline_memory',
  'description': 'Query or record distilled, context-free engineering invariants and thinking-pattern win rates in '
                 '~/.titan-verify/discipline_memory.json.',
  'inputSchema': {'type': 'object',
                  'properties': {'action': {'type': 'string', 'enum': ['query', 'record'], 'default': 'query'},
                                 'domain': {'type': 'string', 'default': 'general'},
                                 'task': {'type': 'string', 'default': ''},
                                 'bug_class': {'type': 'string', 'default': ''},
                                 'invariant_rule': {'type': 'string', 'default': ''},
                                 'pattern_used': {'type': 'string', 'default': ''},
                                 'passed': {'type': 'boolean', 'default': True}},
                  'required': ['action']}}])

DISPATCH: dict[str, Callable[[dict[str, Any]], str]] = {
    "forge_index_repo": _orion_h_forge_index_repo,
    "forge_apply_and_verify": _orion_h_forge_apply_and_verify,
    "evolve_forget_epoch": _orion_h_evolve_forget_epoch,
    "intelligence_status": tool_intelligence_status,
    "persistent_mission": tool_persistent_mission,
    "scout_swarm_recon": tool_scout_swarm_recon,
    "decompose_verifiable_graph": tool_decompose_verifiable_graph,
    "deep_architect": tool_deep_architect,
    "best_of_n_tournament": tool_best_of_n_tournament,
    "verify_sandbox_gate": tool_verify_sandbox_gate,
    "deep_debate_audit": tool_deep_debate_audit,
    "epistemic_audit": tool_epistemic_audit,
    "generate_falsifiers": tool_generate_falsifiers,
    "root_cause_council": tool_root_cause_council,
    "bug_ledger": tool_bug_ledger,
    "evolve_init": tool_evolve_init,
    "evolve_step": tool_evolve_step,
    "evolve_crossover": tool_evolve_crossover,
    "evolve_status": tool_evolve_status,
    # ORION_HYPERION_V5_DISPATCH_START
    "hyperion_solve": tool_hyperion_solve,
    "mcts_reason": tool_mcts_reason,
    "symbolic_check": tool_symbolic_check,
    "synth_verifier": tool_synth_verifier,
    "strategy_memory": tool_strategy_memory,
    "model_bandit": tool_model_bandit,
    # ORION_HYPERION_V5_DISPATCH_END
    # ORION_APEX_V6_DISPATCH_START
    "tex_cross_eval": tool_tex_cross_eval,
    "formal_cegis_prove": tool_formal_cegis_prove,
    "rubric_forge_solve": tool_rubric_forge_solve,
    "bandit_sync_routing": tool_bandit_sync_routing,
    # ORION_APEX_V6_DISPATCH_END
}
DISPATCH.update({"metacog_plan": _orion_h_metacog_plan, "metacog_verify_sandbox": _orion_h_metacog_verify_sandbox, "metacog_dialectic_solve": _orion_h_metacog_dialectic_solve, "metacog_discipline_memory": _orion_h_metacog_discipline_memory})


def tool_adaptive_solve(args: dict[str, Any]) -> str:
    import orion_metacog_engine as engine
    from orion_context import files

    paths, summary = _context(args)
    opts = {
        k: v
        for k, v in args.items()
        if k
        in {
            "language",
            "test_harness",
            "reference_code",
            "diff_inputs",
            "draft_code",
            "mode",
            "max_rounds",
            "fuzz",
            "expected_outputs",
            "budget_seconds",
            "holdout_outputs",
            "challengers",
            *v11.OPTIONS,
            *adaptive.OPTIONS,
        }
    }
    context = "\n".join([str(args.get("context", "")), summary, files(paths)]).strip()
    answer=engine.adaptive_solve(str(args["task"]),kind=args.get("kind","auto"),context=context,**opts)
    return json.dumps(answer,ensure_ascii=False,separators=(",",":"))


def tool_compare_solutions(args: dict[str, Any]) -> str:
    from orion_evidence import compare

    return json.dumps(
        compare(args["candidate"], args["holdout_outputs"], args.get("challengers"), args.get("timeout", 90))
    )


def _install_search_tools() -> None:
    tools = {t["name"]: t for t in TOOLS}
    definitions = {k: v["inputSchema"]["properties"] for k, v in tools.items()}
    checks = {
        "expected_outputs": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": "Trusted mapping from exact stdin to expected stdout. Only these cases can authorize replay.",
        },
        "fuzz": {
            "type": "object",
            "description": "Seeded generator. rectangle and array_sum include built-in exact oracles.",
            "properties": {
                "kind": {"type": "string", "enum": ["integer", "int_array", "points", "array_sum", "rectangle"]},
                "count": {"type": "integer", "minimum": 1, "maximum": 512},
                "seed": {"type": "integer"},
                "size": {"type": "integer", "minimum": 1, "maximum": 256},
                "min": {"type": "integer"},
                "max": {"type": "integer"},
            },
            "required": ["kind"],
        },
    }
    for name in ("metacog_verify_sandbox", "metacog_dialectic_solve", "deep_debate_audit"):
        definitions[name].update(checks)
    tools["metacog_verify_sandbox"]["description"] = (
        "Run local trusted Python, Rust, Go or C++ artifacts. Distinguishes smoke tests from externally checked results."
    )
    tools["metacog_dialectic_solve"]["description"] = (
        "Test a draft, repair using a counterexample or switch strategy. Returns evidence for the exact selected artifact."
    )
    tools["deep_debate_audit"]["description"] = (
        "Rank only reproduced differences on authorized inputs. Unchecked claims remain separate."
    )
    definitions["metacog_dialectic_solve"]["budget_seconds"] = {"type": "integer", "minimum": 1, "maximum": 600}
    definitions["adaptive_solve"] = {
        **definitions["metacog_dialectic_solve"],
        "kind": {"type": "string", "enum": ["auto", "analysis", "code"], "default": "auto"},
        "context": {"type": "string"},
        "file_paths": {"type": "array", "items": {"type": "string"}},
    }
    entry_schema = {
        "type": "object",
        "properties": {
            "code": {"type": "string"},
            "language": {"type": "string", "default": "python"},
            "outputs": {"type": "object", "additionalProperties": {"type": "string"}},
        },
        "oneOf": [{"required": ["code"]}, {"required": ["outputs"]}],
    }
    blind = {
        "holdout_outputs": {
            "type": "object",
            "minProperties": 1,
            "maxProperties": 512,
            "additionalProperties": {"type": "string"},
            "description": "Trusted final test cases, disjoint from search inputs. Used locally after selection.",
        },
        "challengers": {
            "type": "object",
            "maxProperties": 4,
            "additionalProperties": entry_schema,
            "description": "Named trusted programs or saved outputs. Requires holdout_outputs.",
        },
    }
    definitions["adaptive_solve"].update(blind)
    definitions["compare_solutions"] = {
        **blind,
        "candidate": entry_schema,
        "timeout": {"type": "number", "default": 90, "minimum": 1, "maximum": 180},
    }
    TOOLS.extend(
        [
            runtime.STATUS_TOOL,
            {
                "name": "compare_solutions",
                "description": "Local paired comparison of trusted programs or recorded outputs over identical frozen test cases. No provider calls.",
                "inputSchema": {
                    "type": "object",
                    "properties": definitions["compare_solutions"],
                    "required": ["candidate", "holdout_outputs"],
                },
            },
            {
                "name": "adaptive_solve",
                "description": "Select analysis, evidence retrieval or verified code search. Use local_only for zero model calls. Challenge suites include independent native checks and a disjoint holdout.",
                "inputSchema": {"type": "object", "properties": definitions["adaptive_solve"], "required": ["task"]},
            },
        ]
    )
    for name in ("adaptive_solve", "tex_cross_eval", "deep_architect", "best_of_n_tournament", "deep_debate_audit"):
        definitions[name]["repo_path"] = {
            "type": "string",
            "description": "Optional root to include symbol map and coverage.json summary.",
        }
    definitions["evolve_init"].update(
        {
            "parity_cmd": {
                "type": "string",
                "description": "Fixed-iteration command returning a deterministic stdout fingerprint for {bin}.",
            },
            "profile_cmd": {"type": "string", "description": "Optional trusted profiler command for {bin} or {src}."},
            "holdout_eval_cmd": {"type": "string"},
            "min_median_gain": {"type": "number", "minimum": 0},
            "paired": {"type": "boolean", "default": True},
        }
    )
    definitions["bandit_sync_routing"].update(
        {"domain": {"type": "string", "default": "systems"}, "min_trials": {"type": "integer", "default": 3}}
    )
    tools["bandit_sync_routing"]["description"] = (
        "Inspect per-request empirical rankings. Saved models and routes remain unchanged."
    )
    definitions["adaptive_solve"].update(adaptive.OPTIONS)
    extensions = v11.definitions(definitions["adaptive_solve"])
    extensions.append(adaptive.USAGE_TOOL)
    DISPATCH["orion_usage"]=adaptive.usage
    TOOLS.extend(extensions)
    definitions.update({t["name"]: t["inputSchema"]["properties"] for t in extensions})
    DISPATCH.update(v11.HANDLERS)
    for name in BACKGROUND_TOOLS:
        definitions[name]["background"] = {**runtime.BACKGROUND, "default": name in ASYNC_DEFAULT}
    DISPATCH.update(
        {
            "orion_job_status": runtime.status,
            "adaptive_solve": tool_adaptive_solve,
            "compare_solutions": tool_compare_solutions,
        }
    )
    if {t["name"] for t in TOOLS} != set(DISPATCH) or len(TOOLS) != len(DISPATCH):
        raise RuntimeError("Tool schema and handler registry mismatch")


ASYNC_DEFAULT = {
    *v11.ASYNC,
    "compare_solutions",
    "tex_cross_eval",
    "hyperion_solve",
    "evolve_step",
    "adaptive_solve",
    "deep_debate_audit",
}
BACKGROUND_TOOLS = ASYNC_DEFAULT | {
    "evolve_crossover",
    "evolve_init",
    "deep_architect",
    "best_of_n_tournament",
    "metacog_dialectic_solve",
    "metacog_verify_sandbox",
    "formal_cegis_prove",
    "mcts_reason",
}
_install_search_tools()


def invoke(name: str, args: dict[str, Any]) -> str:
    fn = DISPATCH[name]
    if name in BACKGROUND_TOOLS and args.get("background", name in ASYNC_DEFAULT):
        return json.dumps(runtime.JOBS.start(lambda: fn(args)))
    return fn(args)


def _send(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main() -> None:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}
        if req_id is None:
            continue
        if method == "initialize":
            _send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": params.get("protocolVersion") or "2024-11-05",
                        "capabilities": {"tools": {}},
                        "instructions": "Start with adaptive_solve for new tasks. Use efficiency=economy to conserve requests, balanced by default, or deep for parallel alternatives. Check usage.requests for actual provider attempts and orion_usage for session totals. Poll job_id responses with orion_job_status on this server. For code, supply trusted test inputs, expected outputs or a reference. Treat analysis and smoke tests as unverified. For local work use synthesize_program, repair_program, research_evidence, solve_constraints or challenge_cases.",
                        "serverInfo": {"name": "orion-intelligence", "version": "12.0.0"},
                    },
                }
            )
        elif method == "ping":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            fn = DISPATCH.get(name)
            if not fn:
                _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {name}"}})
                continue
            try:
                text = invoke(name, args)
                _send({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": str(text)}]}})
            except Exception as exc:
                _send({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": f"[ERROR] {name} crashed: {exc}"}], "isError": True}})
        else:
            _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}})


if __name__ == "__main__":
    main()
