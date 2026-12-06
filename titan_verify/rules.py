"""Canonical v5 Omega verification rules and MCP server templates."""

from __future__ import annotations

from typing import Any

RULES_VERSION = "v5-omega"

V5_OMEGA_RULES = """# TITAN-VERIFY v5 OMEGA SELF-LEARNING PROTOCOL (@titan / @titan-max)

Cross-platform rule: Always double-quote file paths containing spaces.

## STRICT KEYWORD ROUTER (CHECK FIRST ON EVERY MESSAGE)
1. NO `@titan` or `@titan-max`: Standard fast mode. Answer or edit directly in minimal turns to conserve tokens. Do NOT run Kaggle cloud jobs, 500-case fuzzing, or multi-viewport Playwright pipelines unless explicitly requested.
2. CONTAINS `@titan`: Execute Gates 1, 2, 3, 5 (when UI/HTML is present), and 6 below.
3. CONTAINS `@titan-max`: Execute ALL Gates (1 through 6) below (Gate 4 auto-cascades `OpenRouter -> Kaggle 32B GPU -> Kaggle 7B CPU` so it NEVER skips).

---

## v5 OMEGA VERIFICATION GATES (ACTIVE ONLY ON @titan OR @titan-max)

### GATE 1: SELF-LEARNING MEMORY CHECK & ADVERSARIAL BLUEPRINT
1. Cross-Project Mistake Recall (Mandatory): Query `memory` MCP for `Global_Bug_Ledger` AND current project entities before designing so you NEVER repeat previously solved traps (e.g., 1-ULP float inequality drift, coupled constraint fighting, unanchored negative PE baselines, XSS DOM sinks, or tar path traversal).
2. Output a `<140-word` `<blueprint>` comparing 2 designs and listing 4 hostile failure modes: (a) simultaneous max-load crush, (b) coupled constraint contention, (c) reference-frame baseline anchoring, and (d) `O(N^2)` frame-time bounds.

### GATE 2: ZERO-GUESS DOCS
- Query `context7` or `fetch` MCP strictly for uncertain or fast-moving library APIs (concise snippets only).

### GATE 3: CLOUD FUZZ + STATIC/SECURITY SUITE + MUTATION SABOTAGE PROOF
1. Write `pytest` + `hypothesis` (500+ examples) + `ruff` + `mypy --strict` + `bandit` security scan.
2. Simultaneous Extreme-Corner Suite: Deterministically push all sliders/parameters to simultaneous extremes for 500+ ticks/iterations asserting 0 invariant violations after projection/validation finishes.
3. Mutation Sabotage Check: Include at least 1 negative assertion test feeding a synthetic `2e-8` (or domain-equivalent) violation into the invariant/security detector to prove the test catches leaks and is never hollow.
4. Execute locally or offload to Kaggle CPU via `titan-run --dir .` (or `python3 ~/kaggle_bridge/run_on_kaggle.py --dir .`), piping `pytest -q --tb=short | tail -n 35`. Self-heal via targeted diffs until exit code 0.

### GATE 4: GUARANTEED SECOND-MODEL CRITIC (@titan-max ONLY)
- Run `titan-critic <core_files...>` (multi-file `nargs="+"`, or `python3 ~/kaggle_bridge/kaggle_critic.py "<file1>" "<file2>"`). Cascade: `OpenRouter -> Kaggle 32B GPU (zstd + Ollama) -> Kaggle 7B CPU`. Patch all valid math, convergence, concurrency, security, or cross-port defects found, and re-verify Gate 3 if core code changed.

### GATE 5: GOLDEN-TRACE PARITY + 60FPS SLIDER TORTURE + XSS + COMPOSITE VISION (FOR UI / HTML)
1. Cross-Language Golden Parity: If logic exists in both Python and JS, verify via `browser_evaluate` on identical deterministic inputs that tolerances (`1e-9`), ULP comparisons, and outputs match.
2. 4-Preset Slider Torture + 60FPS Budget: Drive UI controls via `browser_evaluate` for 400 frames each across: (a) Default, (b) Conservative (`drift == 0`), (c) 100x Hyper-Burst, and (d) Simultaneous Max-Load Extreme Crush. Assert 0 console errors, 0 `NaN`/`Inf` readouts, 0 violations, AND `p95_step_ms <= 16.0` (60+ FPS).
3. XSS Check: Inject untrusted payloads (e.g. `<img src=x onerror=window.__xss=1>` and `"><script>window.__xss=1</script>`) into rendered inputs, URL parameters, and labels via `browser_evaluate`; assert `window.__xss === undefined` and safe DOM APIs (`textContent`) instead of raw `innerHTML`.
4. Single-Image Stitched Composite Vision Check: Capture Desktop (`1440x900`) and Mobile (`390x844`), stitch into one PNG (`max-width: 1200px`), visually inspect with native vision for clipping, overlap, horizontal overflow, or bad formatting, patch via diffs, and kill any temporary local server immediately.

### GATE 6: AUTO-LEARNING MISTAKE COMMIT & SUMMARY
- Self-Learning Commit (Mandatory): Create or append to `Global_Bug_Ledger` in `memory` MCP with concise 1-line rules for every root-cause bug discovered and fixed during this build so future projects inherit the lesson automatically.
- Deliver a concise verified summary with exact run commands.
"""


def render_cursor_mdc(rules_text: str = V5_OMEGA_RULES) -> str:
    """Wrap rules markdown in Cursor `.mdc` frontmatter with alwaysApply enabled."""
    frontmatter = (
        "---\n"
        "description: Titan Verify v5 Omega self-learning verification protocol (@titan / @titan-max)\n"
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
