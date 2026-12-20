@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "ORION_PY="
python -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>&1 && set "ORION_PY=python"
if defined ORION_PY goto run
py -3 -c "import sys;sys.exit(sys.version_info < (3,10))" >nul 2>&1 && set "ORION_PY=py -3"
if defined ORION_PY goto run
echo Python 3.10 or later was not found. See README.md for Windows setup.
set "RESULT=1"
goto finish
:run
%ORION_PY% -B "scripts\setup_orion.py" %*
set "RESULT=%ERRORLEVEL%"
:finish
popd
if "%~1"=="" pause
exit /b %RESULT%
