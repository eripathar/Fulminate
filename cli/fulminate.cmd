@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not exist "%~dp0python\python.exe" (
    >&2 echo Bundled Python is missing. Extract the complete Fulminate ZIP again.
    exit /b 1
)
"%~dp0python\python.exe" -I -B -c "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_module('cli', run_name='__main__', alter_sys=True)" "%~dp0." %*
exit /b %ERRORLEVEL%
