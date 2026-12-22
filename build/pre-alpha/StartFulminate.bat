@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist "%~dp0python\python.exe" (
  echo Bundled Python is missing. Extract the complete Fulminate WebServer ZIP again.
  pause
  exit /b 1
)
set "FULMINATE_APP_ROOT=%~dp0"
set "FULMINATE_RUNTIME_MODE=web"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH=%~dp0;%~dp0python\Lib\site-packages"
"%~dp0python\python.exe" -m Application.sidecar.runner
set "FULMINATE_EXIT_CODE=%ERRORLEVEL%"
if not "%FULMINATE_EXIT_CODE%"=="0" pause
exit /b %FULMINATE_EXIT_CODE%
