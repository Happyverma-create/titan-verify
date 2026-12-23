@echo off
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -X utf8 -B "%~dp0scripts\setup_orion.py" %*
) else (
    call "%~dp0Orion.cmd" %*
)
exit /b %errorlevel%
