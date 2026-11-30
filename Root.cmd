@echo off
setlocal
title OpenVega
cd /d "%~dp0"

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0bin\openvega.ps1"
set "OPENVEGA_EXIT=%ERRORLEVEL%"
if "%OPENVEGA_EXIT%"=="0" exit /b 0

echo.
echo OpenVega stopped with an error.
pause
exit /b %OPENVEGA_EXIT%
