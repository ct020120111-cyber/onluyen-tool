@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" run.py %*
) else (
    where py >nul 2>&1
    if %errorlevel%==0 (
        py -3 run.py %*
    ) else (
        python run.py %*
    )
)

set "EXITCODE=%errorlevel%"
if not "%EXITCODE%"=="0" (
    echo.
    echo [ERROR] OnLuyen Tool stopped with exit code %EXITCODE%.
    pause
)
exit /b %EXITCODE%
