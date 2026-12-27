@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
    echo Run Setup.cmd first.
    pause
    exit /b 1
)
start "Postcard" ".venv\Scripts\pythonw.exe" -X utf8 tools\practice.py
