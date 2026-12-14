# Orion V9

Antigravity enhancement stack with a standalone **Claude Code UI BetterGravity plugin**, persistent `systemd` model/effort bridge, tiered verification modes, and a $0 media MCP studio.

## Included
- **Claude Code UI Plugin (`plugins/claude-code-ui/`):** Dark UI, centered prompt bar, silent model dropdown, and native Gemini 4 Hydrogen effort control (`Low`/`Medium`/`High`/`Max`).
- **Mode Bridge (`antigravity_ui/titan_mode_bridge.py`):** Syncs **Fable 5.2** (`@intelligence`), **Opus 5.5** (`@titan-max`), **Sonnet 5.5** (`@titan-gpu`), **Haiku 5.5** (`@titan`), and **Hydrogen 4** (Base) to `~/.gemini/GEMINI.md`.
- **Free Media MCP Stack:** Hugging Face ZeroGPU (`gr1_z_image_turbo_generate`, `dynamic_space`), local `kinocut`/`ffmpeg-studio` editing, and `extra-media` (`render_local_card`, `render_local_video_clip`, `pollinations_draft_image`).

## Install
- **Claude Code UI plugin only:** `bash scripts/install-claude-code-plugin.sh`
- **Full Orion V9 stack:** `bash install.sh` (then paste a free HF Read token into `~/.gemini/config/mcp_config.json`)
