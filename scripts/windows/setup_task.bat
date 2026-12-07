@echo off
setlocal

set "SCRIPTS_DIR=%~dp0"
set "VBS_PATH=%SCRIPTS_DIR%run_silent.vbs"
set "BAT_PATH=%SCRIPTS_DIR%run_background.bat"

if not exist "%VBS_PATH%" exit /b 1
if not exist "%BAT_PATH%" exit /b 1

set "CMD_ACTION=wscript.exe \"%VBS_PATH%\" \"%BAT_PATH%\" --scheduler"
schtasks /Create /SC MINUTE /MO 1 /TN "HappyJollibee_Scheduler" /TR "%CMD_ACTION%" /F
if errorlevel 1 exit /b 1
call "%SCRIPTS_DIR%uninstall_task.bat" --legacy-only
exit /b %errorlevel%
