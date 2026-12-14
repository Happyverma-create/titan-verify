$ErrorActionPreference = "Stop"
$Url = "http://127.0.0.1:50889"
$Gui = Join-Path $PSScriptRoot "antigravity_ui\orion_web_gui.py"
$Py = (Get-Command pythonw -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
if (-not $Py) { $Py = (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1) }
if (-not $Py) { throw "Install Python 3.10+ (with Add to PATH) first." }
try { Invoke-WebRequest -UseBasicParsing "$Url/api/state" -TimeoutSec 1 | Out-Null } catch {
  Start-Process -FilePath $Py -ArgumentList "-u", "`"$Gui`"" -WindowStyle Hidden
  for ($i=0; $i -lt 20; $i++) { Start-Sleep -Milliseconds 300; try { Invoke-WebRequest -UseBasicParsing "$Url/api/state" -TimeoutSec 1 | Out-Null; break } catch {} }
}
Start-Process $Url
Write-Host "[OK] Orion V9 Setup Studio running at $Url"
