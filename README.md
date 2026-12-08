# Titan-Verify (Frixion v7)

[![PyPI version](https://img.shields.io/pypi/v/titan-verify.svg)](https://pypi.org/project/titan-verify/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-blue.svg)](#click-by-click-beginner-setup-guide-windows-macos-and-linux)
[![Agents](https://img.shields.io/badge/agents-Claude%20Code%20%7C%20Antigravity%20%7C%20Cursor-brightgreen.svg)](#step-5-enable-rules--permissions-in-your-coding-agent-ui)

Cross-platform verification protocol, AST symbol indexer, low-priority local-first test runner, AST mutation harness, spatial DOM probe, concurrent GPU ensemble critic, multi-provider Copilot Fusion & Red-Team execution engine (`@intelligence`), anonymized bug corpus, and non-blocking Kaggle Dual-T4 QLoRA trainer for **Claude Code**, **Google Antigravity**, and **Cursor**.

---

## Architecture Overview (Frixion v7 / `v0.7.1`)

Titan-Verify (Frixion v7) enforces invariant-driven verification across five keyword-routed rigor levels without slowing down everyday edits:

* **Gate 0 — Pre-Mortem & Invariant Checklist (`titan-fusion` / `titan_verify/fusion.py`):** Before implementation or patching in `@intelligence` mode, enumerates input shapes, boundary conditions, Docker/environment parity, and host RAM/timeout caps.
* **Gate 1 — Pre-Code Contract & TDD (`rules.py`):** Queries `Global_Bug_Ledger` in memory MCP before designing, outputs a concise `<crysta_spec>` stating mathematical/domain invariants and boundary conditions, and writes failing tests first (TDD) before implementation code.
* **Gate 2 — AST Symbol & Dependency Mapper (`titan-map` / `titan_verify/repo_map.py`):** Zero-dependency <0.2s workspace indexer (`ast` for Python plus compiled regex extractors for TS/JS, Rust, C/C++, Go, and SQL) emitting definitions, imports, and call edges so multi-file edits preserve caller contracts.
* **Gate 3 — Local-First Polyglot Runner (`titan-check` / `titan_verify/local_runner.py`):** Executes checks locally first under `os.nice(19)` and CPU affinity capped at `max(1, cpu_count // 2)` cores to keep desktop sessions responsive. Auto-detects Python (`ruff`, `mypy --strict`, `bandit`, `pytest`), TS/JS (`tsc --noEmit --strict`, `vitest`, or `node --check`), C/C++/Rust (`-fsanitize=address,undefined`, `cargo clippy/test`), and `.sql` (in-memory `sqlite3` duplicate-join fan-out and NULL grain checks). Bursts to `run_on_kaggle.py` only when `--cloud` is passed, local tools are missing, or execution exceeds 25s.
* **Gate 4 — Multi-Provider Reasoning, Red-Team Execution & Ensemble Critic:**
  * **Default (`@titan-max`):** Audits `<crysta_spec>` and multi-file code together via OpenRouter (`qwen/qwen3-coder:free` -> `openai/gpt-oss-120b:free`, 25s timeout), cascading to Kaggle 32B GPU -> Kaggle 7B CPU only when no API key is configured or OpenRouter is unavailable.
  * **GPU Ensemble (`@titan-gpu` via `--gpu-ensemble`):** Executes OpenRouter and Kaggle Dual-T4 GPU concurrently (`concurrent.futures`), mounts `<username>/crysta-critic-weights` via `dataset_sources` when available, falls back to Kaggle 7B CPU if T4 GPUs queue >120s, and deduplicates merged findings.
  * **Frixion v7 Copilot Fusion (`@intelligence` via `titan-fusion`):** Strict superset of `@titan-gpu`. Runs a concurrent Best-of-N Multi-Agent Verification (BoN-MAV) tournament across 3 orthogonal axes (`invariants`, `boundaries`, `runtime`) plus **Executable Red-Team Counterexample Synthesis** (generates and runs a standalone Python reproducer in a RAM-capped `RLIMIT_AS`, timeout-capped subprocess) and an **Execution-Grounded Arbiter** that merges proven tracebacks and critic defects into one ranked patch plan. Automatically fails over across configured free-tier providers (**NVIDIA NIM**, **Cohere**, **Requesty**, **Groq**) using an in-memory circuit breaker whenever a model hits `429`, `410`/`404`, `5xx`, or a read timeout.
* **Gate 5 — In-Memory AST Mutation Harness (`titan-mutate` / `titan_verify/mutator.py`):** Generates targeted boundary, operator, and constant mutants (`< <-> <=`, `+ <-> -`, `== <-> !=`, numeric constants) in an isolated temp workspace and runs `pytest -x -q` (5s timeout) to confirm the test suite kills every mutant.
* **Gate 5 (UI) — Spatial DOM & Simulation Probe (`titan_verify/dom_probe.js`):** Runs via Playwright `browser_evaluate` using an `O(N log N)` sweep-line overlap check to assert 0 unintended bounding-box overlaps, 0 clipped labels (`scrollWidth > clientWidth`), horizontal overflow absence, XSS input safety (`window.__xss === undefined`), `p95 <= 16.0ms` frame times, and programmatic invariants on `window.__SIM_STATE__`.
* **Gate 6 — Self-Populating Anonymized Bug Corpus & Async QLoRA Trainer (`titan-corpus` / `titan-train`):** Maintains `~/.titan-verify/training_corpus.jsonl` (pre-seeded with 15 adversarial bug-fix pairs, auto-redacting usernames, home paths, and credential prefixes). When `titan-train --auto` detects `untrained_count >= 10` (or `--force` is passed), it pushes a non-blocking (`--async-push`) Dual-T4 4-bit QLoRA job (`Qwen/Qwen2.5-Coder-7B-Instruct` via `peft`/`trl`/`bitsandbytes`) to Kaggle and versions `<username>/crysta-critic-weights`.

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
| **NVIDIA NIM** | `NVIDIA_API_KEY` | `mistralai/mistral-large-4-1t-a52b`, `nvidia/nemotron-3-ultra-550b-a55b`, `nvidia/nemotron-3.5-lightning-30b-a3b` |
| **Cohere** | `COHERE_API_KEY` | `command-a-plus-05-2026`, `command-a-03-2025` |
| **Requesty** | `REQUESTY_API_KEY` | `google/gemma-4-31b-it`, `nvidia/nemotron-3-ultra-550b-a55b` |
| **Groq** | `GROQ_API_KEY` | `openai/gpt-oss-120b` |
| **OpenRouter** *(for `@titan-max` / `@titan-gpu`)* | `OPENROUTER_API_KEY` (or `~/.gemini/openrouter_key`) | `qwen/qwen3-coder:free`, `openai/gpt-oss-120b:free` |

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

### Step 4: Install Titan-Verify & Configure Agent Rules

**From PyPI:**
```bash
pip install --upgrade "titan-verify[cloud]" && titan-install
```

**From Source:**
```bash
git clone [https://github.com/Happyverma-create/titan-verify.git](https://github.com/Happyverma-create/titan-verify.git)
cd titan-verify
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[cloud]" && python3 install.py --targets auto
```

### Step 5: Enable Rules & Permissions in Your Coding Agent UI

* **Google Antigravity:** Set reasoning mode to **Extra** (or **High**), set terminal execution to **Turbo**, and start a **New Chat**.
* **Claude Code:** Restart `claude` so it loads `~/.claude/CLAUDE.md` and `~/.claude.json`.
* **Cursor:** Verify `titan-verify.mdc` (`alwaysApply: true`) and MCP tools (`playwright`, `context7`, `memory`, `fetch`), then start a **New Chat** in Agent mode.

### Step 6: Chat Prompts & Standalone CLI Usage

```bash
titan-map .
titan-check .
titan-mutate . --count 5 --timeout 5
titan-fusion path/to/target.py --spec "Verify invariants and boundary conditions"
titan-critic --gpu-ensemble --spec spec.md src/engine.py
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
