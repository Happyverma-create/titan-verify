$ErrorActionPreference = "Stop"
$Pkg = Join-Path (Split-Path -Parent $PSScriptRoot) "plugins\claude-code-ui"
foreach ($Base in @((Join-Path $env:APPDATA "BetterGravity"), (Join-Path $env:USERPROFILE ".config\BetterGravity"))) {
  New-Item -ItemType Directory -Force -Path (Join-Path $Base "plugins"), (Join-Path $Base "themes") | Out-Null
  if (Test-Path (Join-Path $Pkg "plugins")) {
    Get-ChildItem (Join-Path $Pkg "plugins") -Directory | ForEach-Object {
      $Dst = Join-Path $Base "plugins\$($_.Name)"
      if (Test-Path $Dst) { Remove-Item -Recurse -Force $Dst }
      Copy-Item -Recurse -Force $_.FullName $Dst
    }
  }
  if (Test-Path (Join-Path $Pkg "themes")) {
    Copy-Item -Force (Join-Path $Pkg "themes\*.css") (Join-Path $Base "themes") -ErrorAction SilentlyContinue
  }
}
Write-Host "[OK] Claude Code UI plugin installed for Windows. Restart Antigravity."
