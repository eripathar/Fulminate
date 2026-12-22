@echo off
setlocal EnableExtensions
cd /d "%~dp0"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0runtime-setup\runtime-setup.ps1" -OutputMode Text
set "FULMINATE_EXIT_CODE=%ERRORLEVEL%"
if not "%FULMINATE_EXIT_CODE%"=="0" (
  pause
  exit /b %FULMINATE_EXIT_CODE%
)
set "FULMINATE_APP_ROOT=%~dp0"
set "FULMINATE_RUNTIME_MODE=web"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH=%~dp0;%~dp0python\Lib\site-packages"
"%~dp0python\python.exe" -m Application.sidecar.runner
set "FULMINATE_EXIT_CODE=%ERRORLEVEL%"
if not "%FULMINATE_EXIT_CODE%"=="0" pause
exit /b %FULMINATE_EXIT_CODE%
