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
UPDATE: MORE CRYSTAL CLEAR INSTALLATION AND DOWNLOAD TUTORIAL -


Complete Beginner Click-by-Click Setup Guide (Zero Experience Needed!)

Follow these exact clicks to connect your free cloud testing engine on Windows, macOS, or Linux. You do not need any credit card or paid subscription.

Step 1: Install the Two Free Helper Apps (Python & Node.js)

1. Install Python (Runs the cloud scripts):
	• Click this link: python.org/downloads
	• Click the big yellow Download Python button at the top.
	• Double-click the downloaded installer file.
	• IMPORTANT FOR WINDOWS: At the very bottom of the first installer window, tick the box that says Add python.exe to PATH, then click Install Now.
2. Install Node.js (Runs the AI plugins):
	• Click this link: nodejs.org
	• Click the green Download Node.js (LTS) button.
	• Double-click the downloaded file and click Next -> Next -> Install -> Finish.

Step 2: Unlock Your Free Kaggle Cloud Server (2 Minutes)

Kaggle is owned by Google and gives you free cloud CPUs (29 GB RAM) and Dual T4 GPUs every week so your own laptop never slows down.
1. Sign In:
	• Click kaggle.com -> Click Sign In (top right) -> Click Sign in with Google.
2. Verify Your Phone (Unlocks Free Cloud Internet & GPUs):
	• Click your circular profile picture in the top-right corner of Kaggle -> Click Settings.
	• Scroll down to Phone Verification -> Click Phone Verify.
	• Type your mobile number (with your country code, e.g., 91 or 1), click Send Code, type the SMS code from your phone, and click Verify.
3. Copy Your Username:
	• Still on the Settings page, look right at the top under Account -> Username. Write down or copy that exact username (e.g., johnsmith123).
4. Create Your Secret Cloud Key:
	• Scroll down to the API section on that same Settings page.
	• Click the Create New Token (or Generate New Token) button:
		• If a file named kaggle.json downloads to your computer: Keep it in your Downloads folder! We will move it in Step 3.
		• If a pop-up window shows a KGAT_... key instead: Copy that KGAT_... text and keep that tab open for Step 3!

Step 3: Save Your Kaggle Key on Your Computer

Open your computer's command window first:
• On Windows: Press the Windows Key, type PowerShell, and click Windows PowerShell.
• On macOS: Press Cmd + Space, type Terminal, and press Enter.
• On Linux: Press Ctrl + Alt + T (or open Terminal / Konsole).

Choose Option A OR Option B (Whichever Kaggle gave you in Step 2):

Option A — If Kaggle gave you a KGAT_... code on screen:
• On Mac or Linux, paste these 2 lines (replace YOUR_KGAT_CODE and YOUR_USERNAME), then press Enter:bash
mkdir -p ~/.kaggle && echo "YOUR_KGAT_CODE" > ~/.kaggle/access_token && chmod 600 ~/.kaggle/access_token
echo "YOUR_USERNAME" > ~/.kaggle/username
Use code with caution.
• On Windows PowerShell, paste these 3 lines (replace YOUR_KGAT_CODE and YOUR_USERNAME), then press Enter:powershell
New-Item -ItemType Directory -Force -Path "$HOME\.kaggle"
"YOUR_KGAT_CODE" | Out-File -NoNewline -Encoding utf8 "$HOME\.kaggle\access_token"
"YOUR_USERNAME" | Out-File -NoNewline -Encoding utf8 "$HOME\.kaggle\username"
Use code with caution.
Option B — If Kaggle downloaded a kaggle.json file:
• On Mac or Linux, paste this line and press Enter:bash
mkdir -p ~/.kaggle && mv ~/Downloads/kaggle.json ~/.kaggle/kaggle.json && chmod 600 ~/.kaggle/kaggle.json
Use code with caution.
• On Windows PowerShell, paste this line and press Enter:powershell
New-Item -ItemType Directory -Force -Path "$HOME\.kaggle"; Move-Item "$HOME\Downloads\kaggle.json" "$HOME\.kaggle\kaggle.json" -Force
Use code with caution.

Step 4: One-Command Install of titan-verify

Still inside that same PowerShell or Terminal window, copy-paste these 3 lines and press Enter (replace YOUR_GITHUB_USERNAME with this repo's owner):
On Mac or Linux:
bash
git clone https://github.com
cd titan-verify
pip install -e . && python3 install.py
Use code with caution.
On Windows PowerShell:
powershell
git clone https://github.com
cd titan-verify
pip install -e . ; python install.py
Use code with caution.
Wait 5 seconds until you see Setup complete! on screen.

Step 5: Exact Clicks Inside Your AI Coding App

Close your AI coding app completely and reopen it so it loads your new plugins, then follow the clicks for whichever app you use:

If You Use Google Antigravity (100% Free Tier Included!)

1. Open Google Antigravity and click Open Folder to pick any empty project folder.
2. Look at the bottom bar of the chat box:
	• Click the Model dropdown -> Select Gemini 4 Hydrogen -> Set Thinking Effort right next to it to Extra.
	• Click the Permissions dropdown (next to the model) -> Select Turbo (so cloud tests run automatically without pausing every 10 seconds to ask permission).
3. Click the New Chat (+) button at the top of the chat panel.

If You Use Claude Code (Terminal CLI)

1. Open your terminal inside any project folder and type claude.
2. Claude Code automatically reads your newly installed ~/.claude/CLAUDE.md rules and MCP servers!

If You Use Cursor

1. Open Cursor -> Click the Gear Icon (Settings) at the top right -> Click MCP on the left menu.
2. Verify the 4 servers (playwright, context7, memory, fetch) have green dots (click Refresh if yellow).

Step 6: How to Use Magic Keywords in Chat!

Type into your AI chat box depending on what you want:
1. For Quick Everyday Questions (Fast & Cheap):
	• Just type normally without @titan:
	• Example: Change the button color to blue. -> Finishes in 5 seconds!
2. For Verified, Bug-Free Apps (@titan):
	• Start your message with @titan:
	• Example: @titan Build a responsive expense tracker dashboard with charts. -> Runs 500+ cloud fuzz tests on Kaggle CPU + visual mobile/desktop screenshot checks automatically!
3. For Hardcore Math, Physics, or Security (@titan-max):
	• Start your message with @titan-max:
	• Example: @titan-max Build a multi-threaded order book engine and live web terminal. -> Runs everything in @titan PLUS a second independent 32B/7B AI Critic on Kaggle to catch hidden bugs!

How to Add This Guide to Your GitHub Page Right Now

1. Open ~/titan-verify/README.md in Kate or Antigravity (kate ~/titan-verify/README.md).
2. Paste everything from ## Complete Beginner Click-by-Click Setup Guide down to Step 6 at the bottom of README.md (remember to put your real GitHub username in place of YOUR_GITHUB_USERNAME!), and press Ctrl + S to save.
3. Run these 3 lines in Konsole to publish it live:bash
cd ~/titan-verify
git add README.md
git commit -m "docs: add beginner click-by-click setup guide for all platforms"
git push



---

## License

MIT — see [LICENSE](LICENSE).
