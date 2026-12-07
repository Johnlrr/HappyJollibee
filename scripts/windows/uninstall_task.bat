@echo off
setlocal enabledelayedexpansion

set "KEEP="
if /i "%~1"=="--legacy-only" set "KEEP=\HappyJollibee_Scheduler"
schtasks /query /fo CSV /nh >nul 2>nul
if errorlevel 1 exit /b 1
for /f "tokens=1 delims=," %%i in ('schtasks /query /fo CSV /nh 2^>nul') do (
    set "TASK_NAME=%%~i"
    if /i "!TASK_NAME:~0,15!"=="\HappyJollibee_" if /i not "!TASK_NAME!"=="!KEEP!" (
        schtasks /Delete /TN "!TASK_NAME!" /F >nul 2>nul
        if errorlevel 1 goto :failure
    )
)
exit /b 0

:failure
exit /b 1
