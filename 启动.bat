@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "backend\.venv\Scripts\python.exe" goto :run
echo 第一次运行需要先装依赖，正在调用 install.bat ...
call install.bat
:run
start "" "%~dp0ItestStudio.exe"
