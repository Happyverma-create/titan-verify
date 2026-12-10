"""Crysta v6.2 verification rules and MCP server templates."""

from __future__ import annotations

from typing import Any

RULES_VERSION = "crysta-v6.2"

CRYSTA_V6_RULES = """# TITAN-VERIFY (CRYSTA v6.2) VERIFICATION PROTOCOL (@titan / @titan-max / @titan-gpu)

Cross-platform rule: Always double-quote file paths containing spaces.

## KEYWORD ROUTER (CHECK FIRST ON EVERY MESSAGE)
1. NO `@titan`, `@titan-max`, or `@titan-gpu`: Standard mode. Answer or edit directly in minimal turns. Do not run cloud jobs, 500-case fuzzing, browser verification, or second-model critics unless requested.
2. CONTAINS `@titan`: Execute Gates 1, 2, 3, 5 (when UI/HTML is present), and 6 below.
3. CONTAINS `@titan-max`: Execute Gates 1 through 6 below using single-pass OpenRouter critic (`titan-critic --spec`) in Gate 4.
4. CONTAINS `@titan-gpu`: Execute Gates 1 through 6 in autonomous mode: run `titan-critic --gpu-ensemble` in Gate 4, then automatically execute `titan-corpus record`, `Global_Bug_Ledger` memory commit, and `titan-train --auto` in Gate 6 with zero manual user commands.

---

## CRYSTA v6.2 VERIFICATION GATES (ACTIVE ON @titan, @titan-max, OR @titan-gpu)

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

### GATE 4: SPEC + CODE CRITIC (@titan-max AND @titan-gpu ONLY)
- `@titan-max`: Run `titan-critic --spec <spec_file> <core_files...>` via OpenRouter (`openrouter/free` -> `nvidia/nemotron-3.5-super-vl:free` -> `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`) -> Kaggle 32B GPU -> Kaggle 7B CPU.
- `@titan-gpu`: Run `titan-critic --gpu-ensemble --spec <spec_file> <core_files...>` to execute OpenRouter AND Kaggle Dual-T4 GPU concurrently (mounting `<username>/crysta-critic-weights` when available, auto-falling back to Kaggle 7B CPU if T4 GPUs queue >120s or hit quota) and deduplicate merged findings. Patch valid defects and re-run Gate 3 if core code changed.

### GATE 5: PARITY, 60FPS BUDGET, SPATIAL DOM PROBE & VISION (FOR UI / HTML)
1. Cross-Language Parity: If logic exists in both Python and JS, verify via `browser_evaluate` on identical deterministic inputs that tolerances (`1e-9`), ULP comparisons, and outputs match.
2. 4-Preset Simulation & 60FPS Budget: Drive UI controls via `browser_evaluate` for 400 frames each across: (a) Default, (b) Conservative (`drift == 0`), (c) 100x Hyper-Burst, and (d) Simultaneous Max-Load Extreme. Assert 0 console errors, 0 `NaN`/`Inf` readouts, 0 violations, `p95_step_ms <= 16.0`, and valid `window.__SIM_STATE__` invariants.
3. Spatial DOM & XSS Probe: Inject `titan_verify/dom_probe.js` via Playwright `browser_evaluate` to assert 0 unintended bounding-box overlaps, 0 clipped labels (`scrollWidth > clientWidth`), XSS input safety (`window.__xss === undefined`, `textContent` over `innerHTML`), `p95 <= 16.0ms`, and clean `window.__SIM_STATE__`.
4. Composite Vision Check: Capture Desktop (`1440x900`) and Mobile (`390x844`), stitch into one PNG (`max-width: 1200px`), inspect visually for clipping, overlap, horizontal overflow, or formatting defects, patch via targeted diffs, and stop temporary local servers immediately.

### GATE 6: BUG LEDGER COMMIT, CORPUS RECORD & AUTONOMOUS TRAINING
- Bug Ledger Commit: Create or append to `Global_Bug_Ledger` in `memory` MCP with concise 1-line rules for every root-cause bug discovered and fixed during the task.
- `@titan-gpu` Autonomous Loop (Zero Manual Commands): For every defect discovered and fixed, automatically run `titan-corpus record --spec "<invariant>" --buggy "<before>" --defect "<root_cause>" --fixed "<after>"` (auto-redacted into `~/.titan-verify/training_corpus.jsonl`), then run `titan-train --auto` (which checks `~/.titan-verify/corpus_state.json` and pushes a non-blocking Dual-T4 QLoRA job whenever `untrained_count >= 10`).
- Deliver a concise verified summary with exact run commands.

### ENVIRONMENT & EXECUTION POLICY
- Auto-decide environment setup without pausing for A/B prompts when user-space installs (`~/.local`, `.venv`) or Docker fallbacks work cleanly.

### @intelligence (Frixion v7 — Copilot Fusion + Executable Red-Team)
- Strict superset of `@titan-gpu` (inherits Gates 1-6, Kaggle Dual-T4 ensemble with 360s timeout / 7B CPU fallback / graceful cloud-quorum degradation, corpus logging, and auto-QLoRA).
- **Gate 0 (Pre-Mortem):** Before editing code, list input shapes/boundaries, Docker/environment parity, and host RAM/timeout caps.
- **Gate 4 (Copilot Fusion + Red-Team):** After `titan-check` passes, run `titan-fusion <target> --spec '<concise spec>' --gpu --corpus ~/.titan-verify/training_corpus.jsonl` (omit `--gpu` if Kaggle is unavailable). Rotates across all 5 configured providers: OpenRouter (`openrouter/free`, `nvidia/nemotron-3.5-super-vl:free`, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`), NVIDIA NIM (`nvidia/nemotron-3.5-super-vl-120b-a12b`, `nvidia/nemotron-3.5-lightning-30b-a3b`, `nvidia/nemotron-3-ultra-550b-a55b`), Cohere (`command-a-03-2025`, `command-a-plus-05-2026`), Requesty (`google/gemma-4-31b-it`, `nvidia/nemotron-3.5-lightning-30b-a3b`), and Groq (`openai/gpt-oss-120b`, `qwen/qwen3.8-27b`), with language-aware Python/Go Red-Team synthesis and strict file/line defect grounding.
- **Execution-Grounded Fix Loop:** Fix all `proven_red_team_failures` first, then `arbiter_patch_plan` items, and re-run `titan-fusion` until `approved` is `true` (exit code 0).

## `@intelligence` On-Disk Receipt Enforcement
- At the start of any `@titan`, `@titan-max`, `@titan-gpu`, or `@intelligence` run, explicitly run `titan-receipts --workspace . arm --prompt "@intelligence"` so `.titan-verify/receipts.json` is initialized on disk.
- After each passing verification gate (`titan-check`, `titan-mutate`, `titan-critic`, `titan-adversary`, `titan-fusion`), explicitly record its SHA-256 receipt with `titan-receipts --workspace . record --gate <gate_name> --passed <modified_files...>`.
- Before concluding any `@intelligence` or `@titan*` task, run `titan-receipts --workspace . stop-hook` and confirm `"continue": true` with zero missing or stale receipts.
"""

CRYSTA_V6_2_RULES = CRYSTA_V6_RULES


def render_cursor_mdc(rules_text: str = CRYSTA_V6_RULES) -> str:
    """Wrap rules markdown in Cursor `.mdc` frontmatter with alwaysApply enabled."""
    frontmatter = (
        "---\n"
        "description: Titan-Verify (Crysta v6.2) verification protocol (@titan / @titan-max / @titan-gpu)\n"
        "alwaysApply: true\n"
        "---\n\n"
    )
    return frontmatter + rules_text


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
