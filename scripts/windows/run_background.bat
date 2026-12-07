@echo off
setlocal enabledelayedexpansion

:: Chuyển đến thư mục gốc của dự án (2 cấp thư mục trên)
cd /d "%~dp0..\.."

:: Đảm bảo có thư mục logs
if not exist "logs" mkdir "logs"

:: Xác định file Python phù hợp
set "PYTHON_BIN="
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_BIN=.venv\Scripts\python.exe"
) else (
    where python >nul 2>nul
    if !errorlevel! equ 0 (
        set "PYTHON_BIN=python"
    ) else (
        where py >nul 2>nul
        if !errorlevel! equ 0 (
            set "PYTHON_BIN=py"
        )
    )
)

if "%PYTHON_BIN%"=="" (
    echo [%date% %time%] [ERROR] Khong tim thay Python! Vui long cai dat Python 3.10+ >> logs\runner.log
    exit /b 1
)

if /i "%~1"=="--scheduler" goto :scheduler

:: Mặc định chạy Account 1 trên Windows, 15 lượt PC, 10 lượt Mobile, jitter 300s
set "PROFILE=Account 1"
set "MAX_PC=15"
set "MAX_MOB=10"
set "JITTER=300"

if not "%~1"=="" set "PROFILE=%~1"
if not "%~2"=="" set "MAX_PC=%~2"
if not "%~3"=="" set "MAX_MOB=%~3"
if not "%~4"=="" set "JITTER=%~4"

echo [%date% %time%] Khoi chay background runner cho '%PROFILE%' tren Windows... >> logs\runner.log
"%PYTHON_BIN%" cli_runner.py --profile "%PROFILE%" --max-pc "%MAX_PC%" --max-mobile "%MAX_MOB%" --jitter "%JITTER%" >> logs\runner.log 2>&1

exit /b %errorlevel%

:scheduler
"%PYTHON_BIN%" schedule_runner.py >> logs\runner.log 2>&1
exit /b %errorlevel%
