@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
    echo Run Setup.cmd before the first launch.
    pause
    exit /b 1
)
start "Kite" ".venv\Scripts\pythonw.exe" -X utf8 -m kite_live
