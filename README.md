# Titan-Verify (Crysta v6)

[![PyPI version](https://img.shields.io/pypi/v/titan-verify.svg)](https://pypi.org/project/titan-verify/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](https://github.com/Happyverma-create/titan-verify)
[![Agents](https://img.shields.io/badge/agents-Claude%20Code%20%7C%20Antigravity%20%7C%20Cursor-black.svg)](https://github.com/Happyverma-create/titan-verify)

Cross-platform verification protocol, AST symbol indexer, low-priority local-first test runner, AST mutation harness, spatial DOM probe, and OpenRouter/Kaggle fallback bridge for **Claude Code**, **Google Antigravity**, and **Cursor**.

---

## Architecture Overview (Crysta v6)

Titan-Verify (Crysta v6) enforces invariant-driven verification without slowing down everyday edits:

- **Pre-Code Contract & TDD (`Gate 1` in `rules.py`)**: Queries `Global_Bug_Ledger` in `memory` MCP before designing, outputs a concise `<crysta_spec>` stating mathematical/domain invariants and boundary conditions, and writes failing tests first (TDD) before implementation code.
- **AST Symbol & Dependency Mapper (`titan-map` / `titan_verify/repo_map.py`)**: Zero-dependency `<0.2s` workspace indexer (`ast` for Python plus compiled regex extractors for TS/JS, Rust, C/C++, Go, and SQL) emitting definitions, imports, and call edges so multi-file edits preserve caller contracts.
- **Local-First Polyglot Runner (`titan-check` / `titan_verify/local_runner.py`)**: Executes checks locally first under `os.nice(19)` and CPU affinity capped at `max(1, cpu_count // 2)` cores to keep desktop sessions responsive. Auto-detects Python (`ruff`, `mypy --strict`, `bandit`, `pytest`), TS/JS (`tsc --noEmit --strict`, `vitest`, or `node --check`), C/C++/Rust (`-fsanitize=address,undefined`, `cargo clippy`/`test`), and `.sql` (in-memory `sqlite3` duplicate-join fan-out and NULL grain checks). Bursts to `run_on_kaggle.py` only when `--cloud` is passed, local tools are missing, or execution exceeds `25s`.
- **In-Memory AST Mutation Harness (`titan-mutate` / `titan_verify/mutator.py`)**: Generates 5 targeted boundary, operator, and constant mutants (`<` <-> `<=`, `+` <-> `-`, `==` <-> `!=`, numeric constants) in an isolated temp workspace and runs `pytest -x -q` (5s timeout) to confirm the test suite kills every mutant.
- **Single-Pass Spec + Code Critic (`titan-critic` / `kaggle_critic.py`)**: Audits `<crysta_spec>` and multi-file code together via OpenRouter (`qwen/qwen3-coder:free` -> `openai/gpt-oss-120b:free`, 25s timeout) for `<10s` zero-queue turnarounds, cascading to Kaggle 32B GPU -> Kaggle 7B CPU only when no API key is configured or OpenRouter is unavailable.
- **Spatial DOM & Simulation Probe (`Gate 5` / `titan_verify/dom_probe.js`)**: Runs via Playwright `browser_evaluate` using an `O(N log N)` sweep-line overlap check to assert 0 unintended bounding-box overlaps, 0 clipped labels (`scrollWidth > clientWidth`), horizontal overflow absence, XSS input safety (`window.__xss === undefined`), `p95 <= 16.0ms` frame times, and programmatic invariants on `window.__SIM_STATE__`.

### Trigger Modes

| Prompt Keyword | Mode | Active Gates & Behavior |
| :--- | :--- | :--- |
| *(None)* | Standard | Minimal-turn direct answers and edits; skips cloud runs, 500-case fuzzing, and browser verification unless requested. |
| `@titan` | Full Local + UI | Gates 1, 2, 3, 5 (when UI/HTML is present), and 6: memory recall, `<crysta_spec>` + TDD, `titan-map`, Hypothesis + extreme-corner + `titan-mutate` checks via `titan-check`, `dom_probe.js` + composite vision, and `Global_Bug_Ledger` commit. |
| `@titan-max` | Full + Second-Model Critic | Gates 1 through 6: all `@titan` gates plus Gate 4 `titan-critic --spec` audit cascade (`OpenRouter -> Kaggle 32B GPU -> Kaggle 7B CPU`). |

---

## Click-by-Click Beginner Setup Guide

### Step 1: Install Python 3.10+ and Node.js LTS

- **Windows**:
  1. Download Python 3.10+ from [python.org/downloads](https://www.python.org/downloads/).
  2. On the first installer screen, check **Add python.exe to PATH** at the bottom before clicking **Install Now**.
  3. Download Node.js LTS from [nodejs.org](https://nodejs.org/) (provides `npx.cmd` for MCP servers) and run the installer with defaults.
  4. Open **PowerShell** and verify:
     ```powershell
     python --version
     node --version
     npx --version
     ```
- **macOS**:
  1. Install Homebrew if needed, or download Python 3.10+ and Node.js LTS from `python.org` and `nodejs.org`:
     ```bash
     brew install python node
     python3 --version && node --version && npx --version
     ```
- **Linux (Debian / Ubuntu)**:
  1. Install Python, `venv`, `pip`, and Node.js:
     ```bash
     sudo apt update && sudo apt install -y python3 python3-pip python3-venv nodejs npm
     python3 --version && node --version && npx --version
     ```

---

### Step 2: Set Up a Free OpenRouter API Key (Gate 4 Instant Critic)

1. Sign in at [openrouter.ai](https://openrouter.ai/) and open **Settings -> Keys** ([openrouter.ai/settings/keys](https://openrouter.ai/settings/keys)).
2. Click **Create Key**, name it `titan-verify`, and copy the key (never commit keys to git).
3. Save the key to `~/.gemini/openrouter_key`:

- **macOS / Linux (Bash)**:
  ```bash
  mkdir -p ~/.gemini
  printf '%s\n' 'YOUR_OPENROUTER_API_KEY' > ~/.gemini/openrouter_key
  chmod 600 ~/.gemini/openrouter_key
  ```
- **Windows (PowerShell)**:
  ```powershell
  New-Item -ItemType Directory -Force -Path "$HOME\.gemini" | Out-Null
  Set-Content -NoNewline -Path "$HOME\.gemini\openrouter_key" -Value "YOUR_OPENROUTER_API_KEY"
  ```

*(Alternatively, export `OPENROUTER_API_KEY` in your shell environment.)*

---

### Step 3: Set Up Free Kaggle Phone Verification & Credentials (Cloud Fallback)

1. Sign in at [kaggle.com](https://www.kaggle.com/) -> click your avatar -> **Settings**.
2. Complete **Phone Verification** once (required by Kaggle so notebooks can use internet access and GPUs).
3. Under **Settings -> API**, configure either the **API Access Token** (`access_token` + `username`) or legacy **`kaggle.json`**:

#### Option A: API Access Token (`access_token` + `username`)

Click **Generate New Token** in Kaggle **Settings -> API**, copy the generated token, and save both files:

- **macOS / Linux (Bash)**:
  ```bash
  mkdir -p ~/.kaggle
  printf '%s\n' 'YOUR_KAGGLE_USERNAME' > ~/.kaggle/username
  printf '%s\n' 'YOUR_KAGGLE_ACCESS_TOKEN' > ~/.kaggle/access_token
  chmod 600 ~/.kaggle/username ~/.kaggle/access_token
  ```
- **Windows (PowerShell)**:
  ```powershell
  New-Item -ItemType Directory -Force -Path "$HOME\.kaggle" | Out-Null
  Set-Content -NoNewline -Path "$HOME\.kaggle\username" -Value "YOUR_KAGGLE_USERNAME"
  Set-Content -NoNewline -Path "$HOME\.kaggle\access_token" -Value "YOUR_KAGGLE_ACCESS_TOKEN"
  ```

#### Option B: Legacy `kaggle.json`

Click **Create Legacy API Key** in Kaggle **Settings -> API** (downloads `kaggle.json`), or write it directly:

- **macOS / Linux (Bash)**:
  ```bash
  mkdir -p ~/.kaggle
  cat <<'EOF' > ~/.kaggle/kaggle.json
  {"username":"YOUR_KAGGLE_USERNAME","key":"YOUR_KAGGLE_LEGACY_KEY"}
  EOF
  chmod 600 ~/.kaggle/kaggle.json
  ```
- **Windows (PowerShell)**:
  ```powershell
  New-Item -ItemType Directory -Force -Path "$HOME\.kaggle" | Out-Null
  '{"username":"YOUR_KAGGLE_USERNAME","key":"YOUR_KAGGLE_LEGACY_KEY"}' | Set-Content -Encoding utf8 "$HOME\.kaggle\kaggle.json"
  ```

---

### Step 4: Install Titan-Verify & Write Agent Rules

#### Option A: From PyPI

- **macOS / Linux (Bash)**:
  ```bash
  pip install --upgrade titan-verify && titan-install
  # Or include Kaggle CLI support:
  pip install --upgrade "titan-verify[cloud]" && titan-install
  ```
  > **Ubuntu / Debian PEP 668 note**: If `pip` reports `externally-managed-environment`, either install inside a virtual environment (`python3 -m venv ~/.titan-venv && source ~/.titan-venv/bin/activate && pip install --upgrade "titan-verify[cloud]" && titan-install`) or pass `--break-system-packages`:
  > ```bash
  > pip install --break-system-packages --upgrade "titan-verify[cloud]" && titan-install
  > ```
- **Windows (PowerShell)**:
  ```powershell
  pip install --upgrade titan-verify; titan-install
  # Or include Kaggle CLI support:
  pip install --upgrade "titan-verify[cloud]"; titan-install
  ```

#### Option B: From Source (`git clone`)

- **macOS / Linux (Bash)**:
  ```bash
  git clone https://github.com/Happyverma-create/titan-verify.git
  cd titan-verify
  python3 install.py --targets auto
  ```
- **Windows (PowerShell)**:
  ```powershell
  git clone https://github.com/Happyverma-create/titan-verify.git
  cd titan-verify
  python install.py --targets auto
  ```

**Useful installer flags**:
```bash
titan-install --targets auto          # Detect installed tools (or install all if none exist)
titan-install --targets all           # Configure Claude Code, Antigravity, and Cursor
titan-install --targets antigravity   # Update ~/.gemini/* and ~/kaggle_bridge/* only
titan-install --dry-run               # Preview planned writes and .bak backups without editing disk
titan-install --skip-mcp              # Install rules only without editing MCP JSON configs
titan-install --skip-bridge           # Skip copying bridge scripts and dom_probe.js
```

Existing rules and MCP configs receive `.bak` backups before atomic replacement, and JSON merges are validated in memory before any write occurs.

---

### Step 5: Enable Rules & Permissions in Your Coding Agent UI

- **Google Antigravity**:
  1. Open **Antigravity** and focus the Agent panel.
  2. Click the model selector and switch reasoning mode from **Hydrogen** -> **Extra**.
  3. Open **Settings** -> **Permissions** and set terminal/command execution mode to **Turbo**.
  4. Click **New Chat** so Antigravity loads `~/.gemini/GEMINI.md`, `~/.gemini/config/GEMINI.md`, and `~/.gemini/config/mcp_config.json`.
- **Claude Code**:
  1. Start (or restart) `claude` in your terminal so it reads `~/.claude/CLAUDE.md` and `~/.claude.json`.
  2. Accept the MCP server prompt on first startup if asked.
- **Cursor**:
  1. Open **Cursor Settings** (`Ctrl+Shift+J` on Windows/Linux, `Cmd+Shift+J` on macOS).
  2. Go to **Rules** and confirm `titan-verify.mdc` appears with `alwaysApply: true`.
  3. Go to **Tools & MCP** and confirm `playwright`, `context7`, `memory`, and `fetch` are enabled.
  4. Start a **New Chat** in Agent mode.

---

### Step 6: Example Chat Prompts & Standalone CLI Usage

**Chat prompts**:
- Standard edit (fast mode, skips heavy gates):
  `Fix the typo in README.md and keep formatting consistent.`
- `@titan` (Gates 1, 2, 3, 5, 6):
  `@titan Implement a bounded collision solver in engine.py with an interactive HTML canvas viewer.`
- `@titan-max` (Gates 1–6 including second-model critic):
  `@titan-max Build the SQLite migration pipeline and verify multi-file invariants.`

**Standalone CLI commands**:
```bash
# 1. Index symbols, imports, and call edges before multi-file edits (<0.2s)
titan-map .
titan-map . --symbol run_critic --json

# 2. Run local-first polyglot checks (nice=19, half cores; bursts to Kaggle only on triggers)
titan-check .
titan-check . --cloud

# 3. Verify tests kill 5 AST mutants in an isolated temp workspace
titan-mutate . --count 5 --timeout 5

# 4. Audit <crysta_spec> and multi-file code via OpenRouter -> Kaggle fallback
titan-critic --spec spec.md src/engine.py src/solver.py

# 5. Offload scripts or tar.gz bundles directly to Kaggle CPU
titan-run --dir . --pip pytest hypothesis ruff mypy bandit --cmd "pytest -q --tb=short"
```

Standalone scripts copied into `~/kaggle_bridge/` also run directly without package installation:
```bash
python3 ~/kaggle_bridge/run_on_kaggle.py --dir .
python3 ~/kaggle_bridge/kaggle_critic.py --spec spec.md src/engine.py src/solver.py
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

MIT — see [LICENSE](LICENSE).
