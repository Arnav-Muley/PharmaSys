@echo off
setlocal
title PharmaSys - Pharmacy Inventory and Insights
cd /d "%~dp0"

rem Use the prepared Arnav's Healthcare account when its configuration exists.
set "PHARMASYS_MODE=normal"
if exist ".env.arnav-demo" set "PHARMASYS_MODE=demo"
if /I "%~1"=="normal" set "PHARMASYS_MODE=normal"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\local_launcher.ps1" -Action Start -Mode %PHARMASYS_MODE%
if errorlevel 1 goto failed

echo.
echo PharmaSys is running at http://127.0.0.1:8765
echo Keep this window open while using the app.
echo Press Enter here to stop PharmaSys. Your saved records will be kept.
set /p "PHARMASYS_STOP="

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\local_launcher.ps1" -Action Stop
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo PharmaSys could not complete the operation. See the message above.
pause
exit /b 1
