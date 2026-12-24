@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo 请安装 Python 3 并将 python 添加到 PATH。
  pause
  exit /b 1
)
python -X utf8 scripts\flash.py
set "result=%ERRORLEVEL%"
pause
exit /b %result%
