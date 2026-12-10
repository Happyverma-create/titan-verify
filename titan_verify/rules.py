"""VINCE V8 verification rules, 9 slash-command skill specs, MCP templates, and Stop hook generator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

RULES_VERSION = "vince-v8"

TITAN_START_MARKER = "<!-- TITAN-VERIFY:START -->"
TITAN_END_MARKER = "<!-- TITAN-VERIFY:END -->"


@dataclass(frozen=True)
class SkillSpec:
    """Structured definition of an agent slash-command SKILL.md workflow."""

    name: str
    description: str
    title: str
    steps: tuple[str, ...]
    category: str = "mode"


VINCE_V8_RULES = """# TITAN-VERIFY (VINCE V8) VERIFICATION PROTOCOL (@titan / @titan-max / @titan-gpu / @intelligence)

Cross-platform rule: Always double-quote file paths containing spaces.

## KEYWORD ROUTER (CHECK FIRST ON EVERY MESSAGE)
1. NO `@titan`, `@titan-max`, `@titan-gpu`, or `@intelligence`: Standard mode. Answer or edit directly in minimal turns. Do not run cloud jobs, 500-case fuzzing, browser verification, or second-model critics unless requested.
2. CONTAINS `@titan`: Execute Gates 1, 2, 3, 5 (when UI/HTML is present), and 6 below.
3. CONTAINS `@titan-max`: Execute Gates 1 through 6 below using single-pass OpenRouter critic (`titan-critic --spec`) in Gate 4.
4. CONTAINS `@titan-gpu`: Execute Gates 1 through 6 in autonomous mode: run `titan-critic --gpu-ensemble` in Gate 4, then automatically execute `titan-corpus record`, `Global_Bug_Ledger` memory commit, and `titan-train --auto` in Gate 6 with zero manual user commands.
5. CONTAINS `@intelligence`: Execute full Gate 0 through Gate 6 Copilot Fusion + Executable Red-Team (`titan-fusion`).

## VINCE V8 SLASH COMMANDS (9 WORKFLOWS)
- **Verification Modes:** `/intelligence` (Gates 0-6 + `titan-fusion`), `/titan` (Gates 1-3, 5, 6), `/titan-max` (Gates 1-6 + `titan-critic`), `/titan-gpu` (Gates 1-6 + GPU ensemble + QLoRA auto-train).
- **Power Commands:** `/redteam` (`titan-fusion` adversarial reproducers to permanent regression tests), `/mutate` (`titan-mutate` on `git diff` files to kill survivors), `/diff-audit` (diff-scoped `titan-check` + `titan-fusion` Ship/Block verdict), `/heal` (iterative `titan-check` + `Global_Bug_Ledger` root-cause repair), `/ship` (pre-release check, secret scan, `titan-receipts stop-hook`, version/README parity).

---

## VINCE V8 VERIFICATION GATES (ACTIVE ON @titan, @titan-max, @titan-gpu, OR @intelligence)

### GATE 0: PRE-MORTEM CHECKLIST (@intelligence)
- Before editing code, list input shapes and boundaries, Docker/environment parity, and host RAM/timeout caps.

### GATE 1: MEMORY RECALL, PRE-CODE CONTRACT (`<crysta_spec>`) & TDD
1. Memory Recall: Query `memory` MCP for `Global_Bug_Ledger` and current project entities before designing so prior root-cause bugs (1-ULP float drift, coupled constraint contention, unanchored negative baselines, XSS DOM sinks, tar path traversal) are not repeated.
2. Pre-Code Contract (`<crysta_spec>`): Before writing implementation code, output a concise (`<160`-word) `<crysta_spec>` defining:
   - Explicit mathematical/domain invariants and boundary conditions derived from the prompt.
   - 2 candidate designs and how the selected design handles: (a) simultaneous max-load inputs, (b) coupled constraint contention, (c) reference-frame baseline anchoring, and (d) bounded per-step complexity (`O(N log N)` or better).
3. Dependency Map: Before multi-file edits, run `titan-map` to inspect symbol definitions, imports, and call edges so changes preserve caller contracts.
4. TDD First: Write failing invariant, boundary, and property tests FIRST before implementing production code.

