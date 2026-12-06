# titan-verify (v5 Omega)

A zero-secret, cross-platform verification protocol and cloud critic bridge for **Claude Code**, **Google Antigravity**, and **Cursor**.

`titan-verify` installs the **v5 Omega (`@titan` / `@titan-max`)** engineering gates across **Windows**, **macOS**, and **Linux**, configures MCP servers (`playwright`, `context7`, `memory`, `fetch`) using OS-native `npx` / `npx.cmd` detection, and provides an automated cloud offload + multi-tier second-model critic pipeline.

---

## Features

- **Cross-Platform Installer (`titan-install` / `install.py`)**:
  - Auto-detects Windows (`nt`), macOS (`Darwin`), and Linux via `Path.home()` and `shutil.which("npx.cmd" if os.name == "nt" else "npx")`.
  - Installs **v5 Omega** rules and merges MCP servers safely into:
    - **Claude Code**: `~/.claude/CLAUDE.md` and `~/.claude.json`
    - **Google Antigravity**: `~/.gemini/GEMINI.md`, `~/.gemini/config/GEMINI.md`, and `~/.gemini/config/mcp_config.json`
    - **Cursor**: `~/.cursor/rules/titan-verify.mdc` and `~/.cursor/mcp.json`
  - Always creates `.bak` backups before overwriting existing files and validates JSON merges in memory before writing.
- **v5 Omega Adversarial Protocol**:
  - `@titan`: Self-learning `Global_Bug_Ledger` memory recall/commit, `<140`-word adversarial `<blueprint>`, `pytest` + `hypothesis` (500+ cases) + `ruff` + `mypy --strict` + `bandit`, mutation sabotage check (`2e-8` synthetic violation), and Playwright 60FPS slider torture + XSS injection check + stitched Desktop (`1440x900`) & Mobile (`390x844`) composite screenshot vision.
  - `@titan-max`: All `@titan` gates plus **Gate 4** multi-file critic cascade.
- **Cloud Bridge (`titan-run` & `titan-critic`)**:
  - `titan-run`: Offloads single `.py` scripts or `--dir` multi-file `tar.gz` bundles (automatically pruning `.git`, caches, and secrets) to Kaggle Cloud. Supports both `~/.kaggle/kaggle.json` and `~/.kaggle/access_token` + `~/.kaggle/username` (plus env vars).
  - `titan-critic`: Audits one or multiple files (`nargs="+"`) across a zero-skip cascade:
    `OpenRouter` -> `Kaggle Dual-T4 32B GPU (zstd + Ollama)` -> `Kaggle 7B CPU`.

---

## Installation

### From PyPI

```bash
pip install titan-verify
# Or include Kaggle CLI support:
pip install "titan-verify[cloud]"
```

### From Source (GitHub)

```bash
git clone https://github.com/titan-verify/titan-verify.git
cd titan-verify
```

#### Windows (PowerShell)

Requires Python 3.10+ and Node.js (`npx.cmd` on `PATH`).

```powershell
python install.py --targets all
# Or after pip install:
titan-install --targets all
```

#### macOS (Terminal)

Requires Python 3.10+ and Node.js (`npx` on `PATH`).

```bash
python3 install.py --targets all
# Or after pip install:
titan-install --targets all
```

#### Linux

Requires Python 3.10+ and Node.js (`npx` on `PATH`).

```bash
python3 install.py --targets all
# Or auto-detect installed tools (~/.claude, ~/.gemini, ~/.cursor):
python3 install.py --targets auto
```

---

## Installer Options

```bash
titan-install --targets auto          # Detect installed tools (or install all if none exist)
titan-install --targets antigravity   # Update only ~/.gemini/* and ~/kaggle_bridge/*
titan-install --targets claude,cursor # Update Claude Code and Cursor only
titan-install --dry-run               # Preview planned writes and .bak backups
titan-install --skip-mcp              # Install rules only without editing MCP JSON files
titan-install --skip-bridge           # Skip copying scripts into ~/kaggle_bridge
```

---

## Cloud Credentials Setup (Never Commit Keys)

### 1. Kaggle Cloud (`titan-run` & fallback tiers)

Choose either method:

- **Legacy / Standard JSON**: Place `~/.kaggle/kaggle.json` (`%USERPROFILE%\.kaggle\kaggle.json` on Windows):
  ```json
  {"username": "your_kaggle_username", "key": "your_kaggle_api_key"}
  ```
- **Access Token + Username files**: Save your token in `~/.kaggle/access_token` and your username in `~/.kaggle/username` (with `chmod 600` on POSIX).
- **Environment variables**: `KAGGLE_USERNAME` + `KAGGLE_API_TOKEN` (or `KAGGLE_KEY`).

### 2. OpenRouter Instant Tier (Optional)

Set `OPENROUTER_API_KEY` in your environment, or place the key inside `~/.gemini/openrouter_key` or `~/.config/titan-verify/openrouter_key`. If absent or unavailable, `titan-critic` automatically falls back to Kaggle 32B GPU -> Kaggle 7B CPU.

---

## Cloud Bridge Usage

```bash
# Run a standalone script on Kaggle CPU
titan-run path/to/script.py

# Bundle an entire project directory as tar.gz and run pytest on Kaggle CPU
titan-run --dir . --pip pytest hypothesis ruff mypy bandit --cmd "pytest -q --tb=short"

# Audit multiple files simultaneously (OpenRouter -> Kaggle 32B GPU -> Kaggle 7B CPU)
titan-critic src/engine.py src/solver.py
```

Standalone bridge scripts copied to `~/kaggle_bridge/` also run directly without package installation:

```bash
python3 ~/kaggle_bridge/run_on_kaggle.py --dir .
python3 ~/kaggle_bridge/kaggle_critic.py src/engine.py src/solver.py
```

---

## Running Tests & Security Checks

```bash
pytest -q
ruff check .
mypy --strict titan_verify tests
bandit -r titan_verify
```

---

## License

MIT — see [LICENSE](LICENSE).
