@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  where py >nul 2>&1
  if errorlevel 1 (
    python -m venv .venv
  ) else (
    py -3.11 -m venv .venv
  )
  if errorlevel 1 goto failed
)
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
.venv\Scripts\python.exe tools\runtime.py %* || goto failed
pause
exit /b 0
:failed
echo Setup did not finish. Use 64-bit Python 3.11 and check your connection, then retry.
pause
exit /b 1
