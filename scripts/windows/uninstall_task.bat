@echo off
setlocal enabledelayedexpansion

echo ====================================================================
echo       HUY DANG KY TU DONG CHAY NGAM HappyJollibee (WINDOWS)
echo ====================================================================
echo.

for /f "tokens=1 delims=," %%i in ('schtasks /query /fo CSV /nh 2^>nul') do (
    set "TASK_NAME=%%~i"
    if /i "!TASK_NAME:~0,15!"=="\HappyJollibee_" (
        schtasks /Delete /TN "!TASK_NAME!" /F >nul 2>nul
        if errorlevel 1 exit /b 1
    )
)

echo [OK] Da go bo cac tac vu HappyJollibee khoi Windows Task Scheduler.
echo.
exit /b 0