### GATE 2: API & DOCS VERIFICATION
- Query `context7` or `fetch` MCP strictly for unfamiliar or version-sensitive library APIs (concise snippets only).

### GATE 3: LOCAL-FIRST POLYGLOT CHECKS, FUZZING & MUTATION VERIFICATION
1. Static & Property Suite: Write `pytest` + `hypothesis` (500+ examples) + `ruff` + `mypy --strict` + `bandit` (or stack-appropriate checks for Go `go vet`/`go test`, TS/JS, C/C++/Rust, and SQL).
2. Extreme-Corner Suite: Drive all coupled parameters to simultaneous extremes for 500+ iterations, asserting 0 invariant violations after validation/projection finishes.
3. Mutation Verification: Include at least 1 negative assertion test feeding a synthetic `2e-8` (or domain-equivalent) violation into the invariant detector, AND run `titan-mutate` to verify tests kill generated Python/Go mutants (cleanly skipping unsupported languages).
4. Local-First Execution: Run `titan-check` locally first (`nice(19)` + half-core CPU affinity, 120s per-step timeout). Offload to Kaggle CPU via `titan-run --dir .` only when `--cloud` is passed, local tools are missing, or execution exceeds 120s. Fix defects via targeted diffs until exit code 0.

### GATE 4: SPEC + CODE CRITIC & COPILOT FUSION (@titan-max / @titan-gpu / @intelligence)
- `@titan-max`: Run `titan-critic --spec <spec_file> <core_files...>` via OpenRouter (`openrouter/free` -> `nvidia/nemotron-3.5-super-vl:free` -> `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`) -> Kaggle 32B GPU -> Kaggle 7B CPU.
- `@titan-gpu`: Run `titan-critic --gpu-ensemble --spec <spec_file> <core_files...>` to execute OpenRouter AND Kaggle Dual-T4 GPU concurrently (mounting `<username>/crysta-critic-weights` when available, auto-falling back to Kaggle 7B CPU if T4 GPUs queue >120s or hit quota) and deduplicate merged findings. Patch valid defects and re-run Gate 3 if core code changed.
- `@intelligence`: After `titan-check` passes, run `titan-fusion <target> --spec '<concise spec>' --gpu --corpus ~/.titan-verify/training_corpus.jsonl` (omit `--gpu` if Kaggle is unavailable). Rotates across all 5 configured providers: OpenRouter (`openrouter/free`, `nvidia/nemotron-3.5-super-vl:free`, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`), NVIDIA NIM (`nvidia/nemotron-3.5-super-vl-120b-a12b`, `nvidia/nemotron-3.5-lightning-30b-a3b`, `nvidia/nemotron-3-ultra-550b-a55b`), Cohere (`command-a-03-2025`, `command-a-plus-05-2026`), Requesty (`google/gemma-4-31b-it`, `nvidia/nemotron-3.5-lightning-30b-a3b`), and Groq (`openai/gpt-oss-120b`, `qwen/qwen3.8-27b`), with language-aware Python/Go Red-Team synthesis and strict file/line defect grounding. Fix all `proven_red_team_failures` first, then `arbiter_patch_plan` items, and re-run `titan-fusion` until `approved` is `true`.

### GATE 5: PARITY, 60FPS BUDGET, SPATIAL DOM PROBE & VISION (FOR UI / HTML)
1. Cross-Language Parity: If logic exists in both Python and JS, verify via `browser_evaluate` on identical deterministic inputs that tolerances (`1e-9`), ULP comparisons, and outputs match.
2. 4-Preset Simulation & 60FPS Budget: Drive UI controls via `browser_evaluate` for 400 frames each across: (a) Default, (b) Conservative (`drift == 0`), (c) 100x Hyper-Burst, and (d) Simultaneous Max-Load Extreme. Assert 0 console errors, 0 `NaN`/`Inf` readouts, 0 violations, `p95_step_ms <= 16.0`, and valid `window.__SIM_STATE__` invariants.
3. Spatial DOM & XSS Probe: Inject `titan_verify/dom_probe.js` via Playwright `browser_evaluate` to assert 0 unintended bounding-box overlaps, 0 clipped labels (`scrollWidth > clientWidth`), XSS input safety (`window.__xss === undefined`, `textContent` over `innerHTML`), `p95 <= 16.0ms`, and clean `window.__SIM_STATE__`.
4. Composite Vision Check: Capture Desktop (`1440x900`) and Mobile (`390x844`), stitch into one PNG (`max-width: 1200px`), inspect visually for clipping, overlap, horizontal overflow, or formatting defects, patch via targeted diffs, and stop temporary local servers immediately.

### GATE 6: BUG LEDGER COMMIT, CORPUS RECORD & AUTONOMOUS TRAINING
- Bug Ledger Commit: Create or append to `Global_Bug_Ledger` in `memory` MCP with concise 1-line rules for every root-cause bug discovered and fixed during the task.
- `@titan-gpu` / `@intelligence` Autonomous Loop: For every defect discovered and fixed, run `titan-corpus record --spec "<invariant>" --buggy "<before>" --defect "<root_cause>" --fixed "<after>"`, then run `titan-train --auto` (which pushes a non-blocking Dual-T4 QLoRA job whenever `untrained_count >= 10`).
- Deliver a concise verified summary with exact run commands.

### ENVIRONMENT & EXECUTION POLICY
- Auto-decide environment setup without pausing for A/B prompts when user-space installs (`~/.local`, `.venv`) or Docker fallbacks work cleanly.

## ON-DISK SHA-256 RECEIPT ENFORCEMENT
- At the start of any `@titan`, `@titan-max`, `@titan-gpu`, or `@intelligence` run, run `titan-receipts --workspace . arm --prompt "@intelligence"` (or the active `@`-mode) so `.titan-verify/receipts.json` is initialized on disk.
- After each passing verification gate (`titan-check`, `titan-mutate`, `titan-critic`, `titan-adversary`, `titan-fusion`), record its SHA-256 receipt with `titan-receipts --workspace . record --gate <gate_name> --passed <modified_files...>`.
- Before concluding any `@intelligence` or `@titan*` task, run `titan-receipts --workspace . stop-hook` and confirm `"continue": true` with zero missing or stale receipts.
"""

CRYSTA_V6_RULES = VINCE_V8_RULES
CRYSTA_V6_2_RULES = VINCE_V8_RULES

VINCE_V8_SKILLS: tuple[SkillSpec, ...] = (
    SkillSpec(
        name="intelligence",
        category="mode",
        title="/intelligence Verification Mode (VINCE V8)",
        description=(
            "Execute full Gate 0-6 autonomous verification with Pre-Mortem, Memory MCP recall, "
            "TDD spec, 5-provider titan-fusion Red-Team, and SHA-256 receipts."
        ),
        steps=(
            "Run `titan-receipts --workspace . arm --prompt \"@intelligence\"` to initialize `.titan-verify/receipts.json`.",
            "Complete Gate 0 Pre-Mortem (input shapes, boundary conditions, environment parity, RAM/timeout limits) and query `Global_Bug_Ledger` in Memory MCP if available.",
            "Output a concise `<crysta_spec>` (<160 words) and run `titan-map .` before editing multiple files.",
            "Write failing invariant, boundary, and property tests first (TDD), then implement minimal root-cause changes.",
            "Run `titan-check .` and `titan-mutate .`, fixing all failures and surviving mutants until clean.",
            "Run `titan-fusion <target> --spec \"<concise spec>\" --corpus ~/.titan-verify/training_corpus.jsonl` (include `--gpu` when Kaggle is configured), fix all `proven_red_team_failures` and `arbiter_patch_plan` items, and repeat until `approved` is `true`.",
            "Record passing SHA-256 receipts via `titan-receipts --workspace . record --gate <gate> --passed <files...>`, update `Global_Bug_Ledger` / `titan-corpus record`, and confirm `titan-receipts --workspace . stop-hook` returns `{\"continue\": true}`.",
        ),
    ),
    SkillSpec(
        name="titan",
        category="mode",
        title="/titan Verification Mode (VINCE V8)",
        description=(
            "Run standard local verification with Pre-Code spec, TDD tests, titan-check, "
            "titan-mutate, UI DOM probe when applicable, and SHA-256 receipts."
        ),
        steps=(
            "Run `titan-receipts --workspace . arm --prompt \"@titan\"` and query `Global_Bug_Ledger` in Memory MCP if available.",
            "Output a concise `<crysta_spec>` (<160 words) and run `titan-map .` before multi-file edits.",
            "Write failing boundary and property tests first (TDD), then implement the targeted solution.",
            "Run `titan-check .` (`ruff`, `mypy --strict`, `bandit`, `pytest`, or Go/TS/SQL checks) and `titan-mutate .` until exit code 0.",
            "When UI or HTML is present, verify `dom_probe.js` spatial checks, XSS safety, and 60fps frame budget.",
            "Record SHA-256 receipts via `titan-receipts --workspace . record --gate titan-check --passed <files...>` and confirm `titan-receipts --workspace . stop-hook` outputs `{\"continue\": true}`.",
        ),
    ),
    SkillSpec(
        name="titan-max",
        category="mode",
        title="/titan-max Verification Mode (VINCE V8)",
        description=(
            "Run deep verification combining local titan-check, mutation testing, "
            "single-pass titan-critic audit, and SHA-256 receipts."
        ),
        steps=(
            "Run `titan-receipts --workspace . arm --prompt \"@titan-max\"` and recall `Global_Bug_Ledger` in Memory MCP if available.",
            "Write `<crysta_spec>` (<160 words), inspect caller edges with `titan-map .`, and add failing invariant/property tests before production edits.",
            "Execute `titan-check .` and `titan-mutate .`, fixing all lint, type, security, test, and surviving mutant defects.",
            "Run `titan-critic --spec <spec_file> <core_files...>` (OpenRouter cascade with Kaggle fallback), patch verified findings, and re-run `titan-check .`.",
            "Record receipts for `titan-check`, `titan-mutate`, and `titan-critic` via `titan-receipts --workspace . record --gate <gate> --passed <files...>`.",
            "Update `Global_Bug_Ledger` in Memory MCP if defects were fixed and confirm `titan-receipts --workspace . stop-hook` returns `{\"continue\": true}`.",
        ),
    ),
    SkillSpec(
        name="titan-gpu",
        category="mode",
        title="/titan-gpu Verification Mode (VINCE V8)",
        description=(
            "Run autonomous GPU ensemble verification with concurrent OpenRouter plus Kaggle Dual-T4 "
            "critic, corpus logging, and QLoRA auto-training."
        ),
        steps=(
            "Run `titan-receipts --workspace . arm --prompt \"@titan-gpu\"` and query `Global_Bug_Ledger` in Memory MCP if available.",
            "Output `<crysta_spec>`, run `titan-map .`, write failing TDD tests first, and pass `titan-check .` plus `titan-mutate .`.",
            "Run `titan-critic --gpu-ensemble --spec <spec_file> <core_files...>` to execute OpenRouter and Kaggle Dual-T4 GPU (with 7B CPU fallback) concurrently and fix verified defects.",
            "Record each fixed root-cause defect via `titan-corpus record --spec \"<invariant>\" --buggy \"<before>\" --defect \"<root_cause>\" --fixed \"<after>\"` and update `Global_Bug_Ledger`.",
            "Run `titan-train --auto` to schedule non-blocking Dual-T4 QLoRA training whenever `untrained_count >= 10`.",
            "Record passing SHA-256 receipts with `titan-receipts --workspace . record` and confirm `titan-receipts --workspace . stop-hook` outputs `{\"continue\": true}`.",
        ),
    ),
    SkillSpec(
        name="redteam",
        category="command",
        title="/redteam Adversarial Bug Hunt (VINCE V8)",
        description=(
            "Hunt bugs via 5-provider titan-fusion, execute compile-gated Go and Python reproducers "
            "in isolated temp workspaces, and promote failures into permanent regression tests."
        ),
        steps=(
            "Scope target files from the user prompt or `git diff --name-only` and run `titan-map` to locate invariants and call boundaries.",
            "Run `titan-fusion <target> --spec \"<invariants and hostile corner cases>\"` to execute 5-provider BoN-MAV plus compile-gated Go `*_test.go` and Python reproducers inside isolated temp workspaces.",
            "Inspect `proven_red_team_failures` and `arbiter_patch_plan` in the JSON output, verifying every file path and line number against disk.",
            "Convert every proven counterexample into a permanent regression test in `tests/` or `*_test.go` and confirm it fails before patching.",
            "Apply minimal root-cause fixes, re-run `titan-check .` and `titan-fusion <target>`, and verify `approved` is `true`.",
            "Record passing receipts via `titan-receipts --workspace . record` and log discovered patterns to `Global_Bug_Ledger` and `titan-corpus record`.",
        ),
    ),
    SkillSpec(
        name="mutate",
        category="command",
        title="/mutate Survivor-Killing Workflow (VINCE V8)",
        description=(
            "Run titan-mutate on recently modified git diff files, diagnose surviving mutants, "
            "add targeted boundary and invariant tests, and re-verify."
        ),
        steps=(
            "Collect recently modified Python or Go files via `git diff --name-only` and `git diff --cached --name-only` (or use explicit paths if clean).",
            "Run `titan-mutate --root . <target_files...>` (or `titan-mutate .`) to test boundary, operator, boolean, and constant mutants inside an isolated temp workspace.",
            "Inspect each surviving mutant diff and line number to separate genuine coverage gaps from strictly equivalent mutants.",
            "Add targeted boundary, exact-count (`>=` vs `>`), and minimal-perturbation negative assertion tests to kill every non-equivalent survivor.",
            "Re-run `titan-mutate` and `titan-check .` until survivors are killed, then record the `titan-mutate` SHA-256 receipt via `titan-receipts --workspace . record --gate titan-mutate --passed <files...>`.",
        ),
    ),
    SkillSpec(
        name="diff-audit",
        category="command",
        title="/diff-audit Grounded Change Review (VINCE V8)",
        description=(
            "Audit git diff hunks and modified files using titan-check and 5-provider titan-fusion "
            "with strict file and line grounding to emit a Ship or Block verdict."
        ),
        steps=(
            "Inspect pending changes via `git status --short`, `git diff --stat`, and `git diff` (or `git diff HEAD~1` when reviewing the latest commit).",
            "Run `titan-check .` across the workspace to verify linting, type checks, security scanning, and unit tests on the changed code.",
            "Run `titan-fusion <changed_paths...> --spec \"Audit diff hunks for regressions, invariants, boundary bugs, and security defects\"` for 5-provider cross-review with file/line validation.",
            "Verify every reported defect against actual `git diff` hunks and source lines, fixing confirmed issues and discarding ungrounded false positives.",
            "Deliver a concise **SHIP** or **BLOCK** verdict detailing audited files, gate results, verified `file:line` findings, and any remaining blockers.",
        ),
    ),
    SkillSpec(
        name="heal",
        category="command",
        title="/heal Iterative Root-Cause Repair (VINCE V8)",
        description=(
            "Run titan-check, consult Global_Bug_Ledger in Memory MCP if available, apply minimal "
            "iterative fixes until all checks pass, and record SHA-256 receipts."
        ),
        steps=(
            "Run `titan-check .` (or stack-specific test/lint commands) to capture all failing diagnostics and root causes.",
            "Query `Global_Bug_Ledger` in Memory MCP if available so prior root-cause constraints inform the repair.",
            "Apply minimal, surgical root-cause fixes one failure class at a time without weakening tests, assertions, or static-analysis rules.",
            "Re-run `titan-check .` after edits until exit code `0` with all checks passing.",
            "Record passing SHA-256 receipts with `titan-receipts --workspace . record --gate titan-check --passed <files...>` and commit novel root-cause rules to `Global_Bug_Ledger`.",
        ),
    ),
    SkillSpec(
        name="ship",
        category="command",
        title="/ship Pre-Release Gatekeeper (VINCE V8)",
        description=(
            "Verify titan-check, secret and untracked leak absence, titan-receipts stop-hook, "
            "version and README parity, and release tag readiness before shipping."
        ),
        steps=(
            "Run full local verification (`titan-check . --no-cloud` plus `ruff`, `mypy`, `bandit`, and `pytest -v`) and confirm zero failures or skipped assertions.",
            "Inspect `git status`, `git diff --cached`, and tracked files to confirm zero secrets (`keys.env`, `.env`, tokens, credentials) or stray files are staged.",
            "Verify version parity across `pyproject.toml`, package `__version__`, and `README.md` headers, command tables, and changelog notes.",
            "Record passing receipts via `titan-receipts --workspace . record` and confirm `titan-receipts --workspace . stop-hook` outputs `{\"continue\": true}`.",
            "Check `git tag -l` and release notes readiness, then report final ship status or run the approved commit, annotated tag, and release commands.",
        ),
    ),
)

