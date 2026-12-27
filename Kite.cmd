@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
    echo Run Setup.cmd before the first launch.
    pause
    exit /b 1
)
if /i "%~1"=="--mini" (
    start "Kite Mini" ".venv\Scripts\pythonw.exe" -X utf8 -m kite_live --mini
) else (
    start "Kite" ".venv\Scripts\pythonw.exe" -X utf8 -m kite_live
)
