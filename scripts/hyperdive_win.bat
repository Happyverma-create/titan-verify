@echo off
set "PYTHONUTF8=1"
"%~dp0..\.venv\Scripts\python.exe" "%~dp0..\hyperdive_cu\hyperdive_gui.py" %*
if errorlevel 1 pause
