# Titan-Verify (Crysta v6)

**Cross-platform local-first verification, AST dependency mapping, mutation testing, and multi-model code auditing for Claude Code, Google Antigravity, Gemini CLI, and Cursor (Windows, macOS, and Linux).**

[![PyPI version](https://shields.io)](https://pypi.org)
[![License: MIT](https://shields.io)](LICENSE)
[![Platform](https://shields.io)](https://github.comHappyverma-create/titan-verify)
[![Agents](https://shields.io)](https://github.comHappyverma-create/titan-verify)

---

## Overview

Single-pass code generation often misses edge-case precision limits, cross-file call contracts, duplicate-join SQL fan-out, or mobile layout clipping. Running heavy property-based fuzz suites at normal priority can also stall 8 GB and 16 GB developer laptops.

**Titan-Verify (Crysta v6)** configures your coding agent with an on-demand 6-gate verification workflow:

- **Zero Idle Overhead:** Everyday prompts execute normally with no extra latency. Verification gates run only when `@titan` or `@titan-max` is included in a prompt.
- **Pre-Code Contract (`<crysta_spec>`):** Defines mathematical and domain invariants upfront and writes failing tests first (TDD) before implementation code.
- **Fast Workspace Indexer (`titan-map`):** Maps Python AST symbols and TS/JS, Rust, C/C++, Go, and SQL definitions in `<0.2s` so multi-file edits preserve caller contracts.
- **Low-Priority Local-First Runner (`titan-check`):** Executes static, security, and fuzz checks locally under `os.nice(19)` and half-core CPU affinity for 2–5s feedback without desktop lag, bursting to Kaggle Cloud only when tools are missing, `--cloud` is passed, or runs exceed 25s.
- **In-Memory Mutation Harness (`titan-mutate`):** Injects operator and boundary mutants (`<` vs `<=`, `+` vs `-`, `==` vs `!=`) in an isolated temp directory and verifies the test suite kills every mutant.
- **Fast Spec + Code Critic (`titan-critic`):** Audits `<crysta_spec>` alongside source files in `<10s` via OpenRouter free coding endpoints, falling back to Kaggle GPU (`32B`) or Kaggle CPU (`7B`) when no API key is configured.
- **Spatial DOM & Telemetry Probe (`dom_probe.js`):** Checks Playwright renders using an `O(N log N)` sweep-line bounding-box overlap detector, text clipping checks, XSS input checks, `p95 <= 16.0ms` frame timing, and `window.__SIM_STATE__` assertions.

---

## Trigger Modes

| Keyword | Active Gates | Typical Runtime | Recommended Use |
| :--- | :--- | :--- | :--- |
| *(None)* | Standard direct response | ~5–15s | Quick questions, minor edits, minimal token usage |
| `@titan` | **Gates 1, 2, 3, 5, 6** (`<crysta_spec>`, `titan-map`, live docs, `titan-check`, `titan-mutate`, Playwright DOM probe, `Global_Bug_Ledger`) | ~60–120s | Full-stack apps, multi-file refactors, responsive UIs |
| `@titan-max` | **All Gates 1–6** (Adds **Gate 4 `titan-critic`** independent spec + multi-file code audit) | ~90–180s | Concurrency, financial math, physics solvers, security-sensitive code |

---

## Complete Click-by-Click Setup Guide (Windows, macOS & Linux)

Follow every click below from scratch. No paid subscriptions or credit cards are required.

### Step 1: Install Python and Node.js

1. **Install Python 3.10+:**
   - Open [python.org/downloads](https://python.org) and click the yellow **Download Python** button.
   - Run the installer.
   - **Windows Users:** Tick **`Add python.exe to PATH`** at the bottom of the first window before clicking **Install Now**.
2. **Install Node.js 18+ (provides `npx` for MCP tools):**
   - Open [nodejs.org](https://nodejs.org) and click **Download Node.js (LTS)**.
   - Run the installer and click **Next -> Install -> Finish**.

---

### Step 2: Get Your Free 10-Second Critic Key on OpenRouter (Recommended)

OpenRouter provides free coding model endpoints (`qwen/qwen3-coder:free`) so `@titan-max` finishes its Gate 4 second-model code review in ~8 seconds without waiting on cloud GPU queues.

1. Open [openrouter.ai](https://openrouter.ai) -> Click **Sign In** (top right) -> Sign in with Google or GitHub.
2. Click your profile icon (top right) -> Click **Keys** (or go directly to [openrouter.ai/settings/keys](https://openrouter.ai)).
3. Click **Create Key** -> Type `titan-verify` as the name -> Click **Create**.
4. Copy the key starting with `sk-or-v1-...` and save it on your machine:

**On macOS or Linux (open Terminal / Konsole):**
```bash
mkdir -p ~/.gemini && echo "PASTE_YOUR_SK_OR_KEY_HERE" > ~/.gemini/openrouter_key && chmod 600 ~/.gemini/openrouter_key
```

**On Windows (press Windows Key, type `PowerShell`, and open Windows PowerShell):**
```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.gemini"
"PASTE_YOUR_SK_OR_KEY_HERE" | Out-File -NoNewline -Encoding utf8 "$HOME\.gemini\openrouter_key"
```

---

### Step 3: Connect Your Free Kaggle Cloud Account (Cloud Offload & Fallback)

Kaggle provides free 29 GB RAM Linux CPUs and Dual T4 GPUs when heavy workloads or missing compilers need cloud execution.

1. Open [kaggle.com](https://kaggle.com) -> Click **Sign In** -> **Sign in with Google**.
2. Click your **profile picture** (top right) -> Click **Settings**.
3. Scroll to **Phone Verification** -> Click **Phone Verify** and complete the SMS code check (unlocks outbound network and GPUs on Kaggle workers).
4. Note your exact **Username** shown under **Account** at the top of Settings.
5. Scroll to **API** -> Click **Create New Token** (or **Generate New Token**):

**Option A — If Kaggle shows a `KGAT_...` token on screen:**
- **macOS / Linux:**
  ```bash
  mkdir -p ~/.kaggle && echo "YOUR_KGAT_TOKEN" > ~/.kaggle/access_token && chmod 600 ~/.kaggle/access_token
  echo "YOUR_KAGGLE_USERNAME" > ~/.kaggle/username
  ```
- **Windows PowerShell:**
  ```powershell
  New-Item -ItemType Directory -Force -Path "$HOME\.kaggle"
  "YOUR_KGAT_TOKEN" | Out-File -NoNewline -Encoding utf8 "$HOME\.kaggle\access_token"
  "YOUR_KAGGLE_USERNAME" | Out-File -NoNewline -Encoding utf8 "$HOME\.kaggle\username"
  ```

**Option B — If Kaggle downloads a `kaggle.json` file to your `Downloads` folder:**
- **macOS / Linux:**
  ```bash
  mkdir -p ~/.kaggle && mv ~/Downloads/kaggle.json ~/.kaggle/kaggle.json && chmod 600 ~/.kaggle/kaggle.json
  ```
- **Windows PowerShell:**
  ```powershell
  New-Item -ItemType Directory -Force -Path "$HOME\.kaggle"; Move-Item "$HOME\Downloads\kaggle.json" "$HOME\.kaggle\kaggle.json" -Force
  ```

---

### Step 4: Install `titan-verify` (1 Command via PyPI or Git)

Open **Terminal** (macOS/Linux) or **PowerShell** (Windows) and run:

#### Method A — Direct Install from PyPI (Fastest)
```bash
pip install --upgrade titan-verify
titan-install
```
*(Note for Ubuntu 24.04+ / Debian Linux users: if `pip` asks for `--break-system-packages`, run `pip install --user --break-system-packages --upgrade titan-verify && ~/.local/bin/titan-install`.)*

#### Method B — Install from GitHub Source
```bash
git clone https://github.comHappyverma-create/titan-verify.git
cd titan-verify
pip install -e .
python install.py
```

*(Optional flags: pass `--targets claude`, `--targets antigravity`, or `--targets cursor` to configure a single editor, or `--dry-run` to preview changes. Existing config files are backed up as `.bak` before modification.)*

---

### Step 5: Configure Your AI Coding Editor

Close and reopen your editor once so it loads the newly installed rules and MCP servers (`playwright`, `context7`, `memory`, `fetch`):

#### 1. Google Antigravity (Includes $0 Free Tier)
1. Open **Antigravity** -> Click **File -> Open Folder** and choose your project folder.
2. In the bottom chat composer bar:
   - Select **`Gemini 4 Hydrogen`** and set Thinking Effort to **`Extra`**.
   - Change the Permission dropdown to **`Turbo`** (allows `titan-check` and `titan-critic` to execute without manual confirmation prompts).
3. Click **New Chat (`+`)** at the top of the Agent panel.

#### 2. Claude Code (CLI)
1. Open your terminal inside any workspace folder and run `claude`.
2. Claude Code automatically loads `~/.claude/CLAUDE.md` and the configured MCP tools in `~/.claude.json`.

#### 3. Cursor
1. Open **Cursor** -> Click the **Settings Gear** (top right) -> Select **MCP**.
2. Confirm `playwright`, `context7`, `memory`, and `fetch` show green status indicators (click **Refresh** if initializing).

---

### Step 6: Daily Usage & CLI Tools

#### Inside Your AI Chat
- **Fast everyday prompt (no keyword):**
  ```text
  Add keyboard shortcuts to the settings modal.
  ```
- **Verified build (`@titan`):**
  ```text
  @titan Build a SQLite invoice analytics module and responsive HTML summary view.
  ```
- **Full spec + multi-model critic audit (`@titan-max`):**
  ```text
  @titan-max Build a thread-safe multi-currency order matching engine and live web terminal.
  ```

#### Standalone CLI Commands
```bash
Use code with caution.
titan-map .                          # Print workspace AST symbol & dependency map
titan-check .                        # Run low-priority polyglot static, security & test suite
titan-mutate src/core.py --count 5   # Verify test suite kills 5 operator/boundary mutants
titan-critic src/core.py --spec s.md # Run OpenRouter / Kaggle independent spec + code audit
```

Running Repository Tests

bash pytest -q 

License

Released under the MIT License.