SKILL_MAP: dict[str, SkillSpec] = {skill.name: skill for skill in VINCE_V8_SKILLS}

_LEGACY_CRYSTA_PREFIX = "# TITAN-VERIFY (CRYSTA"
_LEGACY_CRYSTA_SUFFIXES: tuple[str, ...] = (
    "with zero missing or stale receipts.",
    "with exact run commands.",
)


def _is_legacy_titan_rules(content: str) -> bool:
    """Return True when ``content`` is an unfenced prior Titan-Verify rules install."""
    stripped = content.strip()
    if not stripped.startswith(_LEGACY_CRYSTA_PREFIX):
        return False
    if "## KEYWORD ROUTER" not in stripped:
        return False
    return stripped.endswith(_LEGACY_CRYSTA_SUFFIXES)


def render_fenced_rules(rules_text: str = VINCE_V8_RULES) -> str:
    """Wrap ``rules_text`` inside ``<!-- TITAN-VERIFY:START -->``/``END`` markers."""
    body = rules_text.strip()
    return f"{TITAN_START_MARKER}\n{body}\n{TITAN_END_MARKER}\n"


def merge_fenced_rules(existing: str | None, rules_text: str = VINCE_V8_RULES) -> str:
    """Non-destructively insert or update the fenced Titan-Verify rules block."""
    fenced_block = render_fenced_rules(rules_text).rstrip("\n")
    if existing is None or not existing.strip():
        return f"{fenced_block}\n"

    start_count = existing.count(TITAN_START_MARKER)
    end_count = existing.count(TITAN_END_MARKER)
    if start_count != end_count:
        raise ValueError("Unbalanced TITAN-VERIFY start/end markers found; refusing to overwrite.")
    if start_count > 1:
        raise ValueError("Multiple TITAN-VERIFY marker blocks found; refusing to overwrite.")

    if start_count == 1:
        start_idx = existing.index(TITAN_START_MARKER)
        end_idx = existing.index(TITAN_END_MARKER)
        if end_idx < start_idx + len(TITAN_START_MARKER):
            raise ValueError("Inverted TITAN-VERIFY end marker before start marker.")
        prefix = existing[:start_idx]
        suffix = existing[end_idx + len(TITAN_END_MARKER) :]
        merged = f"{prefix}{fenced_block}{suffix}"
        return merged if merged.endswith("\n") else f"{merged}\n"

    if _is_legacy_titan_rules(existing):
        return f"{fenced_block}\n"

    preserved = existing.rstrip("\n")
    return f"{preserved}\n\n{fenced_block}\n"


