@echo off
setlocal
title Stop ADB Server

set "ADB=%~dp0bin\.runtime\platform-tools\adb.exe"
if exist "%ADB%" goto stop

where adb.exe >nul 2>&1
if errorlevel 1 goto missing
set "ADB=adb.exe"

:stop
"%ADB%" kill-server >nul 2>&1
if errorlevel 1 (
    echo ADB could not be stopped.
) else (
    echo ADB server stopped.
)
pause
exit /b

:missing
echo ADB was not found. No server was stopped.
pause
