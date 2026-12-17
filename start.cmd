@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
py -3.12 -V >nul 2>nul
if not errorlevel 1 (
  py -3.12 start.py %*
  goto end
)
py -3.11 -V >nul 2>nul
if not errorlevel 1 (
  py -3.11 start.py %*
  goto end
)
python start.py %*
:end
if errorlevel 1 pause
