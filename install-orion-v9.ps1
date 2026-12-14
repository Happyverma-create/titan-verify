$ErrorActionPreference = "Stop"
$Repo = $PSScriptRoot
$Py = (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
if (-not $Py) { throw "Python 3.10+ not found in PATH." }
$PyW = (Get-Command pythonw -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1); if (-not $PyW) { $PyW = $Py }

& (Join-Path $Repo "scripts\install-claude-code-plugin.ps1")

$Bridge = Join-Path $Repo "antigravity_ui\titan_mode_bridge.py"
$Startup = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup"
New-Item -ItemType Directory -Force -Path $Startup | Out-Null
Set-Content -Path (Join-Path $Startup "orion-mode-bridge.vbs") -Encoding ASCII -Value ('CreateObject("WScript.Shell").Run """' + $PyW + '"" -u ""' + $Bridge + '""", 0, False')
try { Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:50888/mode" -TimeoutSec 1 | Out-Null } catch {
  Start-Process -FilePath $PyW -ArgumentList "-u", "`"$Bridge`"" -WindowStyle Hidden
}

& $Py (Join-Path $Repo "scripts\register_mcp.py")

$TitanDir = Join-Path $env:USERPROFILE ".titan-verify"
New-Item -ItemType Directory -Force -Path $TitanDir | Out-Null
Set-Content -Path (Join-Path $TitanDir "repo_path.txt") -Encoding UTF8 -Value $Repo
$BinDir = Join-Path $env:LOCALAPPDATA "OrionV9"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
Copy-Item -Force (Join-Path $Repo "scripts\orion.cmd") (Join-Path $BinDir "orion.cmd")
$UP = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $UP) { $UP = "" }
if ($UP -notlike "*$BinDir*") { [Environment]::SetEnvironmentVariable("Path", ($UP.TrimEnd(";") + ";" + $BinDir).TrimStart(";"), "User") }

& (Join-Path $Repo "orion-gui.ps1")
Write-Host "[DONE] Orion V9 installed on Windows. Paste your compulsory Kaggle token in the browser and restart Antigravity."
