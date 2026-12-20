# BetterGravity mode switcher and themes · Orion 12.0.0

The plugin adds a workflow menu, native effort control and two themes to Antigravity. The Orion MCP tools work independently of this optional UI.

## Install from the full project

1. Review [BetterGravity's installation and permissions](https://github.com/YashjitPal/BetterGravity/blob/main/docs/installation.md). Install BetterGravity separately and close Antigravity.
2. In the full Windows ZIP, double-click **Orion.cmd** and enter **3**. On Linux run `python3 -B scripts/setup_orion.py plugin` from the project root. Existing files get a backup before replacement.
3. Start the mode bridge with menu **4** or `python3 -B scripts/setup_orion.py bridge`. Keep the window open. The bridge can update the marked section in your Gemini instructions.
4. Open **Antigravity → Settings → BetterGravity → Plugins**. Enable Developer mode if required and enable **Titan Verify 5-Mode Switcher & Claude Theme**. Restart the editor.
5. Open the composer, choose a mode and effort, then inspect [bridge status](http://127.0.0.1:50888/mode). Fable 5.2 with Max should show `intelligence` and `max`. These labels control a workflow and a host effort request. They do not supply a model account.

## Install from the plugin-only ZIP

Extract the archive. Use **Add plugin** in BetterGravity to select `plugins/titan-mode-switcher`, the directory holding `plugin.json` and `index.js`. Copy the two CSS files in `themes` to your BetterGravity themes directory if desired. On Windows this is `%APPDATA%\BetterGravity\themes`. The plugin-only ZIP requires an existing Orion installation for MCP and bridge services. Only install one copy of the mode switcher.

To remove the plugin, disable it in BetterGravity, stop the bridge and restore any replaced files from their backups. Consult the [complete setup and rollback guide](https://github.com/Happyverma-create/titan-verify/blob/v12.0.0/README.md) for mode mappings, configuration and troubleshooting.
