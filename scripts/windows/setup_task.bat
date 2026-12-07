@echo off
setlocal enabledelayedexpansion

echo ====================================================================
echo    CAI DAT TU DONG CHAY NGAM HappyJollibee (WINDOWS - TASK SCHEDULER)
echo ====================================================================
echo.

set "SCRIPTS_DIR=%~dp0"
if "%SCRIPTS_DIR:~-1%"=="\" set "SCRIPTS_DIR=%SCRIPTS_DIR:~0,-1%"

cd /d "%SCRIPTS_DIR%\..\.."
set "PROJECT_ROOT=%CD%"

if not exist "%PROJECT_ROOT%\logs" mkdir "%PROJECT_ROOT%\logs"

set "VBS_PATH=%SCRIPTS_DIR%\run_silent.vbs"
set "BAT_PATH=%SCRIPTS_DIR%\run_background.bat"

if not exist "%VBS_PATH%" (
    echo [LOI] Khong tim thay file: %VBS_PATH%
    exit /b 1
)

if not exist "%BAT_PATH%" (
    echo [LOI] Khong tim thay file: %BAT_PATH%
    exit /b 1
)

set "ACCOUNT=%~1"
if "%ACCOUNT%"=="" set "ACCOUNT=Account 1"
set "MAX_PC=%~2"
if "%MAX_PC%"=="" set "MAX_PC=15"
set "MAX_MOB=%~3"
if "%MAX_MOB%"=="" set "MAX_MOB=10"
set "JITTER=%~4"
if "%JITTER%"=="" set "JITTER=300"
set "SCHEDULES=%~5"
if "%SCHEDULES%"=="" set "SCHEDULES=08:30, 20:30"

echo Tai khoan: %ACCOUNT%
echo Chi tieu: PC %MAX_PC% ^| Mobile %MAX_MOB% ^| Jitter %JITTER%s
echo Khung gio: %SCHEDULES%
echo.

set "CMD_ACTION=wscript.exe \"%VBS_PATH%\" \"%BAT_PATH%\" \"%ACCOUNT%\" %MAX_PC% %MAX_MOB% %JITTER%"

:: Xoa cac tac vu cu neu co
schtasks /Delete /TN "HappyJollibee_Morning" /F >nul 2>nul
schtasks /Delete /TN "HappyJollibee_Evening" /F >nul 2>nul

:: Dang ky tac vu cho tung moc thoi gian
for %%T in (%SCHEDULES:,= %) do (
    set "TIME_VAL=%%~T"
    set "TASK_NAME=HappyJollibee_!TIME_VAL::=!"
    echo [*] Dang dang ky tac vu !TASK_NAME! luc !TIME_VAL! hang ngay...
    schtasks /Create /SC DAILY /TN "!TASK_NAME!" /TR "%CMD_ACTION%" /ST !TIME_VAL! /F >nul 2>nul
    if errorlevel 1 (
        echo [LOI] Khong the tao tac vu !TASK_NAME! luc !TIME_VAL!. 1>&2
        goto :schedule_error
    )
    echo [OK] Da len lich !TASK_NAME! luc !TIME_VAL!.
)

echo.
echo ====================================================================
echo [THANH CONG] Hoan tat cai dat chay ngam tren Windows!
echo - Tai khoan phu trach: %ACCOUNT%
echo - Khung gio chay: %SCHEDULES% (Khong hien cua so den)
echo - Ket qua se duoc tu dong gui thong bao qua Telegram Bot cua ban.
echo - Xem lich trinh bat cu luc nao tai ung dung "Task Scheduler" cua Windows.
echo ====================================================================
echo.
exit /b 0

:schedule_error
exit /b 1
