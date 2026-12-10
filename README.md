# Titan-Verify (VINCE V8)

[![PyPI version](https://img.shields.io/pypi/v/titan-verify.svg)](https://pypi.org/project/titan-verify/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-blue.svg)](#click-by-click-beginner-setup-guide-windows-macos-and-linux)
[![Agents](https://img.shields.io/badge/agents-Antigravity%20%7C%20Claude%20Code%20%7C%20Codex%20CLI%20%7C%20Cursor-brightgreen.svg)](#step-5-enable-rules-skills--stop-hooks-in-your-coding-agent-ui)

Cross-platform verification protocol, 9 native slash-command skills, blocking `Stop` hooks, AST symbol indexer, low-priority local-first test runner, AST/lexical mutation harness, spatial DOM probe, concurrent GPU ensemble critic, multi-provider Copilot Fusion & Red-Team execution engine (`@intelligence`), anonymized bug corpus, and non-blocking Kaggle Dual-T4 QLoRA trainer for **Google Antigravity**, **Claude Code**, **OpenAI Codex CLI**, and **Cursor**.

---

## VINCE V8 (`v0.8.0`) Highlights

* **Native First-Class Support for Antigravity, Claude Code & OpenAI Codex CLI:** Single-command `titan-install --targets all` (or `--targets antigravity,claude,codex`) non-destructively injects fenced `<!-- TITAN-VERIFY:START -->` / `<!-- TITAN-VERIFY:END -->` rule blocks into `~/.gemini/GEMINI.md`, `~/.gemini/config/GEMINI.md`, `~/.claude/CLAUDE.md`, and `~/.codex/AGENTS.md` without clobbering existing user instructions.
* **9 Native `SKILL.md` Workflows (27 Installed Skill Files Across 3 Agents):** Single source of truth in `titan_verify/rules.py` generates all 9 skills (4 verification modes + 5 new VINCE V8 power commands) cleanly into `~/.gemini/config/skills/`, `~/.claude/skills/`, and `~/.codex/skills/`.
* **Native Blocking `Stop` Hooks (`titan_stop_hook.py`):** Installs executable `0755` `titan_stop_hook.py` hooks and merges non-destructively into Claude Code (`~/.claude/settings.json` under `hooks.Stop`) and OpenAI Codex CLI (`~/.codex/hooks.json` under `hooks.Stop`), while keeping Antigravity (`~/.gemini/config/hooks.json`) synced and JSON-validated. Exits `0` on `stop_hook_active: true`, absent `titan-receipts`, or `{"continue": true}`, and exits `2` with stderr diagnostics on stale/missing receipts.

### VINCE V8 9-Command Reference

| Command | Kind | Agent Invocation | Purpose & Workflow |
| :--- | :--- | :--- | :--- |
| **`intelligence`** | Mode | `/intelligence` / `$intelligence` | Full Gate 0-6 autonomous verification: Pre-Mortem, Memory MCP recall, TDD `<crysta_spec>`, `titan-check`, `titan-mutate`, 5-provider `titan-fusion` Red-Team, and SHA-256 receipts. |
| **`titan`** | Mode | `/titan` / `$titan` | Standard local verification: `<crysta_spec>`, TDD, `titan-map`, `titan-check` + `titan-mutate`, UI `dom_probe.js` if applicable, and SHA-256 receipts. |
| **`titan-max`** | Mode | `/titan-max` / `$titan-max` | Deep verification: local `titan-check` + `titan-mutate` plus single-pass OpenRouter `titan-critic --spec` audit and SHA-256 receipts. |
| **`titan-gpu`** | Mode | `/titan-gpu` / `$titan-gpu` | Remote GPU critic mode: concurrent OpenRouter + Kaggle Dual-T4 / 7B CPU fallback via `titan-critic --gpu-ensemble`, corpus logging, and QLoRA auto-training. |
| **`redteam`** | Power | `/redteam` / `$redteam` | Adversarial bug hunt via 5-provider `titan-fusion`, executing compile-gated Go `*_test.go` / Python reproducers in isolated temp workspaces and converting proven failures into permanent regression tests. |
| **`mutate`** | Power | `/mutate` / `$mutate` | Run `titan-mutate` on recently modified files (`git diff --name-only`), diagnose surviving mutants, add targeted invariant/boundary tests to kill survivors, and re-verify. |
| **`diff-audit`** | Power | `/diff-audit` / `$diff-audit` | Scope `titan-check` + 5-provider `titan-fusion` (with strict file/line grounding) to `git diff` hunks/files and deliver a structured **SHIP / BLOCK** verdict. |
| **`heal`** | Power | `/heal` / `$heal` | Run `titan-check`, query `Global_Bug_Ledger` in Memory MCP if available, iteratively apply minimal root-cause fixes until all checks pass, and record SHA-256 `titan-receipts`. |
| **`ship`** | Power | `/ship` / `$ship` | Pre-release gatekeeper verifying `titan-check`, secret/untracked leak checks (no `keys.env`/tokens staged), `titan-receipts stop-hook`, version/README parity, and release tag/changelog readiness. |

---

## Architecture Overview (VINCE V8 / `v0.8.0`)

Titan-Verify (VINCE V8) enforces invariant-driven verification across keyword-routed rigor levels and 9 native slash commands without slowing down everyday edits:

* **Gate 0 — Pre-Mortem & Invariant Checklist (`titan-fusion` / `titan_verify/fusion.py`):** Before implementation or patching in `@intelligence` mode, enumerates input shapes, boundary conditions, Docker/environment parity, and host RAM/timeout caps.
* **Gate 1 — Pre-Code Contract & TDD (`rules.py`):** Queries `Global_Bug_Ledger` in memory MCP before designing, outputs a concise `<crysta_spec>` stating mathematical/domain invariants and boundary conditions, and writes failing tests first (TDD) before implementation code.
* **Gate 2 — AST Symbol & Dependency Mapper (`titan-map` / `titan_verify/repo_map.py`):** Zero-dependency <0.2s workspace indexer (`ast` for Python plus compiled regex extractors for TS/JS, Rust, C/C++, Go, and SQL) emitting definitions, imports, and call edges so multi-file edits preserve caller contracts.
* **Gate 3 — Local-First Polyglot Runner (`titan-check` / `titan_verify/local_runner.py`):** Executes checks locally first under `os.nice(19)` and CPU affinity capped at `max(1, cpu_count // 2)` cores to keep desktop sessions responsive. Auto-detects Python (`ruff`, `mypy --strict`, `bandit`, `pytest`), Go (`go.mod` workspaces running `go vet ./...` and `go test ./...`), TS/JS (`tsc --noEmit --strict`, `vitest`, or `node --check`), C/C++/Rust (`-fsanitize=address,undefined`, `cargo clippy/test`), and `.sql` (in-memory `sqlite3` duplicate-join fan-out and NULL grain checks). Extracts leading `KEY=VALUE` environment assignments in `--cmd` before executable lookup and applies a 120s default per-step timeout before bursting to `run_on_kaggle.py`.
* **Gate 4 — Multi-Provider Reasoning, Red-Team Execution & Ensemble Critic:**
  * **Default (`@titan-max`):** Audits `<crysta_spec>` and multi-file code together via OpenRouter (`openrouter/free` -> `nvidia/nemotron-3.5-super-vl:free` -> `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`), expanding directories recursively, failing closed on empty payloads, logging full HTTP error bodies, and cascading to Kaggle 32B GPU -> Kaggle 7B CPU only when no valid API key is configured or OpenRouter is unavailable.
  * **GPU Ensemble (`@titan-gpu` via `--gpu-ensemble`):** Executes OpenRouter and Kaggle Dual-T4 GPU concurrently (`concurrent.futures`), mounts `<username>/crysta-critic-weights` via `dataset_sources` when available, falls back to Kaggle 7B CPU if T4 GPUs queue >120s or hit quota, and deduplicates merged findings.
  * **Frixion v7 Copilot Fusion (`@intelligence` via `titan-fusion`):** Strict superset of `@titan-gpu`. Resolves all relative paths via `.expanduser().resolve()`, expands directories across supported source languages, and fails closed on empty payloads. Runs a concurrent Best-of-N Multi-Agent Verification (BoN-MAV) tournament across 3 orthogonal axes (`invariants`, `boundaries`, `runtime`) plus **Executable Language-Aware Red-Team Synthesis** (compiles and runs `*_test.go` tests via `go test -c` / `go test` for Go repos and `ast.parse`-checked Python reproducers for Python repos inside RAM/timeout-capped isolated workspaces) and an **Execution-Grounded Arbiter** that validates defect file/line citations against audited line counts. Rotates primary axes and failovers across all 5 configured providers (**OpenRouter**, **NVIDIA NIM**, **Cohere**, **Requesty**, **Groq**) with control-char key sanitization (`keys.env` fallback), NIM Nemotron `enable_thinking=False` + `reasoning_content` fallback (`8192` `max_tokens`), Requesty concurrency serialization, Groq prompt-budget bounds, and configurable `--gpu-timeout` (default 360s) with graceful cloud-quorum degradation.
* **Gate 5 — In-Memory AST & Lexical Mutation Harness (`titan-mutate` / `titan_verify/mutator.py`):** Generates targeted boundary, operator, boolean, and constant mutants (`< <-> <=`, `+ <-> -`, `== <-> !=`, `&& <-> ||`, numeric constants) in an isolated temp workspace for Python (`pytest -x -q`) and Go (`go test ./...`), returning a structured `skipped` report for unsupported languages.
* **Gate 5 (UI) — Spatial DOM & Simulation Probe (`titan_verify/dom_probe.js`):** Runs via Playwright `browser_evaluate` using an `O(N log N)` sweep-line overlap check to assert 0 unintended bounding-box overlaps, 0 clipped labels (`scrollWidth > clientWidth`), horizontal overflow absence, XSS input safety (`window.__xss === undefined`), `p95 <= 16.0ms` frame times, and programmatic invariants on `window.__SIM_STATE__`.
* **Gate 6 — Self-Populating Anonymized Bug Corpus, Receipts & Async QLoRA Trainer (`titan-corpus` / `titan-receipts` / `titan-train`):** Maintains `~/.titan-verify/training_corpus.jsonl` (pre-seeded with 15 adversarial bug-fix pairs, auto-redacting usernames, home paths, and credential prefixes), enforces SHA-256 on-disk gate receipts (`titan-receipts --workspace . arm` / `record` / `stop-hook`) for `@titan*` and `@intelligence` modes alongside synced `rules.py` / `~/.gemini/GEMINI.md` policies, and pushes non-blocking Dual-T4 QLoRA jobs when `untrained_count >= 10`.

---

## What's New in `v0.7.5`

* **`titan-check` Go & Env Parsing:** Automatic `go.mod` / `.go` stack detection (`go vet ./...`, `go test ./...`), 120s per-step default timeout (preventing linter runs from starving test steps), and leading `KEY=VALUE` env-var extraction in `--cmd`.
* **`titan-mutate` Go Support & Clean Skips:** Lexical Go mutator running `go test ./...` inside an isolated temporary workspace copy (filtering build-failed compile artifacts) plus structured `status="skipped"` reporting on unsupported languages.
* **`titan-fusion` & `titan-critic` Path & Payload Hardening:** Recursive source directory expansion skipping VCS/build/`vendor` dirs, `.expanduser().resolve()` path normalization to eliminate relative path doubling when invoking `titan-critic`, and fail-closed empty-payload guards.
* **5-Provider Rotation, Reasoning-Model & HTTP 400 Fixes:** Control-character env-key sanitization with `~/.titan-verify/keys.env` fallback, full `HTTPError` response body logging with automatic parameter-stripped 400 retry, removal of retired `nvidia/nemotron-3.5-lightning:free`, NVIDIA NIM Nemotron `enable_thinking=False` + `reasoning_content` fallback (`8192` `max_tokens`), true 5-provider primary rotation (`openrouter`, `nvidia-nim`, `cohere`, `requesty`, `groq`) with Requesty concurrency=1 cooldown and Groq input bounds, and Kaggle 32B GPU -> 7B CPU fallback with `--gpu-timeout` (default 360s) and graceful cloud-quorum degradation.
* **Go-Aware Red-Team & File/Line Grounding:** Generates and compile-checks runnable Go `*_test.go` tests for Go repositories, prevents mid-string truncation via `8192` `max_tokens` and pre-execution syntax checks, and downgrades speculative critic citations to nonexistent files or out-of-range lines.
* **Synced Rules & Receipt Enforcement:** Synced `titan_verify/rules.py`, `~/.gemini/GEMINI.md`, and `~/.gemini/config/hooks.json` with auto-decide environment policy, updated 5-provider pool documentation, and SHA-256 `titan-receipts` enforcement.

---

## Trigger Modes

| Prompt Keyword | Mode | Active Gates & Behavior |
| :--- | :--- | :--- |
| *(None)* | **Standard** | Minimal-turn direct answers and edits; skips cloud runs, 500-case fuzzing, browser checks, and second-model critics unless requested. |
| **`@titan`** | **Local + UI Verification** | Gates 1, 2, 3, 5 (when UI/HTML is present), and 6: memory recall, `<crysta_spec>` + TDD, `titan-map`, Hypothesis + extreme-corner + `titan-mutate` checks via `titan-check`, `dom_probe.js` + composite vision, and `Global_Bug_Ledger` commit. |
| **`@titan-max`** | **Full + OpenRouter Critic** | Gates 1 through 6: all `@titan` gates plus Gate 4 single-pass `titan-critic --spec` audit (OpenRouter -> Kaggle 32B GPU -> Kaggle 7B CPU). |
| **`@titan-gpu`** | **Autonomous Ensemble + QLoRA** | Gates 1 through 6: runs concurrent `titan-critic --gpu-ensemble --spec` in Gate 4 (OpenRouter + Kaggle Dual-T4 GPU with `<username>/crysta-critic-weights` mount and 120s CPU fallback), then automatically executes `titan-corpus record`, `Global_Bug_Ledger` commit, and `titan-train --auto` in Gate 6. |
| **`@intelligence`** | **Frixion v7 Copilot Fusion + Red-Team** | Strict superset of `@titan-gpu`. Adds Gate 0 Pre-Mortem Checklist, multi-provider BoN-MAV (`invariants`, `boundaries`, `runtime`) with circuit-breaker failover across NVIDIA NIM / Cohere / Requesty / Groq, executable Red-Team counterexample synthesis, and Execution-Grounded Arbiter patch synthesis. |

---

## Click-by-Click Beginner Setup Guide (Windows, macOS, and Linux)

### Step 1: Install Python 3.10+ and Node.js LTS

**Windows:**
1. Open [python.org/downloads](https://www.python.org/downloads/), download Python, and check **Add python.exe to PATH** during install.
2. Open [nodejs.org](https://nodejs.org/) and install **Node.js (LTS)**.
3. Verify in PowerShell:
```powershell
python --version
node --version
npx --version
```

**macOS:**
```bash
brew install python node
python3 --version && node --version && npx --version
```

**Linux (Debian / Ubuntu):**
```bash
sudo apt update && sudo apt install -y python3 python3-pip python3-venv nodejs npm
python3 --version && node --version && npx --version
```

### Step 2: Set Up Free API Keys (Gate 4 & `@intelligence` Failover Pool)

`titan-fusion` automatically uses whichever provider keys are exported in your environment and fails over across them if any single model hits a rate limit or timeout:

| Provider | Environment Variable | Hosted Models in Default Pool |
| :--- | :--- | :--- |
| **OpenRouter** | `OPENROUTER_API_KEY` (or `~/.gemini/openrouter_key`) | `openrouter/free`, `nvidia/nemotron-3.5-super-vl:free`, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` |
| **NVIDIA NIM** | `NVIDIA_API_KEY` | `nvidia/nemotron-3.5-super-vl-120b-a12b`, `nvidia/nemotron-3.5-lightning-30b-a3b`, `nvidia/nemotron-3-ultra-550b-a55b` |
| **Cohere** | `COHERE_API_KEY` | `command-a-03-2025`, `command-a-plus-05-2026` |
| **Requesty** | `REQUESTY_API_KEY` | `google/gemma-4-31b-it`, `nvidia/nemotron-3.5-lightning-30b-a3b` |
| **Groq** | `GROQ_API_KEY` | `openai/gpt-oss-120b`, `qwen/qwen3.8-27b` |

**macOS / Linux (Bash):**
```bash
export NVIDIA_API_KEY="nvapi-..."
export COHERE_API_KEY="..."
export REQUESTY_API_KEY="..."
export GROQ_API_KEY="gsk_..."
export OPENROUTER_API_KEY="sk-or-..."
```

**Windows (PowerShell):**
```powershell
setx NVIDIA_API_KEY "nvapi-..."
setx COHERE_API_KEY "..."
setx REQUESTY_API_KEY "..."
setx GROQ_API_KEY "gsk_..."
setx OPENROUTER_API_KEY "sk-or-..."
```


*(For GUI coding agents like Antigravity and Cursor whose shells skip `~/.bashrc`, save these `KEY=VALUE` lines in `~/.titan-verify/keys.env` with `chmod 600` — `titan-fusion` loads that file automatically.)*

### Step 3: Unlock Your Free Kaggle Cloud Server & Save Credentials

1. Sign in at [kaggle.com](https://www.kaggle.com/) -> profile picture -> **Settings** -> **Phone Verification** (unlocks internet and GPUs in Kaggle kernels).
2. Note your **Username** under **Account -> Username**, then scroll to **API** and generate a token (`access_token` + `username`) or legacy `kaggle.json`.

**macOS / Linux (Bash):**
```bash
mkdir -p ~/.kaggle
printf '%s\n' 'YOUR_KAGGLE_USERNAME' > ~/.kaggle/username
printf '%s\n' 'YOUR_KAGGLE_ACCESS_TOKEN' > ~/.kaggle/access_token
chmod 600 ~/.kaggle/username ~/.kaggle/access_token
```

**Windows (PowerShell):**
```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.kaggle" | Out-Null
Set-Content -NoNewline -Path "$HOME\.kaggle\username" -Value "YOUR_KAGGLE_USERNAME"
Set-Content -NoNewline -Path "$HOME\.kaggle\access_token" -Value "YOUR_KAGGLE_ACCESS_TOKEN"
```

### Step 4: Install Titan-Verify & Configure Agent Rules, Skills & Hooks

**From PyPI:**
```bash
pip install --upgrade "titan-verify[cloud]" && titan-install --targets all
```

**From Source:**
```bash
git clone https://github.com/Happyverma-create/titan-verify.git
cd titan-verify
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[cloud]" && titan-install --targets all --skip-mcp
```

### Step 5: Enable Rules, Skills & Stop Hooks in Your Coding Agent UI

* **Google Antigravity (`/` menu):** Rules live in `~/.gemini/GEMINI.md` and `~/.gemini/config/GEMINI.md`, hooks in `~/.gemini/config/hooks.json`, and all 9 skills in `~/.gemini/config/skills/`. Set reasoning mode to **Extra** (or **High**), terminal execution to **Turbo**, and invoke any command via `/intelligence`, `/titan`, `/redteam`, `/mutate`, `/diff-audit`, `/heal`, or `/ship`.
* **Claude Code (`/` menu + `/reload-skills`):** Rules are fenced inside `~/.claude/CLAUDE.md`, all 9 skills in `~/.claude/skills/`, and the blocking Stop hook (`~/.claude/hooks/titan_stop_hook.py`) is merged under `hooks.Stop` in `~/.claude/settings.json`. Run `/reload-skills` in an active Claude Code session (or restart `claude`) to load all 9 slash commands.
* **OpenAI Codex CLI (`$` / `/skills` + `/hooks`):** Rules are fenced inside `~/.codex/AGENTS.md`, all 9 skills in `~/.codex/skills/`, and the blocking Stop hook (`~/.codex/hooks/titan_stop_hook.py`) is merged under `hooks.Stop` in `~/.codex/hooks.json` (without deprecated `config.toml` feature flags). Run `/hooks` once inside Codex CLI to trust the Stop hook, and invoke skills via `$name` (e.g. `$redteam`, `$ship`) or `/skills`.
* **Cursor:** Verify `~/.cursor/rules/titan-verify.mdc` (`alwaysApply: true`) and MCP tools (`playwright`, `context7`, `memory`, `fetch`), then start a **New Chat** in Agent mode.

### Step 6: Chat Prompts & Standalone CLI Usage

```bash
titan-map .
titan-check .
titan-check --cmd "ENV_VAR=value go test ./..." .
titan-mutate . --count 5
titan-fusion path/to/target_or_dir --spec "Verify invariants and boundary conditions" --gpu-timeout 360
titan-critic --gpu-ensemble --spec spec.md src/
titan-receipts --workspace . arm --prompt "@intelligence"
titan-receipts --workspace . stop-hook
titan-corpus stats --json
titan-train --auto
```

---

## Development Checks

```bash
ruff check .
mypy --strict titan_verify tests
bandit -r titan_verify
PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider
```

## License

MIT — see [LICENSE](LICENSE)
