@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
  echo Please run Setup.cmd first.
  pause
  exit /b 1
)
start "Kite Live" ".venv\Scripts\pythonw.exe" -X utf8 -m kite
