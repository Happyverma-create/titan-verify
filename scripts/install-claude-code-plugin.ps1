$ErrorActionPreference = "Stop"
$Launcher = Join-Path (Split-Path -Parent $PSScriptRoot) "Orion.cmd"
& $Launcher plugin
if ($LASTEXITCODE -ne 0) { throw "Plugin installation failed. See the error above." }
Write-Host "[OK] Restart Antigravity to load the BetterGravity plugin."
