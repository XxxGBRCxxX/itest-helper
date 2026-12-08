@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================
echo   iTEST Studio 2.0  -  自动装运行环境
echo ============================================
echo.

if not exist "ItestStudio.exe" (
  echo [ERROR] 找不到 ItestStudio.exe，请在发布目录里运行这个脚本。
  pause
  exit /b 1
)

ItestStudio.exe --setup
if errorlevel 1 (
  echo.
  echo [ERROR] 没装成功，看上面的原因。也可以手动装 Python 3.10+ 后再跑一次本脚本。
  pause
  exit /b 1
)

echo.
echo 完成。双击 ItestStudio.exe 或 启动.bat 即可（以后启动会自动检查，不用再跑这个脚本）。
pause
exit /b 0
