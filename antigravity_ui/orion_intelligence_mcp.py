#!/usr/bin/env python3
'''Orion Intelligence 2.0 (V10) — Multi-Stage Reasoning, Debate & Falsification MCP Server.

Delegates model transport to the existing verified orion_redteam_mcp.py engine so it
inherits all configured API keys, 10-slot parallelism, 6-hop failover, health cache,
and path:start-end line slicing without duplicating provider adapters.
'''
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
REPO = HOME / "titan-verify"
REDTEAM_MCP = Path(__file__).resolve().parent / "orion_redteam_mcp.py"
TITAN_DIR = HOME / ".titan-verify"
LEDGER_PATH = TITAN_DIR / "bug_ledger.json"
MAX_CHUNK_BYTES = 38000

DEFAULT_LESSONS = [
    {
        "id": "seed-01",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "stateful",
        "bug_class": "Nested transaction rollback leak",
        "root_cause": "Derived indexes or reverse-dependency sets cleared or mutated inside nested transactions without full snapshot/undo restoration.",
        "prevention": "Test nested BEGIN/DELETE/ROLLBACK sequences against a brute-force reference oracle and verify auxiliary indexes match primary state.",
        "tags": ["transaction", "rollback", "index", "cache", "database", "spreadsheet"],
    },
    {
        "id": "seed-02",
        "timestamp": "2026-01-01T00:00:00Z",
        "domain": "compiler",
        "bug_class": "ABI stack alignment & register clobbering",
        "root_cause": "Missing 16-byte stack alignment prior to CALL instructions or clobbering callee-saved registers across nested expression evaluation.",
        "prevention": "Verify stack pointer modulo 16 before every call site and test deep nested calls with mixed integer/pointer/variadic arguments against gcc.",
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
        "root_cause": "Updating two files or tables sequentially without a transaction or atomic rename leaves corrupted half-state on crash.",
        "prevention": "Wrap multi-table updates in a single transaction or write temp file + fsync + atomic rename.",
        "tags": ["atomic", "crash", "sqlite", "queue", "wal", "persistence"],
    },
]


def _ensure_ledger() -> dict:
    TITAN_DIR.mkdir(parents=True, exist_ok=True)
    if not LEDGER_PATH.is_file():
        data = {"version": 2, "lessons": list(DEFAULT_LESSONS)}
        LEDGER_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data
    try:
        data = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("lessons"), list):
            raise ValueError("malformed ledger")
        return data
    except Exception:
        data = {"version": 2, "lessons": list(DEFAULT_LESSONS)}
        LEDGER_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return data


def _query_ledger(query: str = "", domain: str = "", limit: int = 6) -> list:
    data = _ensure_ledger()
    lessons = data.get("lessons", [])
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
    return [x[1] for x in scored[:limit]] if scored else lessons[:min(3, limit)]


def _format_ledger_context(lessons: list) -> str:
    if not lessons:
        return "None recorded."
    out = []
    for it in lessons:
        out.append(
            f"- [{it.get('domain', 'general')}] {it.get('bug_class', '')}: "
            f"{it.get('root_cause', '')} -> Prevent: {it.get('prevention', '')}"
        )
    return "\n".join(out)


