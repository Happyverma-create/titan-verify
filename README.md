<!-- ORION_V9_START -->
# Orion V9 Update (TITAN-VERIFY)

Adds a standalone **Claude Code UI BetterGravity plugin**, persistent `systemd` model/effort switching, updated reasoning & media tiers, and a **$0 local + cloud MCP media studio** to TITAN-VERIFY.

## What's New in Orion V9
- **Orion V9 Setup Studio Web GUI (`./orion-gui.sh` -> `http://127.0.0.1:50889`):** Browser-based installer with **70 AI providers**, dynamic masked API-key paste & connection test boxes, **Top-10 curated model selectors** per mode with 1-click Auto-Pick, and 1-click plugin/bridge management.
- **Standalone Claude Code UI Plugin (`plugins/claude-code-ui/`):** Dark workspace UI, centered single-line prompt bar, silent model dropdown, automatic startup sync, and native **Gemini 4 Hydrogen** effort switching (`Low` / `Medium` / `High` / `Max`).
- **Persistent Mode Bridge (`antigravity_ui/titan_mode_bridge.py` + `systemd`):** Runs automatically on login at `127.0.0.1:50888`, syncs `~/.gemini/GEMINI.md` and `~/.titan-verify/active_mode.json`, and keeps the underlying Gemini 4 Hydrogen runtime separated from Standard/Base mode.
- **Zero-Cost Media & Video MCP Stack:**
  - **Hugging Face ZeroGPU (`huggingface`):** Free Read token (`hf_...`) with `gr1_z_image_turbo_generate` and `dynamic_space` for on-demand image/video/audio Spaces.
  - **Local Video Editing (`kinocut` / `ffmpeg-studio`):** Unlimited local cuts, overlays, audio sync, and keyframe extraction for visual self-critique.
  - **Extra Local & Overflow Media (`antigravity_ui/extra_media_mcp.py`):** `render_local_card`, `render_local_video_clip`, and `pollinations_draft_image` for zero-quota rendering and draft overflow.

## Model & Media Tiers
| UI Model | Mode Tag | Reasoning Tier | Media & Video Protocol |
| --- | --- | --- | --- |
| **Fable 5.2** | `@intelligence` | **BEST:** 5-provider fusion, Red-Team, Arbiter, Best-of-N verification, fresh-context critic | `extra-media` drafts -> free Hugging Face ZeroGPU hero shots -> local `kinocut`/`ffmpeg-studio` edits + multi-frame critique |
| **Opus 5.5** | `@titan-max` | **INSANE:** Deep local TDD, external cloud critic cascade, adversarial edge-case review, checkpointed retries | Free Hugging Face ZeroGPU + `extra-media` drafts + local video compositing with keyframe inspection |
| **Sonnet 5.5** | `@titan-gpu` | **HIGH-SPEED PRO:** Local TDD + OpenRouter & Kaggle Dual-T4 critic ensemble | Free Hugging Face ZeroGPU + `extra-media` drafts + local edits with single-pass check |
| **Haiku 5.5** | `@titan` | **FAST VERIFIED:** Local TDD, polyglot checks, mutation & receipts | Local `extra-media` cards/clips and `kinocut`/`ffmpeg-studio` cuts, fast ZeroGPU images on request |
| **Hydrogen 4** | *(Base)* | **STANDARD:** Direct Gemini 4 Hydrogen execution | Invokes media MCP tools only when explicitly requested |

## Quick Install
- **Add Claude Code UI plugin only:**
```bash
bash scripts/install-claude-code-plugin.sh
```
- **Install full Orion V9 update (plugin + `systemd` bridge + MCP template):**
```bash
bash install-orion-v9.sh
# Launch the Web Setup GUI anytime:
bash orion-gui.sh
```
Then replace `YOUR_HF_TOKEN_HERE` in `~/.gemini/config/mcp_config.json` with a free Hugging Face **Read** token and restart Antigravity.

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
