@echo off
chcp 65001 >nul
setlocal

REM ============================================================
REM  iTEST auto-answer · GUI build script
REM    output: dist\ITestGUI\  +  ITestGUI-<date>.zip
REM ============================================================

cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
set "TEMP=%~dp0.tmp"
set "TMP=%~dp0.tmp"
set "TMPDIR=%~dp0.tmp"
if not exist "%TEMP%" mkdir "%TEMP%"
set "PYTHONIOENCODING=utf-8"

if not exist "%PY%" (
  echo [x] .venv missing. Run install.bat first.
  pause
  exit /b 1
)

echo [*] building with PyInstaller ...
"%PY%" -m PyInstaller --noconfirm --clean build.spec
if errorlevel 1 (
  echo [x] build failed
  pause
  exit /b 1
)

echo [*] packing zip ...
"%PY%" tools\make_zip.py
if errorlevel 1 (
  echo [x] zip failed
  pause
  exit /b 1
)

echo.
echo [ok] done. See dist\
pause
