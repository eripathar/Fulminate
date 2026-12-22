@echo off
setlocal EnableExtensions
cd /d "%~dp0..\.."
set "FULMINATE_RECOVERY_ROOT=%CD%"
set "FULMINATE_RECOVERY_PYTHON="
if exist "%FULMINATE_RECOVERY_ROOT%\python\python.exe" set "FULMINATE_RECOVERY_PYTHON=%FULMINATE_RECOVERY_ROOT%\python\python.exe"
if not defined FULMINATE_RECOVERY_PYTHON if exist "%FULMINATE_RECOVERY_ROOT%\.git" if exist "%FULMINATE_RECOVERY_ROOT%\.venv\Scripts\python.exe" set "FULMINATE_RECOVERY_PYTHON=%FULMINATE_RECOVERY_ROOT%\.venv\Scripts\python.exe"
if not defined FULMINATE_RECOVERY_PYTHON if exist "%FULMINATE_RECOVERY_ROOT%\.git" if exist "%FULMINATE_RECOVERY_ROOT%\node_modules\.fulminate-setup\venv\Scripts\python.exe" set "FULMINATE_RECOVERY_PYTHON=%FULMINATE_RECOVERY_ROOT%\node_modules\.fulminate-setup\venv\Scripts\python.exe"
if not defined FULMINATE_RECOVERY_PYTHON (
  echo Python was not found. In a packaged build, extract the complete package again.
  echo In a source checkout, run StartFulminate.bat to prepare Python first.
  pause
  exit /b 1
)
set "FULMINATE_APP_ROOT=%FULMINATE_RECOVERY_ROOT%"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH=%FULMINATE_RECOVERY_ROOT%;%FULMINATE_RECOVERY_ROOT%\python\Lib\site-packages"
"%FULMINATE_RECOVERY_PYTHON%" -m Application.security.authentication.recovery
pause
