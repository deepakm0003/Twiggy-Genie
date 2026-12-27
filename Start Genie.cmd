@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
python start_local.py
if errorlevel 1 pause