def _log_lesson(domain: str, bug_class: str, root_cause: str, prevention: str, tags=None) -> dict:
    data = _ensure_ledger()
    lessons = data["lessons"]
    norm_key = (domain.strip().lower(), bug_class.strip().lower())
    for existing in lessons:
        if (str(existing.get("domain", "")).lower(), str(existing.get("bug_class", "")).lower()) == norm_key:
            existing["root_cause"] = root_cause.strip()
            existing["prevention"] = prevention.strip()
            existing["timestamp"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
            LEDGER_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            return existing
    entry = {
        "id": f"bug-{len(lessons) + 1:03d}",
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "domain": (domain or "general").strip().lower(),
        "bug_class": bug_class.strip(),
        "root_cause": root_cause.strip(),
        "prevention": prevention.strip(),
        "tags": [str(t).strip().lower() for t in (tags or []) if str(t).strip()],
    }
    lessons.append(entry)
    LEDGER_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return entry


def _call_redteam(prompt: str, mode: str = "intelligence", max_models: int = 5, file_paths=None, timeout: int = 160) -> str:
    if not REDTEAM_MCP.is_file():
        return f"[ERROR] Backend {REDTEAM_MCP} not found."
    args = {
        "mode": mode,
        "max_models": max(1, min(int(max_models), 10)),
        "prompt": prompt,
    }
    if file_paths:
        args["file_paths"] = list(file_paths)
    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "run_redteam", "arguments": args},
    }) + "\n"
    try:
        proc = subprocess.run(
            [sys.executable, str(REDTEAM_MCP)],
            input=payload,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"[ERROR] Red-Team backend timed out after {timeout}s."
    except Exception as exc:
        return f"[ERROR] Failed invoking Red-Team backend: {exc}"

    for line in reversed(proc.stdout.splitlines()):
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
            if "result" in obj:
                content = obj["result"].get("content", [])
                if content and isinstance(content[0], dict):
                    return str(content[0].get("text", ""))
            if "error" in obj:
                return f"[ERROR] Backend error: {obj['error']}"
        except Exception:
            continue
    return f"[ERROR] Empty/unparseable backend response. stderr={proc.stderr.strip()[:400]}"


def _call_redteam_status() -> str:
    if not REDTEAM_MCP.is_file():
        return "missing"
    payload = json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "redteam_status", "arguments": {}},
    }) + "\n"
    try:
        proc = subprocess.run([sys.executable, str(REDTEAM_MCP)], input=payload, capture_output=True, text=True, timeout=20)
        for line in reversed(proc.stdout.splitlines()):
            if line.strip().startswith("{"):
                obj = json.loads(line)
                return obj["result"]["content"][0]["text"]
    except Exception as exc:
        return f"error: {exc}"
    return "unavailable"


def _smart_slice_files(file_paths, focus_keywords=None, chunk_lines: int = 850, max_slices: int = 4) -> list:
    if not file_paths:
        return []
    if isinstance(file_paths, str):
        file_paths = [file_paths]
    kw = [str(k).strip().lower() for k in (focus_keywords or []) if str(k).strip()]
    slices = []
    for raw in file_paths:
        s = str(raw).strip()
        if re.match(r"^.*:\d+-\d+$", s):
            slices.append(s)
            continue
        p = Path(s).expanduser()
        if not p.is_file():
            slices.append(s)
            continue
        size = p.stat().st_size
        if size <= MAX_CHUNK_BYTES:
            slices.append(str(p))
            continue
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)
        if kw:
            hits = [i + 1 for i, ln in enumerate(lines) if any(k in ln.lower() for k in kw)]
            windows = []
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
    if len(text) <= limit:
        return text
    return text[:limit] + "\n... [condensed for synthesis budget]"


