#!/usr/bin/env bash
set -e
D="$(cd "$(dirname "$0")" && pwd)"
bash "$D/scripts/install-claude-code-plugin.sh"
mkdir -p ~/.config/systemd/user ~/.gemini/config
sed "s|%h/titan-verify|$D|g" "$D/antigravity_ui/systemd/titan-mode-bridge.service" > ~/.config/systemd/user/titan-mode-bridge.service
chmod +x "$D/antigravity_ui/titan_mode_bridge.py" "$D/antigravity_ui/extra_media_mcp.py" 2>/dev/null || true
systemctl --user daemon-reload && systemctl --user enable --now titan-mode-bridge.service
[ -f ~/.gemini/config/mcp_config.json ] || sed "s|\$HOME|$HOME|g" "$D/antigravity_ui/mcp_config.example.json" > ~/.gemini/config/mcp_config.json
echo "[DONE] Orion V9 update installed. Add your HF Read token in ~/.gemini/config/mcp_config.json and restart Antigravity."
chmod +x "$D/antigravity_ui/orion_web_gui.py" "$D/orion-gui.sh" 2>/dev/null || true
bash "$D/orion-gui.sh"
python3 "$D/scripts/register_mcp.py"
mkdir -p "$HOME/.local/bin" && cp -f "$D/scripts/orion" "$HOME/.local/bin/orion" && chmod +x "$HOME/.local/bin/orion"
