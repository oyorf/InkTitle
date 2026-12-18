@echo off
setlocal DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
set "mode="
if /i "%~1"=="--check" set "mode=--check"
py -3 -I -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if not errorlevel 1 (
    py -3 -I -B -X utf8 "%~dp0install_windows.py" --launcher "py -3" %mode%
    goto finished
)
python -I -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>&1
if errorlevel 1 (
    echo Install Python 3.9 or newer from python.org with the Python launcher or PATH enabled.
    pause
    exit /b 1
)
python -I -B -X utf8 "%~dp0install_windows.py" %mode%
:finished
set "result=%errorlevel%"
if not "%result%"=="0" echo InkTitle did not complete. Check Python and the native Codex CLI.
pause
exit /b %result%