def render_skill_md(skill: SkillSpec) -> str:
    """Render a bounded ``SKILL.md`` document with YAML frontmatter and numbered steps."""
    if "\n" in skill.name or "\n" in skill.description:
        raise ValueError(f"Skill frontmatter fields must be single-line: {skill.name!r}")
    steps_md = "\n".join(f"{idx}. {step}" for idx, step in enumerate(skill.steps, start=1))
    return (
        "---\n"
        f"name: {skill.name}\n"
        f"description: {skill.description}\n"
        "---\n\n"
        f"# {skill.title}\n\n"
        f"{steps_md}\n"
    )


def render_cursor_mdc(rules_text: str = VINCE_V8_RULES) -> str:
    """Wrap rules markdown in Cursor `.mdc` frontmatter with alwaysApply enabled."""
    frontmatter = (
        "---\n"
        "description: Titan-Verify (VINCE V8) verification protocol (@titan / @titan-max / @titan-gpu / @intelligence)\n"
        "alwaysApply: true\n"
        "---\n\n"
    )
    return frontmatter + rules_text


def render_stop_hook_script() -> str:
    """Generate the shared executable ``titan_stop_hook.py`` script for Claude Code and Codex CLI."""
    return '''#!/usr/bin/env python3
"""Blocking Stop hook for Claude Code and OpenAI Codex CLI (Titan-Verify VINCE V8)."""

from __future__ import annotations

import json
import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path


def main() -> int:
    """Evaluate Stop hook stdin and delegate receipt checks to ``titan-receipts``."""
    raw_stdin = ""
    if not sys.stdin.isatty():
        raw_stdin = sys.stdin.read()

    payload: dict[str, object] = {}
    if raw_stdin.strip():
        try:
            loaded = json.loads(raw_stdin)
            if isinstance(loaded, dict):
                payload = loaded
        except (json.JSONDecodeError, ValueError):
            payload = {}

    if payload.get("stop_hook_active") is True:
        return 0

    receipts_bin = shutil.which("titan-receipts")
    if not receipts_bin:
        return 0

    cwd_arg: str | None = None
    raw_cwd = payload.get("cwd")
    if isinstance(raw_cwd, str) and raw_cwd.strip():
        candidate = Path(raw_cwd).expanduser()
        if candidate.is_dir():
            cwd_arg = str(candidate)

    try:
        proc = subprocess.run(  # nosec B603
            [receipts_bin, "--workspace", ".", "stop-hook"],
            input=raw_stdin,
            capture_output=True,
            text=True,
            cwd=cwd_arg,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"titan-verify stop-hook error invoking titan-receipts: {exc}", file=sys.stderr)
        return 2

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        print(f"titan-verify stop-hook blocked (titan-receipts failed): {detail}", file=sys.stderr)
        return 2

    try:
        verdict = json.loads(proc.stdout)
    except (json.JSONDecodeError, ValueError):
        detail = (proc.stdout or proc.stderr or "invalid JSON verdict from titan-receipts").strip()
        print(f"titan-verify stop-hook blocked (malformed verdict): {detail}", file=sys.stderr)
        return 2

    if isinstance(verdict, dict) and verdict.get("continue") is True:
        return 0

    reason = ""
    if isinstance(verdict, dict):
        reason = str(verdict.get("reason") or verdict.get("decision") or "")
    if not reason:
        reason = (proc.stderr or proc.stdout or "Missing or stale verification receipts.").strip()
    print(f"titan-verify stop-hook blocked: {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
'''


def build_mcp_servers(npx_command: str) -> dict[str, dict[str, Any]]:
    """Build standard MCP server definitions anchored to the detected npx executable."""
    return {
        "playwright": {
            "command": npx_command,
            "args": ["-y", "@playwright/mcp@latest"],
        },
        "context7": {
            "command": npx_command,
            "args": ["-y", "@upstash/context7-mcp@latest"],
        },
        "memory": {
            "command": npx_command,
            "args": ["-y", "@modelcontextprotocol/server-memory"],
        },
        "fetch": {
            "command": npx_command,
            "args": ["-y", "mcp-fetch-server"],
        },
    }


__all__ = [
    "CRYSTA_V6_2_RULES",
    "CRYSTA_V6_RULES",
    "RULES_VERSION",
    "SKILL_MAP",
    "SkillSpec",
    "TITAN_END_MARKER",
    "TITAN_START_MARKER",
    "VINCE_V8_RULES",
    "VINCE_V8_SKILLS",
    "build_mcp_servers",
    "merge_fenced_rules",
    "render_cursor_mdc",
    "render_fenced_rules",
    "render_skill_md",
    "render_stop_hook_script",
]
