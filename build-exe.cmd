@echo off
chcp 65001 >nul
rem Build release\mysql-codestyle.exe (single file to share). Requires a built web\dist (see README).
setlocal
set "ROOT=%~dp0"
set "PY=python"
if exist "%ROOT%.venv\Scripts\python.exe" set "PY=%ROOT%.venv\Scripts\python.exe"
"%PY%" "%ROOT%scripts\build_exe.py"
if errorlevel 1 pause
