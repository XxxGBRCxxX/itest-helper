@echo off
chcp 65001 >nul
setlocal

REM ============================================================
REM  iTEST auto-answer · GUI   (install & run from source)
REM ============================================================

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [*] creating venv ...
  python -m venv .venv
  if errorlevel 1 (
    echo [x] python not found. Install Python 3.10+ first ^(check "Add to PATH"^).
    pause
    exit /b 1
  )
)

set "PY=%~dp0.venv\Scripts\python.exe"

echo [*] upgrading pip ...
"%PY%" -m pip install --upgrade "pip==25.2" -i https://mirrors.aliyun.com/pypi/simple

echo [*] installing requirements ...
"%PY%" -m pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple
if errorlevel 1 (
  echo [x] install failed
  pause
  exit /b 1
)

echo.
echo [ok] installed. Run start.bat
pause