def tool_deep_architect(args: dict) -> str:
    task = str(args.get("task", "")).strip()
    if not task:
        return "[ERROR] 'task' is required."
    domain = str(args.get("domain", "")).strip()
    constraints = str(args.get("constraints", "")).strip()
    mode = str(args.get("mode", "intelligence")).strip() or "intelligence"
    judge_mode = str(args.get("judge_mode", mode)).strip() or mode
    file_paths = _smart_slice_files(args.get("file_paths") or [], max_slices=2)

    lessons = _query_ledger(task, domain, limit=5)
    ledger_txt = _format_ledger_context(lessons)
    t0 = time.time()

    p_arch = (
        "ROLE: Principal Systems & Algorithms Architect.\n"
        f"TASK:\n{task}\n"
        + (f"CONSTRAINTS:\n{constraints}\n" if constraints else "")
        + f"\nHISTORICAL BUG TRAPS TO AVOID:\n{ledger_txt}\n\n"
        "DELIVERABLE (concise, concrete, no fluff):\n"
        "1. Propose 2-3 genuinely distinct candidate architectures (data structures, state transitions, exact Big-O time & memory bounds).\n"
        "2. Compare trade-offs rigorously and identify which candidate scales best under adversarial workloads.\n"
        "3. Specify module boundaries and exact invariants required."
    )
    p_break = (
        "ROLE: Formal Invariant Theorist & Adversarial Breaker.\n"
        f"TASK:\n{task}\n"
        + (f"CONSTRAINTS:\n{constraints}\n" if constraints else "")
        + f"\nHISTORICAL BUG TRAPS TO AVOID:\n{ledger_txt}\n\n"
        "DELIVERABLE (concise, brutal, specific):\n"
        "1. List 6-10 formal invariants (preconditions, postconditions, atomicity, conservation laws, ABI/boundary rules) that ANY correct solution must satisfy.\n"
        "2. List the top 8 ways an AI-generated implementation usually fails on this problem (silent corruption, edge cases, complexity blowups, rollback leaks).\n"
        "3. Name the best reference oracle (existing tool like gcc/sqlite3/stdlib or minimal brute-force spec) to falsify the implementation."
    )

    arch_out = _call_redteam(p_arch, mode=mode, max_models=4, file_paths=file_paths)
    break_out = _call_redteam(p_break, mode=mode, max_models=4, file_paths=file_paths)

    p_judge = (
        "ROLE: Chief Architecture Judge (Stage 2 Synthesis).\n"
        f"TASK:\n{task}\n\n"
        "You have independent analyses from Systems Architects and Adversarial Breakers below.\n"
        "Reconcile disagreements, discard vague/weak ideas, and output a LOCKED ARCHITECTURE & INVARIANT CONTRACT with:\n"
        "1. **Chosen Architecture** (and concrete reasons why alternatives were rejected).\n"
        "2. **Mandatory Invariants & Runtime Assertions** (numbered checklist to encode directly as asserts/tests).\n"
        "3. **Top Failure Modes & Exact Defenses**.\n"
        "4. **Falsification & Verification Plan** (reference oracle + randomized fuzz invariants + stress scale).\n\n"
        f"=== STAGE 1A: ARCHITECTS ===\n{_trim(arch_out, 11000)}\n\n"
        f"=== STAGE 1B: INVARIANT BREAKERS ===\n{_trim(break_out, 11000)}"
    )
    judge_out = _call_redteam(p_judge, mode=judge_mode, max_models=3, file_paths=file_paths)
    dt = time.time() - t0
    return (
        f"=== ORION INTELLIGENCE 2.0: DEEP ARCHITECT CONTRACT ({dt:.1f}s) ===\n"
        f"Ledger traps injected: {len(lessons)} | Slices attached: {len(file_paths)}\n\n"
        f"## STAGE 2: LOCKED JUDGE SYNTHESIS\n{judge_out}\n\n"
        f"---\n## STAGE 1 EXCERPTS (REFERENCE)\n"
        f"### Architects (condensed)\n{_trim(arch_out, 3000)}\n\n"
        f"### Invariant Breakers (condensed)\n{_trim(break_out, 3000)}"
    )


