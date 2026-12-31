@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
where python.exe >nul 2>nul || (echo 请安装 Python 3.11 或更新版本。 & exit /b 1)
where node.exe >nul 2>nul || (echo 请安装 Node.js 22 或更新版本。 & exit /b 1)
if /i "%~1"=="--tk" goto tk
if /i "%~1"=="--smoke" goto smoke
where pythonw.exe >nul 2>nul || goto console
start "" pythonw.exe -X utf8 -B "desktop.py"
exit /b %errorlevel%
:console
python.exe -X utf8 -B desktop.py
exit /b %errorlevel%
:tk
python.exe -X utf8 -B -m src.app %*
exit /b %errorlevel%
:smoke
python.exe -X utf8 -B desktop.py --smoke
exit /b %errorlevel%
