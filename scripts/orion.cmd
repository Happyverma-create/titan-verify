@echo off
set "REPO=%~dp0.."
if exist "%USERPROFILE%\.titan-verify\repo_path.txt" set /p REPO=<"%USERPROFILE%\.titan-verify\repo_path.txt"
if /i "%~1"=="status" (
  powershell -NoProfile -Command "try{$b=Invoke-RestMethod http://127.0.0.1:50888/mode -TimeoutSec 2;Write-Host ('Bridge: active ('+$b.label+')')}catch{Write-Host 'Bridge: stopped'};try{$s=Invoke-RestMethod http://127.0.0.1:50889/api/state -TimeoutSec 2;Write-Host ('Web GUI: running | Kaggle: '+($(if($s.system.kaggle_configured){'Ready'}else{'REQUIRED'})))}catch{Write-Host 'Web GUI: stopped'}"
  exit /b 0
)
if /i "%~1"=="redteam" (
  echo {"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"redteam_status","arguments":{}}}| python "%REPO%\antigravity_ui\orion_redteam_mcp.py" | python -c "import json,sys;print(json.load(sys.stdin)['result']['content'][0]['text'])"
  exit /b 0
)
if /i "%~1"=="stop" (
  powershell -NoProfile -Command "Get-CimInstance Win32_Process|Where-Object{$_.CommandLine -like '*orion_web_gui.py*'}|ForEach-Object{Stop-Process -Id $_.ProcessId -Force}"
  exit /b 0
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%REPO%\orion-gui.ps1"
