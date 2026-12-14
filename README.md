<!-- ORION_V9_START -->
# Orion V9 Update (TITAN-VERIFY) — Windows & Linux

Browser-based **Orion V9 Setup Studio (`orion`)**, **compulsory Kaggle API token setup**, **70+ built-in & Custom AI providers**, strict **`$0` free-tier model discovery**, live **`orion-redteam` MCP** with **automatic `#11+` failover**, standalone **Claude Code UI BetterGravity plugin**, and native **Windows 10/11 + Linux** installers.

## What's New
- **Compulsory Kaggle Token Setup (Top of Web Studio):** Accepts modern `KGAT_...` API tokens, pasted `kaggle.json`, or direct `Upload kaggle.json`; verifies live against the Kaggle API and saves locally to `~/.kaggle/` + `~/.titan-verify/.env`.
- **Orion V9 Setup Studio (`http://127.0.0.1:50889`):** 70+ providers with logos, live auth verification, automatic `Env Locked` detection, **`+ Add Custom Provider`** (any OpenAI/Anthropic Base URL), and benchmark-ranked `$0` model discovery.
- **Live `orion-redteam` MCP + `#11+` Failover:** Runs parallel adversarial reviews across your top 10 accessible models in **Fable 5.2 (`@intelligence`)** and **Opus 5.5 (`@titan-max`)**, auto-swapping failed or rate-limited models to standby `#11+`.
- **Standalone Claude Code UI Plugin (`plugins/claude-code-ui/`):** Dark UI, centered prompt bar, silent model dropdown, and Gemini 4 Hydrogen effort switcher.
- **Persistent Mode Bridge (`127.0.0.1:50888`):** Auto-starts on login via `systemd --user` (Linux) or a silent Startup `.vbs` launcher (Windows).

## Quick Install

### Windows 10/11 (PowerShell — requires Python 3.10+ on PATH)
```powershell
git clone https://github.com/Happyverma-create/titan-verify.git
cd titan-verify
powershell -ExecutionPolicy Bypass -File .\install-orion-v9.ps1
```
- Plugin only (Windows): `powershell -ExecutionPolicy Bypass -File .\scripts\install-claude-code-plugin.ps1`

### Linux (Bash)
```bash
git clone https://github.com/Happyverma-create/titan-verify.git
cd titan-verify
bash install-orion-v9.sh
```
- Plugin only (Linux): `bash scripts/install-claude-code-plugin.sh`

### Required First Step
1. Open the Setup Studio (launches automatically or run `orion`).
2. Paste your **compulsory Kaggle API token** (`KGAT_...` from `https://www.kaggle.com/settings/api`) or upload `kaggle.json` and click **Verify & Save Kaggle Token**.
3. Add any free/personal LLM provider keys (OpenRouter, Gemini, NVIDIA NIM, Groq, Mistral, Requesty, Ollama, or **+ Add Custom Provider**) and restart Antigravity.

## `orion` CLI (Windows & Linux)
- `orion` — Open Orion V9 Setup Studio (`http://127.0.0.1:50889`)
- `orion status` — Check bridge, Web Studio, and Kaggle status
- `orion redteam` — View active 10-model Red-Team pool & `#11+` standby queue
- `orion stop` — Stop the local Web Studio server

## Tiers
| UI Model | Mode Tag | Active Models | Protocol |
| --- | --- | --- | --- |
| **Fable 5.2** | `@intelligence` | Up to 10 (Red-Team + `#11+` failover) | Full fusion, `orion-redteam`, Arbiter + $0 media studio |
| **Opus 5.5** | `@titan-max` | Up to 10 (Red-Team + `#11+` failover) | Deep TDD, `orion-redteam`, critic cascade + keyframe checks |
| **Sonnet 5.5** | `@titan-gpu` | Up to 3 (1 Primary + 2 Critics) | Fast balanced ensemble + ZeroGPU/local video |
| **Haiku 5.5** | `@titan` | 1 Direct (No Red-Team) | Fast local TDD & drafts |
| **Hydrogen 4** | *(Base)* | 1 Direct (No Red-Team) | Direct Gemini 4 Hydrogen |

---
<!-- ORION_V9_END -->

# Orion V9

Antigravity enhancement stack with a standalone **Claude Code UI BetterGravity plugin**, persistent `systemd` model/effort bridge, tiered verification modes, and a $0 media MCP studio.

## Included
- **Claude Code UI Plugin (`plugins/claude-code-ui/`):** Dark UI, centered prompt bar, silent model dropdown, and native Gemini 4 Hydrogen effort control (`Low`/`Medium`/`High`/`Max`).
- **Mode Bridge (`antigravity_ui/titan_mode_bridge.py`):** Syncs **Fable 5.2** (`@intelligence`), **Opus 5.5** (`@titan-max`), **Sonnet 5.5** (`@titan-gpu`), **Haiku 5.5** (`@titan`), and **Hydrogen 4** (Base) to `~/.gemini/GEMINI.md`.
- **Free Media MCP Stack:** Hugging Face ZeroGPU (`gr1_z_image_turbo_generate`, `dynamic_space`), local `kinocut`/`ffmpeg-studio` editing, and `extra-media` (`render_local_card`, `render_local_video_clip`, `pollinations_draft_image`).

## Install
- **Claude Code UI plugin only:** `bash scripts/install-claude-code-plugin.sh`
- **Full Orion V9 stack:** `bash install.sh` (then paste a free HF Read token into `~/.gemini/config/mcp_config.json`)
