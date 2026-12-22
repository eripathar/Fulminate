@echo off
setlocal
set /p "GSTR_INPUT=Input folder, ZIP, or XLSX: "
if not defined GSTR_INPUT exit /b 1
python "%~dp0generate_gstr2a_pdfs.py" "%GSTR_INPUT%"
set "GSTR_EXIT=%ERRORLEVEL%"
pause
exit /b %GSTR_EXIT%