def tool_deep_debate_audit(args: dict) -> str:
    file_paths = args.get("file_paths") or []
    if not file_paths:
        return "[ERROR] 'file_paths' is required for deep_debate_audit."
    goal = str(args.get("goal", "Find real bugs, subtle logic flaws, ABI/memory/state corruption, and complexity leaks.")).strip()
    domain = str(args.get("domain", "")).strip()
    focus_keywords = args.get("focus_keywords") or []
    mode = str(args.get("mode", "intelligence")).strip() or "intelligence"
    judge_mode = str(args.get("judge_mode", mode)).strip() or mode
    models_per_wave = int(args.get("models_per_wave", 5))
    max_slices = int(args.get("max_slices", 3))

    slices = _smart_slice_files(file_paths, focus_keywords=focus_keywords, max_slices=max_slices)
    lessons = _query_ledger(f"{goal} {' '.join(map(str, file_paths))}", domain, limit=5)
    ledger_txt = _format_ledger_context(lessons)
    t0 = time.time()

    wave_reports = []
    for idx, slc in enumerate(slices, 1):
        p_logic = (
            f"ROLE: Specialist Bug Hunter — Wave A (Correctness, Invariants, Edge Cases). Slice {idx}/{len(slices)}: {slc}\n"
            f"AUDIT GOAL: {goal}\n"
            f"KNOWN HISTORICAL TRAPS:\n{ledger_txt}\n\n"
            "STRICT RULES:\n"
            "- Cite exact `file:line` numbers from the attached source ONLY.\n"
            "- Do NOT give style nitpicks or speculative guesses.\n"
            "- For every bug found, state: (1) Severity, (2) Exact line(s), (3) Concrete trigger input/sequence, (4) Exact incorrect behavior vs expected behavior.\n"
            "- If no real bug exists in this slice, output `NO_CRITICAL_BUGS`."
        )
        p_state = (
            f"ROLE: Specialist Bug Hunter — Wave B (State, Rollback, Memory, ABI, Concurrency, Complexity). Slice {idx}/{len(slices)}: {slc}\n"
            f"AUDIT GOAL: {goal}\n"
            f"KNOWN HISTORICAL TRAPS:\n{ledger_txt}\n\n"
            "STRICT RULES:\n"
            "- Focus strictly on hidden state corruption, resource/watcher leaks, O(N^2) blowups, partial-failure/rollback bugs, stack/ABI/alignment errors, and security flaws.\n"
            "- Cite exact `file:line` numbers from the attached source ONLY.\n"
            "- Provide a concrete breaking scenario for every finding, or output `NO_CRITICAL_BUGS`."
        )
        r_a = _call_redteam(p_logic, mode=mode, max_models=models_per_wave, file_paths=[slc])
        r_b = _call_redteam(p_state, mode=mode, max_models=models_per_wave, file_paths=[slc])
        wave_reports.append((slc, r_a, r_b))

    combined_r1 = []
    for slc, r_a, r_b in wave_reports:
        combined_r1.append(f"### SLICE {slc}\n-- Wave A (Logic/Edge Cases) --\n{_trim(r_a, 6500)}\n-- Wave B (State/Perf/ABI) --\n{_trim(r_b, 6500)}")
    r1_blob = "\n\n".join(combined_r1)

    p_judge = (
        "ROLE: Ruthless Adversarial Judge (Round 2 Cross-Examination & Hallucination Filter).\n"
        f"AUDIT GOAL: {goal}\n"
        "You are given Round 1 bug reports from two specialist model waves AND the actual line-numbered source code.\n"
        "YOUR JOB:\n"
        "1. Verify every claimed bug against the actual attached source lines.\n"
        "2. REJECT any finding that misreads the code, ignores an upstream guard, or is a trivial style nitpick.\n"
        "3. DEDUPLICATE overlapping findings and rank real bugs by severity.\n"
        "4. OUTPUT SECTIONS:\n"
        "   - **CONFIRMED BUGS (Ranked)** — each with `file:line`, consensus strength, root cause, exact minimal reproducer input/test, and surgical fix.\n"
        "   - **REJECTED FALSE POSITIVES** — 1 line each explaining why it was discarded.\n"
        "   - **NEW BUG-LEDGER CANDIDATES** — any non-obvious structural bug class worth saving permanently.\n\n"
        f"=== ROUND 1 RAW FINDINGS ===\n{_trim(r1_blob, 18000)}"
    )
    judge_out = _call_redteam(p_judge, mode=judge_mode, max_models=3, file_paths=slices[:2])
    dt = time.time() - t0
    return (
        f"=== ORION INTELLIGENCE 2.0: 2-ROUND DEBATE AUDIT ({dt:.1f}s) ===\n"
        f"Audited slices ({len(slices)}): {', '.join(slices)}\n"
        f"Models per specialist wave: {models_per_wave} x 2 waves + 3 Judge arbiters\n\n"
        f"## ROUND 2: VERIFIED JUDGE VERDICT\n{judge_out}"
    )


def tool_generate_falsifiers(args: dict) -> str:
    spec = str(args.get("spec", "")).strip()
    file_paths = _smart_slice_files(args.get("file_paths") or [], focus_keywords=args.get("focus_keywords"), max_slices=2)
    if not spec and not file_paths:
        return "[ERROR] Provide 'spec' and/or 'file_paths'."
    mode = str(args.get("mode", "intelligence")).strip() or "intelligence"
    t0 = time.time()
    prompt = (
        "ROLE: Principal Fuzzing & Formal Verification Engineer.\n"
        + (f"SPEC / SYSTEM:\n{spec}\n\n" if spec else "")
        + "Design a hostile falsification harness engineered to BREAK this implementation:\n"
        "1. **Reference Oracle Strategy**: Reuse an existing ground-truth oracle (e.g., gcc, sqlite3, Python stdlib) if applicable, OR specify the smallest possible brute-force reference model.\n"
        "2. **Metamorphic & Algebraic Properties**: 5-8 invariants that must hold across random transformations (round-trips, commutativity, rollback identity, idempotency, monotonicity).\n"
        "3. **Adversarial Corner-Case Vectors**: 12+ concrete nasty test inputs targeting parser edge cases, empty/null/max boundaries, deep nesting, re-entrancy, and error recovery.\n"
        "4. **Randomized Stateful Fuzz Grammar + Delta-Debugger**: Exact command alphabet, weighted generator distribution, and a shrinking loop to minimize any failing trace to <= 8 steps.\n"
        "5. **Ready-to-run Python test/fuzzer skeleton** using stdlib/pytest (no heavy dependencies)."
    )
    out = _call_redteam(prompt, mode=mode, max_models=4, file_paths=file_paths)
    dt = time.time() - t0
    return f"=== ORION INTELLIGENCE 2.0: ADVERSARIAL FALSIFICATION BLUEPRINT ({dt:.1f}s) ===\n{out}"


