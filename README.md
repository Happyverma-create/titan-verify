# McCarthy V15 — based on Cathy Architecture

**Titan Verify 15.1.0 · HyperDive V37.5**
[Download the release ZIP](https://github.com/Happyverma-create/titan-verify/releases/download/v15.1.0/McCarthy-15.1.0.zip) · [Checksums and release notes](https://github.com/Happyverma-create/titan-verify/releases/tag/v15.1.0) · [Windows checks](https://github.com/Happyverma-create/titan-verify/actions/workflows/windows.yml) · [MCP reference](docs/MCP.md) · [Changelog](CHANGELOG.md)

McCarthy gives a coding agent 42 intelligence tools and 3 independent review tools. HyperDive adds a desktop assistant with a text box, live voice, screen grounding and action verification. Both can use the same Setup Studio provider accounts. You decide which providers to enable. Installation leaves `mode_models.json` and the native Helium effort controls intact.

| Goal | Guide |
|---|---|
| Install the desktop assistant | [Windows](#windows-desktop-installation) · [KDE/X11](#linux-desktop-installation) |
| Test without a key or microphone | [First run](#first-run) · [Verification](#verification) |
| Configure the editor and providers | [Antigravity](#2-connect-antigravity) · [Mode switcher](#3-add-the-optional-bettergravity-plugin) · [Studio](#4-configure-providers-in-setup-studio) |
| Understand model choices | [Cathy scoring](#cathy-scoring) · [Fallback matrix](#fallback-matrix) |
| Control costs or inspect results | [Budget controls](#reasoning-and-cost-controls) · [Telemetry and privacy](#telemetry-and-privacy) |

```mermaid
flowchart TD
  IDE[Antigravity] --> MCP[McCarthy MCP and Titan Verify]
  Card[BetterGravity sidebar] --> L[Local launcher 8769]
  L --> H[HyperDive text and voice HUD]
  H --> W[30 Hz local watcher]
  W --> G[DOM or accessibility or OCR]
  G -->|clear target| A[Native OS action]
  G -->|ambiguous| R[Cathy adaptive routing]
  H -->|planning| R
  R --> B[Provider bridge]
  B --> S[Setup Studio 50889]
  MCP --> S
  S --> P[Enabled provider endpoints]
  R -->|grounded action| A
  A --> V[LiveVerify]
  V -->|observed outcome| R
  V --> D[Telemetry 8765]
  R --> D
  D --> S
```

Local screen work and external inference have different privacy boundaries. Opening the HUD starts a local watcher. Starting Voice Live can send microphone audio and screen frames to the voice provider. A planning or vision request can send task text, tool results, or screenshots to an enabled provider. Keep sensitive windows closed. Use the offline smoke checks first.

## Windows desktop installation

1. Download **McCarthy-15.1.0.zip** and **SHA256SUMS.txt** under **Releases → McCarthy V15 → Assets**. [Check the download](#1-download-and-check-on-windows). Install 64-bit CPython 3.12 with the Python launcher.
2. Right-click the ZIP, select **Extract All**, and open the extracted **titan-verify-15.1.0** folder. Keep this folder in a writable location. Close BetterGravity before updating its settings.
3. Right-click the folder background, choose **Open in Terminal**, select PowerShell, and run the following as your normal user.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\install_windows.ps1"
```

The installer creates `.venv`, installs the CLI and desktop dependencies, checks MCP and native imports, and adds per-user Start menu shortcuts. It enables the HyperDive card and starts a loopback launcher at sign-in using a Startup shortcut. The launcher waits for a button press. The execution policy flag lasts for this PowerShell process.

| Switch | Effect |
|---|---|
| `-NoPlugin` | Leave BetterGravity untouched. Use this when running standalone. |
| `-NoStartup` | Skip launcher startup and the login shortcut. Run `.\.venv\Scripts\python.exe .\scripts\hyperdive-launcher.py` manually for the card. |
| `-NoShortcuts` | Skip the Start menu group. |
| `-RegisterMcp` | Merge the legacy server names into the editor configuration with backups. |
| `-CheckOnly` | Check an existing environment without installing or registering anything. |
| `-NoInstall` | Rebuild shortcuts and integration using existing dependencies. |

4. Open **Start → McCarthy V15 → McCarthy Studio** or run `.\McCarthy.cmd studio`. Open [Studio](http://127.0.0.1:50889) and leave it running. Use the [provider setup](#4-configure-providers-in-setup-studio) to enable only the accounts you want.
5. Open **Start → McCarthy V15 → HyperDive** or run `.\scripts\hyperdive_win.bat`. For a launcher-managed session, open the card instead. Do not run the editor or target application as administrator.
6. To remove the login entry, press **Win+R**, enter `shell:startup` and remove **HyperDive Launcher.lnk**. Disable the card in BetterGravity before removing `%APPDATA%\BetterGravity\plugins\hyperdive-sidebar`. Retain your data directories if you plan to reinstall.

Windows uses per-monitor DPI awareness v2, physical monitor rectangles, a virtual desktop origin that can be negative, DWM frame bounds and Win32 SendInput. UI Automation exposes visible controls. The capture path tries DXGI on a single monitor and falls back to MSS, including on multi-monitor setups. Set `$env:HYPERDIVE_DXGI="0"` before launch to force MSS. OCR tries Tesseract and can use RapidOCR with ONNX Runtime. Actual frame and input latency depend on your display, drivers, application permissions and hardware.

## Linux desktop installation

Use a KDE **X11** session for pointer and window automation. On Debian or Ubuntu, open Konsole in the extracted repository and run the following. The system packages provide X11, clipboard, OCR and PulseAudio-compatible capture. The system Python environment makes the optional AT-SPI bindings visible.

```bash
sudo apt install python3-venv python3-gi gir1.2-atspi-2.0 xdotool xclip x11-utils wmctrl tesseract-ocr pulseaudio-utils libxcb-cursor0
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install . -r requirements-linux.txt
sh scripts/mccarthy check
sh scripts/mccarthy studio
```

In another terminal, run `.venv/bin/python hyperdive_cu/hyperdive_gui.py`. To use the card, close BetterGravity, run `.venv/bin/python scripts/install_hyperdive.py`, restart BetterGravity, and keep `.venv/bin/python scripts/hyperdive-launcher.py` running instead of starting the GUI directly. The default plugin folder is `~/.config/BetterGravity/plugins/hyperdive-sidebar`. For an existing user service, point its ExecStart at that absolute interpreter and launcher path. The legacy `orion_*` imports, `Orion.cmd`, `scripts/orion` and MCP IDs remain available.

## First run

1. Start with `.\McCarthy.cmd check` or `sh scripts/mccarthy check`. Expect 42 and 3 tools and an integer successor verified with zero provider requests. This is a local functional check.
2. Open a blank editor document. In HyperDive, open the settings drawer and choose **Balanced**, **Default**, and browser **Def**. Try a text command such as “Type hello in the editor” with focus in a disposable document. Confirm the visible text before trying a longer workflow.
3. Open [live telemetry](http://127.0.0.1:8765). Inspect the selected mode, actual provider, model, effort and outcome. A local action can show `NONE` without a provider request.
4. **BetterGravity card.** Click HyperDive on the left to open or focus the managed instance. Right-click for Voice Live, restart, or stop. If the app is already open, use its voice toggle to start listening. The launcher can only stop instances it started. A manually opened window is independent.
5. **Voice Live.** Configure a verified Google Gemini key with access to the configured Live model. Choose your default microphone and playback device and enable microphone access for desktop apps. Start Live in the drawer. Try “Open Notepad”, “सर्च बॉक्स पर क्लिक करो”, or “Search box mein hello type karo”. Stop listening before discussing private information. Use the text box for local commands if voice is unavailable.

### HyperWrite, HyperClick and LiveVerify

- **HyperWrite** pastes a complete Unicode string, including Hindi and source code, and checks the focused field before a requested submit. Windows uses `CF_UNICODETEXT`. Fast mode skips the old clipboard read, so the pasted text may stay on the clipboard. Never use it for credentials.
- **HyperClick** combines active-window bounds, accessibility roles, text matches and visual hints. The vision path uses a 0–1000 ruler and can request a native 420 × 320 crop. Precision asks for a second look on uncertain visual targets. A failed required crop stops that attempt. Sensitive named targets, such as delete and purchase, require manual review.
- **Default** uses native shortcuts and local controls. **Pure30Hz** displays a separate cursor and samples pointer shape and nearby pixels before clicking. The 30 Hz figure is the watcher target. Speed modes tune pointer timing and verification independently.
- **LiveVerify** compares before and after evidence in both cursor modes. A new menu can indicate a pending decision. Inspect `live_verification.reached_required` separately from the tool's `ok` field. Never resend when delivery is uncertain.
- **Voice** uses full-duplex PCM capture and playback. WASAPI loopback on Windows or the speaker monitor on Linux helps suppress self-echo during interruptions. EN, Hindi and Hinglish recognizers share local intent handling. Language quality varies by provider and audio device.
- **Low bandwidth** targets 5–15 Mbps connections. Set `HYPERDIVE_LOW_BANDWIDTH=1` before launch. Live frames use up to 768 × 432 JPEG at quality 48. Local full-resolution crops remain available for vision. The network path prefers IPv4 and permits fallback.

### Browser access

**Def** uses the ordinary signed-in browser through visible controls. There is no debugging flag by default. Choose **CDP** in the HUD to opt in, then launch a dedicated window. For Windows, select the browser in this command.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\cdp_browser_win.ps1" -Browser Edge
```

The launcher reads `~/.hyperdive/cdp_mode.json` every time. A missing or invalid setting gives a normal launch. In CDP mode, Chrome, Brave, Vivaldi and Opera share port 9222, Edge uses 9223 and Code uses 9224. Run one browser per port. Use `-DryRun` to inspect the arguments. Debug profiles live in `~/.hyperdive/cdp-profiles`. Sign in separately there if necessary. Existing cookies, credentials and signed-in profiles are never copied. The Linux client can use a dedicated local browser with the same port convention. Returning to Def stops discovery. Close debug windows separately to shut down their listeners. Never expose a debugging port to the network.


## Cathy scoring

Studio uses its existing catalog of 70 built-in entries and any user-defined endpoints. Media-only services, unavailable local runtimes and unsupported transports do not become chat candidates. Enabled, verified services must have a discovered model ID. Use the discovery controls in Studio for an empty list. The bridge fetches names and capabilities with a local token. Studio rechecks eligibility before every request. A missing network response causes a retry after five seconds. An active Studio with zero available routes fails closed. If Studio is offline, the previous direct environment cascade retains its ordering.

The same language model can be useful for a code repair and unsuitable for an interactive click. Cathy scores it independently for each lane. For model `m` and lane `l`, the displayed score is

```text
CAS(l,m) = clamp(sum(weight[l,i] * axis[m,i]) / 100 - health - network, 0, 100)
health   = 25 * failed_attempts / max(1, recent_attempts)
network  = 0.12 * (200 - bandwidth - latency) during high jitter or low bandwidth
```

Each weight row sums to 100. Scores display three decimals. Cold starts use explicit priors. Inspect the sample count in [Cathy JSON](http://127.0.0.1:8765/api/cathy) before interpreting a ranking. Values describe one session on one machine. They do not establish a model's general intelligence, accuracy in a language, or performance on another account.

| Axis | Signal |
|---|---|
| G · Grounding | Ruler validity, zoom resolution and the observed result of a grounded action |
| T · Time | Measured call duration as a proxy for time to first action. Latency score is `100 / (1 + (0.7 EMA + 0.3 p95) / 1200)` with milliseconds and up to 64 samples |
| A · Adaptation | Outcome feedback for the chosen effort, including failed verification |
| D · Tool discipline | Valid structured calls, allowed tool names and completion evidence |
| V · Voice | Native speech capability and voice feedback when available. A prior cannot measure multilingual recognition quality |
| R · Resilience | Smoothed success rate from the latest 32 attempts, plus hard cooldowns and a rolling failure penalty |
| B · Bandwidth | Payload-size estimate and compact JPEG observations. Jitter above 60 ms activates the network penalty |

### Fallback matrix

The weights below are in **G / T / A / D / V / R / B** order. Each numbered Studio slot must be compatible with the task and use a different provider and inferred upstream family from earlier slots. The router ranks the eligible pool by CAS, so an installed fast model can outrank a larger model for clicks. Model availability and capabilities depend on your account. The examples describe the intended work in each slot. Empty slots stay empty. Family detection uses model IDs and cannot see undisclosed upstream relationships.

| Mode | Starting effort | Weights | Primary | Fallback 1 | Fallback 2 | Rescue or stop |
|---|---|---|---|---|---|---|
| Voice Live | Minimal | 0/30/0/20/35/0/15 | Gemini Live SDK | Opt-in OpenAI Live or Realtime | Opt-in Groq STT, Cerebras text, local TTS | Text HUD or local intents |
| Hyper, Default, Def | Local then minimal | 30/40/0/15/0/0/15 | Accessibility or fast vision | Other fast vision | Multimodal JSON | Fourth eligible route or local OCR |
| Pure30Hz | Minimal | 45/30/15/0/0/0/10 | Native crop and vision | Independent vision | Alternative vision | Hover check or stop |
| Balanced | Low | 35/20/25/20/0/0/0 | Adaptive vision | Second vision family | Hosted vision | Remaining route |
| Precision | Low | 50/0/25/20/0/5/0 | Grounding and zoom | Second vision family | Independent check | Stop on unresolved zoom |
| CDP | Local then minimal | 0/35/25/40/0/0/0 | Local DOM | Fast selector help | Alternative vision | Visible controls |
| Brain Auto | Low | 20/0/35/30/0/15/0 | Adaptive tool model | Tool planner | Hosted reasoner | Remaining route |
| Brain Fast | Minimal | 30/40/0/15/0/0/15 | Fast tools | Alternative tools | Low-latency tools | Local steps |
| Brain Deep | High | 0/0/45/35/0/20/0 | Coding reasoner | Independent reasoner | Hosted tool model | Local diagnostics |
| LiveVerify | Local then minimal | 20/45/0/35/0/0/0 | Pixel or DOM evidence | Vision JSON | Independent vision | Leave unverified |
| Low bandwidth | Minimal | 20/35/0/0/0/10/35 | Local or compact vision | Lowest measured latency | Small-payload route | Local OCR or DOM |

**Thinking ladder.** A clear local match uses `NONE` and no model tokens. Simple turns begin at `MINIMAL`. Compound anchors and jitter can move to `LOW`. Ambiguity, a failed tool or a three-step task can reach `MEDIUM`. Repeated failures or long plans move to `HIGH`. `MAX` requests independent agreement on critical vision fields. The gateway requires a second provider for this check. A mismatch over 12 ruler units or contradictory outcome flags fails the pair. A provider can implement fewer effort levels. The gateway only sends explicit effort fields to compatible APIs.

Cooldowns are per provider and model. Live DNS failures and timeouts use 4 seconds, 503 responses use 6 seconds, rate limiting uses 65 seconds, and invalid models or access errors use 300 seconds. The historical pytest contract uses 30 seconds for transient failures. Provider errors are removed from the public ranking feed. Voice Live uses a separate native SDK path and reads the existing verified key in process. The Studio chat endpoint never returns a key. Backup speech services are off by default.

### Optional voice backup

The normal microphone route remains Gemini Live. You can explicitly enable speech-only backup using models already available on your verified accounts. OpenAI Live or Realtime receives audio after the primary fails or has no key. If you also enable the turn-based alternative, Groq receives a short in-memory WAV utterance and a verified Cerebras text model receives the transcript via Studio. Playback uses Windows speech synthesis or local `espeak-ng` on Linux. Without a local speech engine you can read the HUD reply. The backup sessions have no desktop tools or screen feed. Return to the ordinary HUD for desktop commands.

1. Verify your chosen providers in Studio. Use their standard API base URLs. Both the speech and text services can incur charges.
2. In the terminal that starts HyperDive, set only the backup variables you want. Replace each example value with a model ID from your own account. No new account or model is added. Use `export NAME="value"` on Linux.
3. To turn the backups off, close the terminal and launch normally, or remove the variables. Stop a voice session if the HUD shows an unexpected provider.

```powershell
$env:HYPERDIVE_OPENAI_LIVE_MODEL = "<your existing gpt-live or gpt-realtime ID>"
$env:HYPERDIVE_GROQ_STT_MODEL = "<your existing Whisper ID>"
.\scripts\hyperdive_win.bat
```

The backup protocols have simulated audio tests. See the [OpenAI WebSocket guide](https://developers.openai.com/api/docs/guides/realtime-websocket) and [Groq speech documentation](https://console.groq.com/docs/speech-to-text) for service-specific requirements.

## Telemetry and privacy

| Listener on 127.0.0.1 | Purpose | Protection |
|---|---|---|
| 50889 | Studio, `/api/cathy`, model inventory and completions | Host and Origin checks. The bridge requires `X-Cathy-Token` and rejects browser origins |
| 50888 | Existing editor mode bridge | Optional local process. Stop with Ctrl+C |
| 8765 | Dashboard, `/api/state`, `/api/cathy`, `/report` and screen preview | Host and same-origin checks. Keep private even on shared computers |
| 8769 | BetterGravity launch, status and stop | Exact host, origin checks and a per-user `X-HyperDive-Token` |

Studio configuration lives under `~/.titan-verify`. The local tokens are `~/.titan-verify/cathy.token` and `~/.hyperdive/launcher_token`. Unix token permissions are 0600. The Windows installer sets per-user ACLs on the configuration and plugin folders. The installer renders the sidebar credential only in the user's copy. Never share the installed plugin, backups, reports or debug profile. To rotate the launcher token, quit the launcher, move its token out of the way, reinstall the card and restart BetterGravity.

Local storage is not an encrypted password manager. Programs running as you may read these files or local telemetry. The dashboard can contain screen frames, window titles, commands and transcripts. Avoid port forwarding. Clear the event view and review copied diagnostics before sharing. Desktop actions and code execution run with your permissions. Use a disposable project for unfamiliar tasks and supervise sensitive work.

## Verification

From an environment with the desktop dependencies, install test tools and run these commands from the repository root. Linux can use `QT_QPA_PLATFORM=offscreen` on a headless runner. The Windows workflow checks the packaged launcher in a path containing spaces, runs contracts and verifies Windows imports and CDP arguments. The original desktop tests include Linux-specific fixtures.

```bash
python -m pip install pytest hypothesis
python -m pytest -q tests
python -m pytest -q hyperdive_cu/tests
python -B scripts/setup_orion.py check
python -B scripts/check_orion_services.py
python -B scripts/check_orion_mcp.py
python -B scripts/mcp_reference.py --check
python hyperdive_cu/hyperdive_gui.py --smoke-test
```

For just the new routing and Windows tests, run `python -m pytest -q tests/test_cathy.py tests/test_windows_platform.py`. The tests inject a provider outage, exercise the real loopback HTTP handler, reject unlisted requests, compare independent vision answers and check mock Win32 monitor, clipboard, device and focus behavior. Hardware timing, live speech recognition and paid endpoints require separate measurements.

| Symptom | Check |
|---|---|
| Card says offline | Start the launcher shortcut, verify port 8769, then restart BetterGravity. Reinstall the card if its token changed. |
| No routes | Start Studio, verify the provider and discover model IDs. Wait up to 45 seconds for refresh. A text-only model cannot inspect an image. |
| Incorrect window or coordinates | Check display scaling and application elevation. Relaunch HyperDive after changing monitors. Try Balanced with DXGI disabled. |
| No sound or repeated echo | Select the default microphone and speakers before starting Live. Check the Windows microphone privacy setting or `pactl info` on Linux. |
| Unexpected browser profile | Use Def for ordinary signed-in windows. A new CDP profile starts empty by design. |
| Local helper times out | Check loopback firewall rules for the Python executable. Keep all listeners local. |


## 1. Download and check on Windows

1. Open [Releases](https://github.com/Happyverma-create/titan-verify/releases). Open **McCarthy V15** and expand **Assets**. Download **McCarthy-15.1.0.zip** and **SHA256SUMS.txt** to Downloads. The ZIP includes the project, launcher, setup scripts, plugin, both themes, native source, examples and tests.
2. To check the download, right-click **Start → Terminal** and use the PowerShell tab. Compare the long hex string printed by the first command with the ZIP row in the second. Stop if they differ.
   ```powershell
   Set-Location "$HOME\Downloads"
   (Get-FileHash ".\McCarthy-15.1.0.zip" -Algorithm SHA256).Hash
   Get-Content ".\SHA256SUMS.txt"
   ```
3. Check Python in a new terminal with `python --version` or `py -3 --version`. Use Python 3.10 or newer. The Windows release workflow uses 64-bit CPython 3.12. If Python is missing, open [Python for Windows](https://www.python.org/downloads/windows/), choose a supported Python 3 Windows installer for your processor, and run it. With the traditional installer select **Add python.exe to PATH → Install Now**. Reopen Terminal and check again.
4. In **File Explorer → Downloads**, right-click the ZIP, choose **Extract All…**, select a permanent writable location such as `C:\Users\YourName\Tools` and click **Extract**. Open the inner **titan-verify-15.1.0** folder. You should see `McCarthy.cmd`, `README.md`, `scripts` and `antigravity_ui` together. Avoid running the launcher inside the ZIP.
5. Double-click **McCarthy.cmd**. Windows may hide the extension and show **McCarthy** with type **Windows Command Script**. Enter **1**. Look for these three lines. Missing optional tools are listed separately.
   ```text
   [OK] orion-intelligence / 42 tools
   [OK] Verified integer successor / 0 provider requests
   [OK] orion-redteam / 3 tools
   ```
6. Reopen the launcher for each additional action. You can also click the folder's address bar, enter `powershell`, press **Enter** and use the commands below. They work without activating a virtual environment.

| Menu | PowerShell from the extracted folder | Effect |
|---|---|---|
| **1** | `.\McCarthy.cmd check` | Runs a disposable local test. Leaves your settings alone. |
| **2** | `.\McCarthy.cmd register` | Merges the two server entries into your MCP configuration. |
| **3** | `.\McCarthy.cmd plugin` | Installs the BetterGravity mode switcher and dark and light CSS files. |
| **4** | `.\McCarthy.cmd bridge` | Runs the mode bridge on `127.0.0.1:50888` until stopped. |
| **5** | `.\McCarthy.cmd studio` | Runs the configuration site on `127.0.0.1:50889` until stopped. |
| **0** | | Exits the menu. |

The Windows ZIP contains portable Python source. Python itself, third-party apps, credentials, model weights, compiled toolchains and cloud accounts are separate. The V9 scripts remain for older setups. Use **McCarthy.cmd** for a new install.

## 2. Connect Antigravity

MCP (Model Context Protocol) lets the editor start McCarthy as local Python processes. You can use both servers without the theme, mode bridge or provider accounts.

1. In the **Antigravity IDE**, open the agent side panel, click **… → MCP Servers → Manage MCP Servers → View raw config**. Note the path, then close the config tab without leaving unsaved edits. In the **Antigravity app**, look under **Plugins → Installed → MCP Servers**. If the list is hidden, switch **Settings → General → Interface Layout** to **Software Engineering**. See [Google's MCP guide](https://antigravity.google/docs/mcp/?tab=ide) for client-specific details.
2. Close the editor. Open **McCarthy.cmd → 2**. The default global file is `%USERPROFILE%\.gemini\config\mcp_config.json`. The installer will use an existing legacy `.gemini\antigravity\mcp_config.json` when it is the only one. If both exist or the editor opened a workspace file, specify the exact path from step 1. For example, choose **one** of these commands.
   ```powershell
   .\McCarthy.cmd register --config "$HOME\.gemini\config\mcp_config.json"
   .\McCarthy.cmd register --config "C:\Work\My Project\.agents\mcp_config.json"
   ```
3. Check the printed destination. McCarthy writes the current Python executable and absolute script paths. It preserves unrelated entries and existing per-server settings such as `env` and `timeoutSeconds`. Changed files get uniquely named `.bak` siblings. Keep backups private. A malformed JSON file or conflicting remote entry stops registration.
4. Reopen the editor. Return to **MCP Servers**, refresh if offered and enable **orion-intelligence** and **orion-redteam**. Check server details for `adaptive_solve` and `run_redteam`. If either is disabled, enable it in the client. You can leave other third-party servers off.
5. Open a fresh chat and try the following request. Inspect the tool call card to confirm the client used the right server. Chat itself may use your host model.
   ```text
   Call intelligence_status and redteam_status. Report the configured modes
   and available tools. Do not send a panel request or change files.
   ```
6. Try the [zero-request example](#run-a-local-search). For a fully local first test independent of editor behavior, use menu **1**.

**Optional media server.** Run `.\McCarthy.cmd register --media` and reopen Antigravity to add `extra-media`. Its local card and clip tools require a compatible FFmpeg build with SVG decoding on PATH. Check `ffmpeg -version`. The image drafting tool calls an external service. Only enable tools and data transfers you intend to use. The example MCP JSON in the source tree contains extra integrations and platform-specific paths. Preserve your own config.

## 3. Add the optional BetterGravity plugin

The included plugin changes the Antigravity interface and sends mode selections to a local bridge. BetterGravity is a separate third-party modification to Antigravity. Review its [installation instructions](https://github.com/YashjitPal/BetterGravity/blob/main/docs/installation.md) and [plugin permissions](https://github.com/YashjitPal/BetterGravity/blob/main/docs/plugins.md) before enabling it. Plugins run inside the editor and can access sensitive content.

1. Install and open Antigravity once, then close it. If BetterGravity is already installed, go to step 3.
2. In [BetterGravity releases](https://github.com/YashjitPal/BetterGravity/releases), choose the Windows installer matching your system. Run it, verify the detected Antigravity location and choose **Install**. If detection fails, choose the folder containing `Antigravity.exe`. Open Antigravity, check **Settings → BetterGravity**, then close it.
3. Run **McCarthy.cmd → 3**. This copies `plugins\titan-mode-switcher\index.js`, `plugin.json` and both CSS themes into the appropriate subfolders of `%APPDATA%\BetterGravity`. The installer backs up replaced files without deleting other plugins. For a different content directory, run `.\McCarthy.cmd plugin --destination "D:\My BetterGravity"`.
4. Run **McCarthy.cmd → 4**. Keep that window open. Open [the local bridge status](http://127.0.0.1:50888/mode) and check that it returns JSON. This bridge can update the marked UI section in `%USERPROFILE%\.gemini\GEMINI.md` and an existing `.gemini\antigravity\GEMINI.md`. Back up custom rules before the first change.
5. Reopen Antigravity. In **Settings → BetterGravity**, enable **Developer mode** if required by your installed version. Open **Plugins** and enable **Titan Verify 5-Mode Switcher & Claude Theme**. If importing manually, select **Add plugin** and choose the folder containing `plugins\claude-code-ui\plugins\titan-mode-switcher\plugin.json`. Restart the editor.
6. Open a new chat. At the bottom of the composer, open the **mode** dropdown and choose **Fable 5.2**. Open the adjacent **reasoning** dropdown and choose **Max**. Confirm **Gemini Helium** in the native picker. Max corresponds to **Extra**. If Helium is unavailable, check [host availability](https://antigravity.google/docs/models/?app=antigravity). Leave the permission control on **Manual** or **Request Review**. Changing the theme or the effort is independent of granting execution permissions.
7. Reload [bridge status](http://127.0.0.1:50888/mode). Check for `"mode": "intelligence"`, `"at": "@intelligence"` and `"effort": "max"`. Change the mode once and check that the response changes too. The bridge reports the requested setting. Confirm the native effort indicator in your host if available. A host update can change the controls the plugin can find.
8. To run the bridge at sign-in, open Studio in another window using menu **5**, then use **3. 1-Click Installer & Status → Persistent Mode Bridge → Enable & Restart Bridge**. This optional action adds `orion-mode-bridge.vbs` to Windows Startup. For manual use, keep menu **4** open and press **Ctrl+C** when done.

| Plugin label | Verification workflow | What it can use |
|---|---|---|
| Fable 5.2 | `@intelligence` | Fusion, executable red-team review and configured providers |
| Opus 5.5 | `@titan-max` | Local checks and a spec-aware critic |
| Sonnet 5.5 | `@titan-gpu` | Ensemble review and optional cloud training workflows |
| Haiku 5.5 | `@titan` | Local verification and mutation checks |
| Gemini Helium | Base | Ordinary host behavior |

These are **workflow labels**. Selecting one does not download a model, grant account access, establish a benchmark ranking or switch the host to a named frontier model. **Max** requests the host's highest supported effort. **Deep** is an independent McCarthy budget option. A selection in the UI does not by itself prove that a tool ran. Check tool output and receipts. The tagged verification workflows require the [skills and CLI](#6-install-the-optional-cli-and-skills).

### Restore a missing Claude Code profile banner

1. Save your work and fully quit Antigravity. Leave your saved profile in place.
2. Open a terminal in the extracted folder. On Windows, run `.\McCarthy.cmd banner`. On Linux, run `sh scripts/mccarthy banner`. If no profile is enabled, open Setup Studio, choose the banner settings, enter your display name, optionally choose a photo, and save.
3. Reopen Antigravity. Check above **Settings** and below the HyperDive card. Resize the sidebar once. The profile should remain visible even if the bridge is still starting.
4. To remove the banner, use the removal control in Setup Studio and restart Antigravity. The installer keeps a copy of the previous BetterGravity settings in `settings.before-banner.bak` when updating the enabled list.

The installed plugin contains a local copy of the display profile and photo for offline use. Keep that folder private. The release ZIP contains only the renderer. The display label has no effect on account access or model selection.

## 4. Configure providers in Setup Studio

**If your pool already works, skip configuration.** Installation and the local test leave `mode_models.json` intact. Adding keys is optional. Use a trusted private machine. Provider credentials are local files under your user profile, including `.titan-verify\providers.json` and `.titan-verify\.env`. Keep these, account tokens and their backups out of shared folders and Git.

1. Run **McCarthy.cmd → 5**. Leave the window open and visit [http://127.0.0.1:50889](http://127.0.0.1:50889). Keep both services bound to loopback. A Kaggle token is only needed for Kaggle jobs.
2. Select **1. Providers & API Keys**. Search for a provider you already use. Select its card. An **Env Locked** key comes from the process environment. Update it there and restart the server if necessary.
3. Check the API base URL before entering any credential. Use the final service URL directly, since the built-in HTTP client blocks redirects to another origin. Use **Test Connection** only when you intend to contact that endpoint. Choose **Save Provider Key** to verify, discover available models and store the key. This can use quota. To use an existing compatible endpoint, choose **+ Add Custom Provider**, confirm the API style and base URL, enter model IDs if needed and use **Verify & Add Custom Provider**.
4. Open **2. Modes & Top-10 Models**. Review each mode, then choose primary and critic entries from your own accounts. **Save & Sync to Antigravity** rebuilds the active and standby lists for the displayed modes. It can fill unused slots with available models. **Auto-Pick Best Available for All Modes** writes new selections immediately. Both actions can replace a customized pool. Save a private backup before using either.
5. Open **3. 1-Click Installer & Status** to see detected servers and bridge state. Restart the MCP connections after changing providers. Use `redteam_status` to inspect routes before an intentional panel call. Stop Studio with **Ctrl+C**.

Model-backed tools can transmit tasks, selected file contents and public diagnostics to the configured endpoints. Use `local_only=true` and `limits.max_requests=0` for an offline McCarthy solve. Those settings apply to that call. Host chat, Fusion, media, standalone reviews and training each have their own network behavior and billing. Treat generated programs and shell scripts as untrusted until reviewed. The local executor uses ordinary user permissions.


## 5. Add the native verifiers

This step enables dual-engine `challenge_cases` and `solve_constraints` and the built-in challenge option on repair tasks. Pure Python examples and the first-launch check work without a compiler.

1. Install [MSYS2](https://www.msys2.org/). Open **Start → MSYS2 UCRT64** and run `pacman -Syu`. If prompted to close the window, reopen UCRT64 and repeat the update. Install [GCC for UCRT64](https://packages.msys2.org/packages/mingw-w64-ucrt-x86_64-gcc?repo=ucrt64) with `pacman -S --needed mingw-w64-ucrt-x86_64-gcc`.
2. Search Start for **Edit environment variables for your account**. Under **User variables**, select **Path → Edit → New**. Add `C:\msys64\ucrt64\bin` or your actual UCRT64 bin folder. Confirm with **OK** in each window. Keep existing entries.
3. Get [Rust via rustup](https://rust-lang.org/tools/install/). Use the Windows installer for your processor. Allow it to install required Visual Studio C++ build tools and Windows SDK components when prompted. Select the default stable toolchain.
4. Close Terminal and the editor, reopen PowerShell in the release folder and run the following commands. The last check uses disposable settings and a simulated provider on the loopback interface.
   ```powershell
   g++ --version
   rustc --version
   .\McCarthy.cmd check
   python -B ".\scripts\check_orion_mcp.py"
   ```
5. In the editor, call `challenge_cases` with `{"kind":"lis_length","inputs":["4 3 1 2 4"],"background":false}`. The expected answer is `3`. The first call compiles two programs. Subsequent calls reuse those executables for the life of that MCP process. Missing compilers or disagreement should stop verification.

**C++ sanitizer coverage.** The native challenge checks use two independent implementations. Checking a separate C++ candidate with `metacog_verify_sandbox` also requests address and undefined-behavior sanitizers by default. Some Windows toolchains lack these runtimes. Use `sanitize=false` only when you intend to run ordinary output checks without sanitizers. For sanitizer coverage, run the Linux checks with a compatible compiler. The Windows workflow tests ordinary C++ output comparisons and excludes the Linux sanitizer test.

## 6. Install the optional CLI and skills

For the two McCarthy MCP servers, steps 1–2 are sufficient. Install the CLI if you want the VINCE V8 verification rules, hooks, mapping, mutation testing or the tagged workflows. Installing Python dependencies uses the package index. Preview integration changes before applying them.

1. Open PowerShell in the release folder. Create a virtual environment and install the CLI and local development tools.
   ```powershell
   python -m venv ".venv"
   .\.venv\Scripts\python.exe -m pip install ".[dev]"
   .\.venv\Scripts\titan-check.exe . --no-cloud --cmd "python -B scripts/setup_orion.py check"
   .\.venv\Scripts\titan-install.exe --targets antigravity --skip-mcp --skip-bridge --dry-run
   ```
2. Review the files listed. The installer can write `GEMINI.md`, the nine skills and `.gemini\config\hooks.json`. Here `--skip-mcp` preserves the existing MCP selection and `--skip-bridge` omits the separate Kaggle helper directory. Neither flag disables the McCarthy mode bridge.
3. The host must be able to start commands such as `titan-receipts` by name. In File Explorer open `.venv\Scripts`, copy the full address and add that exact directory to your user **Path** as in step 5. Restart the editor and terminal. Check `Get-Command titan-receipts`. Keep this environment in place while hooks use it.
4. To apply the preview, run `.\.venv\Scripts\titan-install.exe --targets antigravity --skip-mcp --skip-bridge`. Supported targets also include `codex`, `claude` and `cursor`. Use `--targets antigravity,codex` for two clients. Review changes in each client's settings. MCP registration for the two local McCarthy servers is separate from this rules installer.
5. To add **optional helper servers**, install [Node.js](https://nodejs.org/), reopen Terminal and check `npx.cmd --version`. Preview `titan-install --targets antigravity --skip-bridge --dry-run`, then remove `--dry-run` to apply. This enables Playwright for browser operations, Context7 for library docs, Memory for project notes and Fetch for URLs. These entries can download and execute packages via npx on startup. Review the packages before enabling them. Existing entries are retained by default.
6. Restart the client. In clients that support them, use `/reload-skills` and `/hooks` to inspect the installation. Run a small trusted task in a disposable folder before using hooks on real projects. A workflow requiring an external critic or Fusion needs separate provider access and can incur charges.

| Commands | Purpose |
|---|---|
| `titan-install`, `titan-map` | Install integrations or map a repository |
| `titan-check`, `titan-mutate`, `titan-receipts` | Run checks, test whether a suite catches deliberate changes, record and validate evidence |
| `titan-adversary`, `titan-critic`, `titan-fusion` | Adversarial review and provider-backed verification |
| `titan-corpus`, `titan-run`, `titan-train` | Manage training examples, submit a cloud job or train with configured infrastructure |

Run `--help` on a command to inspect its options. Use `--no-cloud` with `titan-check` to disable its automatic cloud fallback. A successful check only covers what you actually ran.

## Linux quick start

From the extracted folder, run `python3 -B scripts/setup_orion.py check` and then `python3 -B scripts/setup_orion.py register`. The optional `plugin`, `bridge` and `studio` subcommands use the same flow as the Windows launcher. On Linux the default BetterGravity directory is `~/.config/BetterGravity`. Use `python3 -m venv .venv` and `.venv/bin/python -m pip install ".[dev]"` for the command-line tools.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Launcher closes or Python opens the Store | Open PowerShell in the extracted folder. Run `py -3 --version` and `py -3 -B scripts/setup_orion.py check`. Install a supported interpreter if neither launcher works. |
| Server unavailable after moving the folder | Re-run menu **2** from the final location. Inspect the absolute paths under **View raw config** and restart MCP. Check for duplicate global and workspace entries. |
| Invalid config or two configs found | Check the exact file the client opens. Use `--config` with that path and resolve malformed JSON, duplicate names or a conflicting remote entry. Do not paste private JSON into issue reports. |
| Plugin missing or mode changes do nothing | Check Developer mode and the plugin toggle. Verify `%APPDATA%\BetterGravity\plugins\titan-mode-switcher\plugin.json`, inspect BetterGravity's `runtime.log` locally and check `/mode` on port 50888. The plugin depends on the editor's interface. Use the MCP servers directly if the editor changes or uses an unsupported bridge origin. |
| Port already in use | Open the status URL first. Stop only the instance you started with **Ctrl+C**. A V9 Startup entry may already be running. |
| Job ID without an answer | Call `orion_job_status` on the same server with that ID. A restart discards pending jobs. For a small task set `background=false`. |
| No models or authorization errors | Check provider access, key source and saved routes. Never post a key. Model labels and advertised free tiers cannot guarantee quota. |
| `resource_limit` or missing cost | Inspect `usage` and the chosen limits. A dollar ceiling requires rates. Missing provider token counts prevent a complete cost calculation. |
| C++ fails to build or a DLL is missing | Check `Get-Command g++`, `Get-Command rustc` and the UCRT64 bin entry in the environment inherited by the editor. Verify the requested sanitizer runtime is available. |
| A verification command with pipes fails | Pass one trusted executable and its arguments. Put the steps in a reviewed script. Quote paths with spaces. |

## Upgrade and rollback

1. Before upgrading, close the editor and stop any running Studio or bridge instances. Make a private backup of `.gemini\config`, your `GEMINI.md` files, `.titan-verify` and any customized BetterGravity files. Keep old solver archives and old installations until you verify the new version.
2. Extract beside the old folder. Run **1 → 2** as separate launches, then **3** if using the plugin. Reinstall optional CLI tools into the new environment, update any corresponding user Path entry and check Startup shortcuts. If a legacy V9 bridge uses a Startup script, disable the old entry before starting a second bridge.
3. To roll back, stop the new services, disable the plugin and re-register MCP from the previous folder. Alternatively, remove only the `orion-intelligence`, `orion-redteam` and optional `extra-media` entries or restore the relevant backup after reviewing newer edits. Backups end in `.bak` and sit next to each replaced file.
4. For removal, use **Win+R → shell:startup** and remove only `orion-mode-bridge.vbs` if you enabled it. Restore any customized plugin and CSS files. Remove the marked `TITAN_UI_MODE_START` through `TITAN_UI_MODE_END` block from your Gemini rules if present. If you installed skills or hooks, restore their backups or remove only the Titan entries and their Path entry. Leave unrelated client settings and saved projects intact.
5. After confirming the editor starts normally, you can remove the extracted release folder and its virtual environment. Your provider files, job history and solver archives are separate. Do not include them in a bug report.

## MCP tool index

[Open the complete MCP reference](docs/MCP.md) for all 42 Intelligence tools, 3 Red-Team tools and the optional media tools. The reference lists each server's required inputs and accepted options. If a tool name appears in more than one server, keep calls and job IDs on the same server.

| Use case | Start with |
|---|---|
| Select a candidate and track spending | `adaptive_solve`, `compare_solutions`, `orion_usage` |
| Find a local repair or infer a formula | `repair_program`, `synthesize_program` |
| Generate independent answers | `challenge_cases`, `solve_constraints` |
| Ground an answer in supplied text | `research_evidence` |
| Inspect a repository or test a coordinated patch | `forge_index_repo`, `forge_apply_and_verify` |
| Compare solver generations | `evolve_init`, `evolve_step`, `evolve_status` |
| Review evidence or consult a configured panel | `epistemic_audit`, `deep_debate_audit`, `run_redteam` |


## Reasoning and cost controls

In 15.1, choose **Fable 5.2 → High or Max** for adaptive review, or pass `mode="intelligence"` to the solver. Use `efficiency="deep"` for up to four analysis calls on the hardest plans or when supplied sources disagree. Set `max_rounds` and `limits.max_requests` to cap work. Economy keeps its shorter path. Supplying sources defaults to local processing. Only set `local_only=false` if you want selected excerpts sent to configured providers.

- Two independent drafts can be followed by a targeted challenge and a synthesis. Orion checks differing values and polarity, citation errors, one-sided claims, and coverage of the question. A grounded draft can survive a weaker rewrite. Review signals flag items for inspection and never certify a factual answer.
- Code retries use the actual failing check. A repeated wrong output on the same input triggers a different representation. The solver samples up to four public examples and keeps blind cases out of prompts.
- Inspect `review`, `selected_proposal` (zero-based), `citations` and `usage` where present. Provider errors can leave a partial set of drafts. With zero permitted requests the solver uses local evidence when available.


Use `adaptive_solve` for a single resource budget across the solve. `efficiency` is a McCarthy option. Antigravity's native reasoning effort and other workflows have separate controls. Changing a profile leaves the configured models, route order and prices intact.

| Profile | Default provider attempts | Background context bytes | Code response ceiling per first attempt | Behavior |
|---|---:|---:|---:|---|
| `balanced` | 6 | 12,000 | 4,096 | Default. Test fast answers before requesting a second approach. Launch another approach after up to 300 ms on difficult code tasks. |
| `economy` | 3 | 6,000 | 2,048 | Try code candidates sequentially. Use one response for routine questions. Trim repetitive metadata. |
| `deep` | 12 | 24,000 | 6,144 | Launch eligible independent code proposals immediately. Retain longer explanations and audit details. |

Direct questions have smaller initial ceilings. A truncation can trigger one larger retry per attempted model, subject to limits. `max_rounds` bounds logical rounds. `usage.requests` counts attempts at the provider boundary, including retries and fallback attempts. A request already in flight can still be billed after an early return. Its usage is marked incomplete. Agreement alone never verifies an answer.

### Run a local search

The following `adaptive_solve` arguments compare two trusted drafts with zero provider calls. Initial screening uses public cases. The selected program must pass a full replay, any required harness or reference, and the final blind evaluation. Each independent Python stdin example has a separate working directory. The local worker pool runs up to four examples concurrently. Programs with a shared reference or harness retain their serial checks.

```json
{
  "task": "Return the integer successor",
  "kind": "code",
  "efficiency": "balanced",
  "local_only": true,
  "drafts": ["print(0)", "print(int(input()) + 1)"],
  "expected_outputs": {"-1":"0","3":"4"},
  "holdout_outputs": {"9":"10"},
  "limits": {"max_requests":0}
}
```

A `drafts` list accepts one to six trusted programs and defaults to local execution. Do not combine it with `draft_code` or `synthesis`. A model-backed Python solve with trusted examples can spend up to eight local variants on a generated draft before requesting another answer. Set `repair_budget=0` to disable that pass. Explicit `repair_budget` defaults to local execution. Set `local_only=false` only if provider access is intended.

### Understand the limits

| `limits` field | Enforcement |
|---|---|
| `max_requests` | Total attempted provider calls for this solve, including failures. Zero prevents dispatch. |
| `max_prompt_bytes` | Cumulative UTF-8 bytes of user and system message content sent across attempts. Excludes HTTP and JSON framing. |
| `max_output_tokens` | Sum of requested output ceilings, with no refunds. Remaining allowances below 128 cannot fund another attempt. |
| `max_context_bytes` | Selection budget for background text and named files. Separately supplied evidence, instructions, examples and diagnostics are subject to the full prompt limit. |
| `rates` | Optional map from exact `provider/model` IDs or `*` to `[input, output]` in USD per million tokens. No live rates are assumed. |
| `max_estimated_usd` | Optional planning ceiling requiring `rates`. Refuse unpriced requests. Estimate input using message bytes plus 64 tokens of framing and reserve the planned output allowance. Reconcile when complete usage counters arrive. |

The price projection cannot enforce the provider's invoice. Tokenization, provider-specific fees, cached input, reasoning charges and discounts may differ. `reported_cost_usd` uses the supplied rates and reported counts. It is null if any attempt lacks required usage or rate data. `projected_cost_usd` retains outstanding and unknown reservations where rates are available. `input_tokens` and `output_tokens` sum only observed counts. Check `usage_missing` before comparing totals.

Call `orion_usage` on the same Intelligence MCP process for aggregate counters over its last 128 completed adaptive solves. The summary retains no prompts, source or model IDs. `compact=true` shortens plan and attempt metadata while keeping the answer, selected code, evidence verdict and holdout. `run_redteam` also accepts `limits` and `efficiency`. Passing either returns JSON with `report` and `usage`. Legacy calls continue returning text. Budgets do not span separate MCP calls, the host model, Fusion, training or other tools.

### Optional reuse and evidence quality

For repeated model-generated program tasks with `expected_outputs`, opt into `reuse_verified=true`. The current process keeps up to 24 generated programs for ten minutes. A digest covers the task, public examples, original context, mode and public options. A hit replays the program with current checks. No prior holdout result is used to select an answer. The cache is off by default. Do not enable it for sensitive generated code or across unrelated users sharing a server.

McCarthy ranks background lines using task terms, constraints, structure and nearby code. File selection accepts up to 64 explicit local files and 2 MB of raw text in total. Supply smaller excerpts for larger files. A compressed prompt can omit important context. Use `context_selection` to inspect how much was retained. For local source analysis, `sources` produces exact excerpts and conflict flags. Model-backed analysis also flags unknown citations, unsupported numbers, possible negation changes and one-sided conflicts. These are heuristic checks.

Model-backed calls can include the task, attached excerpts, short **public** examples, draft code and public diagnostics. Use `local_only=true` for private McCarthy work. It controls this tool's provider dispatch. It does not isolate executed code or control the Antigravity host or separate external tools.

Run `python -B scripts/benchmark_orion_v12.py --profile balanced` to measure the scripted local fixture. Use `--profile economy --cache` for repeated tasks or `--profile v11 --root "/path/to/V11"` with a separate baseline. The fixture measures prompt bytes and requested output ceilings. It does not measure actual bills or judge real model quality.


## Local reasoning and search

The five additional tools run without model calls. Standard model-backed workflows retain the configured providers. Explicitly set `local_only=true` in `adaptive_solve` to disable all provider calls, including fallbacks. Supplying `challenge`, `sources` or `repair_budget` enables that setting by default. If you explicitly set `local_only=false`, task text, context, excerpts, generated programs and public failure data can reach your configured services. Local execution still requires trusted programs, test harnesses and toolchains.

| Tool | Purpose and limits |
|---|---|
| `repair_program` | Search up to 96 structural edits of a trusted Python stdin/stdout draft. Supply `draft_code` and either `expected_outputs` or a `challenge`. Output includes changed lines, the selected program and evidence. |
| `challenge_cases` | Compute exact expected outputs for `kind` plus an `inputs` list, or provide `kind`, `count` and `seed` to generate cases. C++20 and Rust must agree on the entire batch. |
| `synthesize_program` | Infer an integer formula from `expected_outputs` and emit runnable Python. One to four inputs per row and a single output, up to 64 examples per split. Optional `holdout_outputs` score the frozen expression. |
| `solve_constraints` | Maximize integer weights over at most 20 named Boolean options. Each clause is an OR. All clauses must hold. `!x` means x is off. Ties use the smallest bit mask in input order, first option at bit zero. |
| `research_evidence` | Rank exact lines from a supplied `sources` map for a `query`. Include `answer` to audit references. Source labels are plain data. The tool opens no files or URLs. |

### Repair, synthesis and evaluation

For example, pass this local request to `adaptive_solve`. The draft counts equal keys in what should be a strictly increasing subsequence.

```json
{
  "task": "Compute strict LIS length",
  "local_only": true,
  "draft_code": "import bisect\ninput()\nt=[]\nfor x in map(int,input().split()):\n i=bisect.bisect_right(t,x)\n t[i:i+1]=[x]\nprint(len(t))",
  "challenge": {"kind":"lis_length","seed":41,"count":8,"holdout_count":12},
  "repair_budget": 18
}
```

For a Python draft with trusted examples or an exact generator, `adaptive_solve` automatically tries up to 18 local variants before its normal fallback. Native challenges default to 24 variants for Python. Set `repair_budget=0` to skip edits. A line trace ranks locations by how often they occur on failing versus passing cases. The search tests up to three edits together, keeps distinct output patterns, and replays the entire public suite before replacing a draft. A failed or incomplete holdout keeps the overall verdict unverified. The holdout never guides a retry. Explicit holdouts replace generated ones. Use cases that are genuinely independent, and keep holdouts out of prompts and attached files.

For synthesis without a draft, use `synthesize_program` with the following arguments, or add `"synthesis": {}` to a matching `adaptive_solve` request with a task.

```json
{
  "expected_outputs": {"2 1":"1","4 9":"5","0 0":"0","-9 2":"11"},
  "holdout_outputs": {"20 -10":"30","-5 -7":"2"}
}
```

Synthesis enumerates formulas by expression size using inputs, constants -1 through 2, arithmetic, absolute value, min, max, GCD and bitwise operators. It merges observationally equivalent expressions on examples and unlabeled probes. If equally small hypotheses disagree, `disagreement` supplies a distinguishing input. A finite match does not prove the intended general rule. The default budget is 60,000 expressions and 30,000 distinct signatures. No caller text is executed as part of formula construction.

### Native contracts

Builds use `g++` or `clang++` with C++20 and `rustc` with the 2021 edition, in a private temporary directory on first use. Both must be on the MCP server's PATH. A missing compiler, timeout, malformed response or disagreement prevents a checked result. Generated public and holdout cases use separate deterministic streams. Each split is capped at 128 cases. All vertices and ranges start at zero. Values have magnitude at most 1,000,000,000.

| Kind | Input and output | Independent implementations |
|---|---|---|
| `lis_length` | n up to 256 and n values. Print the strict subsequence length. | Binary search on tails and quadratic DP |
| `knapsack01` | n up to 18, capacity up to 512, then n weight/value pairs. Weights 0 through 512. Print maximum value. | Descending DP and exhaustive subsets |
| `shortest_paths` | n up to 64, m up to 256, source, then m directed edges u v w with nonnegative weights. Print all distances on one line, -1 for unreachable. | Dijkstra and Bellman–Ford |
| `matching` | Left and right sizes up to 32, edge count up to 256, then endpoint pairs. Print maximum matching size. | Augmenting paths and unit-capacity max flow |
| `range_add_sum` | Initially zero, n and q up to 256. `0 l r x` adds x over [l,r). `1 l r` prints the sum on its own line. Require at least one query. | Dual Fenwick trees and direct simulation |

For constrained decisions, `solve_constraints` accepts `{"weights":{"fast":8,"exact":13,"cache":-2},"clauses":[["!fast","!exact"],["!exact","cache"]]}`. C++ propagates forced choices and prunes by an objective upper bound. Rust checks all assignments in Gray code order. Python independently checks the winning objective and returns the satisfied literals for each clause.

### Research and reproducibility

With `sources`, local analysis returns ranked excerpts with line numbers, hashes and potential conflicts. Retrieval uses BM25, query coverage, source diversity and an overlap penalty. With explicit provider access, conflicting sources can trigger independent analyses within `max_rounds`. The final selector penalizes invalid citation IDs, missing citations and unsupported numbers. These checks cannot establish semantic support. Analysis stays unverified.

Run `python -B scripts/benchmark_orion_v11.py --seed 813724 --public 8 --hidden 12 --budget 18` for a reproducible comparison of unchanged drafts, single edits and adaptive repairs. The ten handwritten fixtures include a working control and a greedy algorithm that needs a redesign. Both search arms have the same variant ceiling. The benchmark measures these repair tasks only. It does not measure the underlying models or a frontier leaderboard.

## Start a task

Call `adaptive_solve` with a task and an optional `kind` of `auto`, `analysis` or `code`. Simple questions use one panel request. For harder questions, independent proposals and a final comparison share a time and call budget. Analysis results carry `verified=false`. Supply `file_paths` and an optional `repo_path` to ground the work. The index adds nearby imports and callers and reports measured coverage when a coverage.py `coverage.json` is present. Sources and selected repository metadata can reach the configured providers. No automatic web search takes place.

This local example exercises the verifier without a model call. Pass the following arguments to `metacog_verify_sandbox`.

```json
{
  "language": "python",
  "code": "input()\nprint(sum(map(int,input().split())))",
  "fuzz": {"kind": "array_sum", "seed": 42, "count": 16}
}
```

For iterative repair, supply the code as `draft_code` to `adaptive_solve` with `kind="code"` and a task. McCarthy tests the draft first, returns counterexamples to the next attempt, switches designs on repeated failures and reports the SHA-256 of the selected artifact. When a new coding task has no oracle, the planner can ask an independent slot for small example inputs and outputs. Those examples remain advisory even when they pass. The planner learns only from externally checked strategy outcomes. A passing result describes only the checks that ran.

- Use `expected_outputs` to map exact stdin strings to trusted stdout, or supply a same-language `reference_code` with `diff_inputs`. Output checks ignore leading and trailing whitespace.
- Seeded generators accept `integer`, `int_array`, `points`, `array_sum` and `rectangle`. Arrays and points start with a count. The rectangle contract takes four unordered integer point pairs and returns 1 or 0. It cross-checks equal diagonals with perpendicular sides. The first three formats need an external oracle for correctness.
- `deep_debate_audit` accepts trusted cases. It replays model-suggested inputs on single-file programs and lets the judge order observed failures by ID. A proposed root cause remains a hypothesis. Without trusted cases, suggestions stay unverified.
- Generated TEX suites must reject a broken candidate before their results count. McCarthy runs each matrix cell in a separate directory with a reduced environment.
- Only run trusted programs, harnesses and evaluation commands. The verifier uses temporary working directories and timeouts. It does not provide OS-level isolation. Use a disposable restricted environment for untrusted code.

## Blind local comparisons

Hard tasks can launch independent strategies in parallel within the same call budget. When a coding task has a trusted check and at least three attempts, McCarthy can try two designs at once and reserve a repair call. A passing draft still short-circuits search.

Use *compare_solutions* to compare trusted programs or recorded answers without any provider calls. Supply a candidate, a mapping of hidden inputs to expected outputs and up to four named challengers. The following is a synthetic example.

```json
{
  "candidate": {"code": "print(int(input()) + 1)", "language": "python"},
  "holdout_outputs": {"2": "3", "-1": "0"},
  "challengers": {"previous": {"outputs": {"2": "3", "-1": "1"}}}
}
```

The result reports wins and losses from the candidate’s perspective, both-pass and both-fail ties, plus SHA-256 hashes of the inputs with expected answers and each submitted artifact. Recorded outputs must cover every case. A failed build or execution timeout makes the pair inconclusive. Use fresh cases for each evaluation. Labels are supplied by the caller and do not establish model provenance.

For *adaptive_solve*, add *holdout_outputs* and optional *challengers* alongside ordinary *expected_outputs*. Only ordinary cases guide repair. Hidden cases are checked once after selection, excluded from prompts and strategy updates. The overall verdict requires passing the search checks and the holdout. Keep private cases out of attached files and task text.

## Background requests and routing

The new native, synthesis and repair tools, `adaptive_solve`, `compare_solutions`, `evolve_step`, `tex_cross_eval`, `hyperion_solve`, `deep_debate_audit` and `run_redteam` panels of six or more slots return a job ID by default. Call `orion_job_status` on the **same MCP server** with that `job_id` until the state is `completed`, `failed` or `cancelled`. Set `cancel=true` to withdraw queued work. Results live in the server process, with bounded retention. Set `background=false` to use the synchronous interface. Restart existing MCP connections after upgrading.

Each request reuses the configured primary, active models, critics, routes and reserves. Multi-candidate jobs in auto mode use the commander pool when it can provide more independent slots than the scout pool. Explicit mode selections take precedence. `bandit_sync_routing` previews measured rankings without editing `mode_models.json`. A single panel has a 75-second ceiling and can finish after 35 seconds when 60% of slots have answered. Multi-stage jobs may take longer. The transport uses a shared HTTP pool when urllib3 is available.

## Comparing solver changes

Evolution, native harness, Forge and verification commands run as executable arguments. The runner expands file paths after parsing quotes. Put pipelines, redirection and other shell logic in a trusted script and pass its path to the runner.

Provide a trusted `eval_cmd` to `evolve_init`. Print one line such as `ORION_EVAL_JSON:{"valid":true,"score":17,"case_scores":{"101":5,"102":4,"103":8},"iterations":1234}`. Include numeric measurements such as `function_ms`, `cache_misses` or `throughput`, or use `profile_cmd` to capture profiler output. The next proposal sees these measurements and any large stack frames reported by the compiler.

- For lossless refactors, use `parity_cmd` with a fixed iteration count. Its stdout must be a nonempty deterministic fingerprint. Commands support `{bin}` and `{src}`.
- Promotion requires a valid higher aggregate, different artifact, identical seed IDs, and median gain above `min_median_gain`. Three or four pairs require unanimous improvement. Five or more use a one-sided sign test at 0.05 with ties counted against promotion. This is a screening rule. Confirm gains on unseen data using `holdout_eval_cmd`.
- Existing archives without per-seed data need an evaluator that returns `case_scores` to refresh the baseline. The AHC039 evaluator now does so. New runs can explicitly opt into aggregate-only comparison with `paired=false`. Do not reuse run IDs.

## Local verification

The VINCE V8 verification package is version 15.1.0. Its workflows are `/intelligence`, `/titan`, `/titan-max`, `/titan-gpu`, `/redteam`, `/mutate`, `/diff-audit`, `/heal` and `/ship`. After installation, use `/reload-skills` and inspect `/hooks` in a supporting client. The intelligence stop hook requires a Fusion receipt. The max and GPU modes require a critic receipt.

```bash
python -m pytest -q
python scripts/mcp_reference.py --check
python scripts/check_orion_services.py
python scripts/check_orion_mcp.py
titan-mutate --root . titan_verify/orion_routing.py --tests tests/test_orion_routing.py --count 25 --timeout 15
titan-check . --no-cloud
```
