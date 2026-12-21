@echo off
cd /d "%~dp0"
if not exist "web\dist\index.html" (
  pushd web
  call npm.cmd ci --no-audit --no-fund
  if errorlevel 1 goto failed
  call npm.cmd run build
  if errorlevel 1 goto failed
  popd
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\web.ps1"
if errorlevel 1 goto failed
exit /b 0
:failed
pause
exit /b 1