def tool_root_cause_council(args: dict) -> str:
    symptom = str(args.get("symptom", "")).strip()
    if not symptom:
        return "[ERROR] 'symptom' (error trace / failing reproducer) is required."
    failed_attempts = str(args.get("failed_attempts", "")).strip()
    file_paths = _smart_slice_files(args.get("file_paths") or [], focus_keywords=args.get("focus_keywords"), max_slices=2)
    mode = str(args.get("mode", "intelligence")).strip() or "intelligence"
    t0 = time.time()
    prompt = (
        "ROLE: Staff Debugging Council (Anti-Tunnel-Vision Escalation).\n"
        f"FAILING SYMPTOM / TRACE / REPRODUCER:\n{symptom}\n\n"
        + (f"PRIOR FAILED FIX ATTEMPTS (DO NOT REPEAT THESE):\n{failed_attempts}\n\n" if failed_attempts else "")
        + "The primary agent is stuck. Break its tunnel vision:\n"
        "1. List **3 to 5 mutually exclusive structural root-cause hypotheses** (at least one must challenge an assumption the previous attempts took for granted).\n"
        "2. For each hypothesis, cite the exact suspect mechanism/lines and give a **single 1-line diagnostic assertion or print/test experiment** whose outcome decisively proves or eliminates that hypothesis.\n"
        "3. Rank hypotheses by probability and specify the cleanest structural fix (no band-aids)."
    )
    out = _call_redteam(prompt, mode=mode, max_models=5, file_paths=file_paths)
    dt = time.time() - t0
    return f"=== ORION INTELLIGENCE 2.0: ROOT-CAUSE COUNCIL ({dt:.1f}s) ===\n{out}"


def tool_bug_ledger(args: dict) -> str:
    action = str(args.get("action", "query")).strip().lower()
    if action == "log":
        bug_class = str(args.get("bug_class", "")).strip()
        root_cause = str(args.get("root_cause", "")).strip()
        prevention = str(args.get("prevention", "")).strip()
        if not (bug_class and root_cause and prevention):
            return "[ERROR] action='log' requires bug_class, root_cause, and prevention."
        entry = _log_lesson(
            domain=str(args.get("domain", "general")),
            bug_class=bug_class,
            root_cause=root_cause,
            prevention=prevention,
            tags=args.get("tags") or [],
        )
        return f"[OK] Saved lesson {entry['id']} to {LEDGER_PATH}:\n" + json.dumps(entry, indent=2)
    if action == "list":
        data = _ensure_ledger()
        return f"Bug Ledger ({len(data['lessons'])} lessons in {LEDGER_PATH}):\n" + _format_ledger_context(data["lessons"])
    lessons = _query_ledger(str(args.get("query", "")), str(args.get("domain", "")), int(args.get("limit", 6)))
    return f"Matched {len(lessons)} bug-ledger lessons:\n" + _format_ledger_context(lessons)


def tool_intelligence_status(_args: dict) -> str:
    data = _ensure_ledger()
    rt_stat = _call_redteam_status()
    rt_head = " | ".join(rt_stat.splitlines()[:3]) if rt_stat else "unavailable"
    return (
        "Orion Intelligence 2.0 (V10) — READY\n"
        f"- Backend: {REDTEAM_MCP} ({'present' if REDTEAM_MCP.is_file() else 'MISSING'})\n"
        f"- Red-Team transport: {rt_head}\n"
        f"- Bug Ledger: {LEDGER_PATH} ({len(data.get('lessons', []))} lessons)\n"
        "- Tools: intelligence_status, deep_architect, deep_debate_audit, generate_falsifiers, root_cause_council, bug_ledger"
    )


