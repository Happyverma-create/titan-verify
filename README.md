# Titan-Verify (Crysta v6)

Cross-platform verification protocol, AST symbol mapper, low-priority local-first test runner, AST mutation harness, and cloud fallback bridge.

`titan-verify` installs the **Titan-Verify (Crysta v6)** rules (`@titan` / `@titan-max`) across **Windows**, **macOS**, and **Linux**, configures MCP servers (`playwright`, `context7`, `memory`, `fetch`) using detected `npx` / `npx.cmd` paths, and ships lightweight CLI tooling for pre-edit dependency mapping, local-first polyglot checks, mutation testing, DOM/simulation probing, and single-pass spec+code review.

---

## Architecture

- **Pre-Code Contract & TDD (`Gate 1`)**: Recalls `Global_Bug_Ledger` entries from `memory` MCP, specifies explicit mathematical/domain invariants in `<crysta_spec>`, inspects callers via `titan-map`, and writes failing tests before implementation.
- **AST Symbol & Dependency Mapper (`titan-map`)**: Zero-dependency indexer (`ast` for Python plus compiled regex extractors for TS/JS, Rust, C/C++, Go, and SQL) reporting definitions, imports, and call edges in `<0.2s`.
- **Local-First Polyglot Runner (`titan-check`)**: Runs checks locally first with `os.nice(19)` and CPU affinity capped to `max(1, cpu_count // 2)` cores. Auto-detects Python (`ruff`, `mypy --strict`, `bandit`, `pytest`), TS/JS (`tsc --noEmit --strict`, `vitest`), C/C++/Rust (`-fsanitize=address,undefined`, `cargo clippy`), and `.sql` (in-memory `sqlite3` duplicate-join fan-out and NULL grain checks). Bursts to `run_on_kaggle.py` only when `--cloud` is passed, local tools are missing, or execution exceeds 25s.
- **AST Mutation Harness (`titan-mutate`)**: Generates 5 targeted boundary, operator, and constant mutants (`<` <-> `<=`, `+` <-> `-`, `==` <-> `!=`, numeric constants) in an isolated temp workspace and runs `pytest -x -q` (5s timeout) to confirm tests kill every mutant.
- **Single-Pass Spec + Code Critic (`titan-critic`)**: Audits `<crysta_spec>` and source files together via OpenRouter (`qwen/qwen3-coder:free` -> `openai/gpt-oss-120b:free`, 25s timeout), falling back to Kaggle 32B GPU -> Kaggle 7B CPU when no API key is configured or OpenRouter is unavailable.
- **Spatial DOM & Simulation Probe (`Gate 5` / `dom_probe.js`)**: Evaluates bounding-box overlaps, clipped labels (`scrollWidth > clientWidth`), XSS input safety, `p95 <= 16.0ms` frame times, and `window.__SIM_STATE__` invariants via Playwright `browser_evaluate`.

---

## Installation

### From PyPI

```bash
pip install titan-verify
# With Kaggle CLI support:
pip install "titan-verify[cloud]"
```

### From Source

```bash
git clone https://github.com/titan-verify/titan-verify.git
cd titan-verify
```

#### Windows (PowerShell)

```powershell
python install.py --targets all
# Or after pip install:
titan-install --targets all
```

#### macOS / Linux

```bash
python3 install.py --targets all
# Or detect installed tools (~/.claude, ~/.gemini, ~/.cursor):
python3 install.py --targets auto
```

---

## Installer Options

```bash
titan-install --targets auto          # Detect installed tools (or install all if none exist)
titan-install --targets antigravity   # Update ~/.gemini/* and ~/kaggle_bridge/*
titan-install --targets claude,cursor # Update Claude Code and Cursor only
titan-install --dry-run               # Preview planned writes and .bak backups
titan-install --skip-mcp              # Install rules only without editing MCP JSON files
titan-install --skip-bridge           # Skip copying bridge scripts and dom_probe.js
```

All existing target files receive `.bak` backups before atomic replacement, and JSON merges are validated in memory prior to disk writes.

---

## CLI Usage

```bash
# Map symbol definitions, imports, and callers before editing
titan-map .
titan-map . --symbol run_critic --json

# Run local-first polyglot checks (nice=19, half cores; bursts to Kaggle only on missing tools, >25s, or --cloud)
titan-check .
titan-check . --cloud

# Verify tests kill 5 targeted AST mutants in an isolated temp workspace
titan-mutate . --count 5 --timeout 5

# Audit <crysta_spec> and multiple source files together
titan-critic --spec spec.md src/engine.py src/solver.py

# Offload scripts or tar.gz project bundles directly to Kaggle CPU
titan-run --dir . --pip pytest hypothesis ruff mypy bandit --cmd "pytest -q --tb=short"
```

Standalone bridge scripts copied to `~/kaggle_bridge/` also run directly without package installation:

```bash
python3 ~/kaggle_bridge/run_on_kaggle.py --dir .
python3 ~/kaggle_bridge/kaggle_critic.py --spec spec.md src/engine.py src/solver.py
```

---

## Credentials (Never Commit Keys)

- **Kaggle (`titan-run` & fallback tiers)**: Provide `~/.kaggle/kaggle.json`, `~/.kaggle/access_token` + `~/.kaggle/username`, or `KAGGLE_USERNAME` + `KAGGLE_API_TOKEN` / `KAGGLE_KEY`.
- **OpenRouter (`titan-critic`)**: Set `OPENROUTER_API_KEY` or place the key in `~/.gemini/openrouter_key` or `~/.config/titan-verify/openrouter_key`.

---

## Development Checks

```bash
ruff check .
mypy --strict titan_verify tests
bandit -r titan_verify
PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider
```

---

## License

MIT — see [LICENSE](LICENSE).
