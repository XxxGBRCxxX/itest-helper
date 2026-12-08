@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================
echo   iTEST Studio 2.0  -  install backend
echo ============================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
  set "PY=py -3"
) else (
  where python >nul 2>nul
  if %errorlevel%==0 (
    set "PY=python"
  ) else (
    echo [ERROR] Python 3.10+ not found in PATH.
    echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
    pause
    exit /b 1
  )
)

if exist "backend\.venv\Scripts\python.exe" (
  echo [1/2] venv already exists, skip creating.
) else (
  echo [1/2] creating venv at backend\.venv ...
  %PY% -m venv backend\.venv
  if errorlevel 1 goto :fail
)

echo [2/2] installing dependencies (aliyun mirror) ...
backend\.venv\Scripts\python.exe -m pip install --upgrade "pip==25.2" -i https://mirrors.aliyun.com/pypi/simple
backend\.venv\Scripts\python.exe -m pip install --no-cache-dir -r backend\requirements.txt -i https://mirrors.aliyun.com/pypi/simple
if errorlevel 1 goto :fail

echo.
echo Done. Double click "启动.bat" or ItestStudio.exe to start.
pause
exit /b 0

:fail
echo.
echo [ERROR] installation failed. Scroll up for the reason.
pause
exit /b 1
