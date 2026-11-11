@echo off
chcp 65001 >nul
rem Start the linter page locally: http://127.0.0.1:8080/
rem Requires a built web\dist (see README: "Сборка").
setlocal
set "ROOT=%~dp0"
set "NODE=node"
if exist "%ROOT%.tools\node-v22.12.0-win-x64\node.exe" set "NODE=%ROOT%.tools\node-v22.12.0-win-x64\node.exe"
if not exist "%ROOT%web\dist\index.html" (
  echo Папка web\dist не найдена. Соберите страницу по инструкции в README.md.
  exit /b 1
)
rem the browser is opened by the server itself, only after it is listening (--open)
"%NODE%" "%ROOT%web\scripts\serve.mjs" "%ROOT%web\dist" 8080 --open
if errorlevel 1 pause
