@echo off
setlocal EnableExtensions

rem Put this file and log_service.py next to the Minecraft server's run.bat.
set "LOG_SERVICE=%~dp0log_service.py"
set "LOG_SERVICE_HOST=0.0.0.0"
set "LOG_SERVICE_PORT=8123"

if not exist "%~dp0run.bat" (
    echo [ERROR] run.bat was not found in this directory.
    pause
    exit /b 1
)

if not exist "%LOG_SERVICE%" (
    echo [ERROR] log_service.py was not found:
    echo %LOG_SERVICE%
    echo Put log_service.py in the same directory as this bat file.
    pause
    exit /b 1
)

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] The default python command was not found in PATH.
    pause
    exit /b 1
)

echo [MC] Starting server. Logs will remain visible in this window.
echo [MC] Log service: http://%LOG_SERVICE_HOST%:%LOG_SERVICE_PORT%

rem log_service.py echoes every input line to this console.
call "%~dp0run.bat" %* 2>&1 | python -u "%LOG_SERVICE%" --host "%LOG_SERVICE_HOST%" --port "%LOG_SERVICE_PORT%"

set "EXIT_CODE=%ERRORLEVEL%"
echo [MC] Log service exited with code %EXIT_CODE%.
pause
exit /b %EXIT_CODE%