TOOLS = [
    {
        "name": "intelligence_status",
        "description": "Check Orion Intelligence 2.0 status, Red-Team backend connectivity, and bug-ledger lesson count.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "deep_architect",
        "description": "Stage-1 (3-lens architectural + formal invariant + adversarial breaker) + Stage-2 Judge synthesis to lock an Architecture & Invariant Contract before coding.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Problem specification or system to architect."},
                "domain": {"type": "string", "description": "Optional domain tag (e.g. compiler, database, distributed, parser, web)."},
                "constraints": {"type": "string", "description": "Performance, language, memory, or compatibility constraints."},
                "file_paths": {"type": "array", "items": {"type": "string"}, "description": "Optional existing files or path:start-end slices."},
                "mode": {"type": "string", "default": "intelligence"},
                "judge_mode": {"type": "string", "default": "intelligence"},
            },
            "required": ["task"],
        },
    },
    {
        "name": "deep_debate_audit",
        "description": "2-Round role-specialized adversarial code audit with auto-slicing for large files (>38KB) and Round-2 Judge cross-examination that eliminates false positives and generates concrete reproducers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_paths": {"type": "array", "items": {"type": "string"}, "description": "File paths or path:start-end ranges to audit."},
                "goal": {"type": "string", "description": "Specific audit focus or invariants to verify."},
                "domain": {"type": "string", "description": "Domain tag for bug-ledger checklist injection."},
                "focus_keywords": {"type": "array", "items": {"type": "string"}, "description": "Optional function/symbol keywords to auto-slice large files around target logic."},
                "models_per_wave": {"type": "integer", "default": 5},
                "max_slices": {"type": "integer", "default": 3},
                "mode": {"type": "string", "default": "intelligence"},
                "judge_mode": {"type": "string", "default": "intelligence"},
            },
            "required": ["file_paths"],
        },
    },
    {
        "name": "generate_falsifiers",
        "description": "Generate hostile test suites: reference oracle strategy, metamorphic properties, boundary chaos vectors, and randomized fuzzing + delta-debug harnesses.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec": {"type": "string", "description": "System specification or behavior contract."},
                "file_paths": {"type": "array", "items": {"type": "string"}, "description": "Optional source files or path:start-end slices."},
                "focus_keywords": {"type": "array", "items": {"type": "string"}},
                "mode": {"type": "string", "default": "intelligence"},
            },
        },
    },
    {
        "name": "root_cause_council",
        "description": "Anti-tunnel-vision debugging council invoked after 2+ failed fix attempts. Produces mutually exclusive hypotheses and 1-step falsifiable diagnostic experiments.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "symptom": {"type": "string", "description": "Exact failing trace, wrong output, or minimized reproducer."},
                "failed_attempts": {"type": "string", "description": "Summary of hypotheses/patches already tried that failed."},
                "file_paths": {"type": "array", "items": {"type": "string"}, "description": "Relevant source files or path:start-end slices."},
                "focus_keywords": {"type": "array", "items": {"type": "string"}},
                "mode": {"type": "string", "default": "intelligence"},
            },
            "required": ["symptom"],
        },
    },
    {
        "name": "bug_ledger",
        "description": "Query, list, or log permanent cross-session bug lessons in ~/.titan-verify/bug_ledger.json.",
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
]

DISPATCH = {
    "intelligence_status": tool_intelligence_status,
    "deep_architect": tool_deep_architect,
    "deep_debate_audit": tool_deep_debate_audit,
    "generate_falsifiers": tool_generate_falsifiers,
    "root_cause_council": tool_root_cause_council,
    "bug_ledger": tool_bug_ledger,
}


def _send(obj: dict):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main():
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        # Notifications have no id -> do not reply
        if req_id is None:
            continue

        if method == "initialize":
            pv = params.get("protocolVersion") or "2024-11-05"
            _send({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": pv,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "orion-intelligence", "version": "2.0.0"},
                },
            })
        elif method == "ping":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            fn = DISPATCH.get(name)
            if not fn:
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                })
                continue
            try:
                text = fn(args)
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": str(text)}]},
                })
            except Exception as exc:
                _send({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": f"[ERROR] {name} crashed: {exc}"}], "isError": True},
                })
        else:
            _send({
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unsupported method: {method}"},
            })


if __name__ == "__main__":
    main()
