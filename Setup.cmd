@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    where py >nul 2>&1
    if errorlevel 1 (python -m venv .venv) else (py -3.11 -m venv .venv)
    if errorlevel 1 goto error
)
.venv\Scripts\python.exe -m ensurepip --upgrade || goto error
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto error
.venv\Scripts\python.exe tools\install.py %* || goto error
echo Ready. Start Kite.cmd
pause
exit /b 0
:error
echo Close Kite and retry with 64-bit Python 3.11 and an internet connection.
pause
exit /b 1
