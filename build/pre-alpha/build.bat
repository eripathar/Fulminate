@echo off
setlocal
cd /d "%~dp0\..\.."
powershell -ExecutionPolicy Bypass -File ".\build\pre-alpha\build.ps1" %*
set "build_exit_code=%errorlevel%"
if not "%build_exit_code%"=="0" (
    echo.
    echo Build failed with exit code %build_exit_code%.
)
pause
endlocal & exit /b %build_exit_code%
