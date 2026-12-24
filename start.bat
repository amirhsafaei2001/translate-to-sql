@echo off
rem Installs on the first run, then starts Translate To SQL. See README.md.
setlocal
chcp 65001 >nul
set "PY="
for %%P in ("py -3" "python" "python3") do if not defined PY call :try %%P
if not defined PY goto missing
%PY% -X utf8 "%~dp0launch.py" %*
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" pause
exit /b %CODE%

:try
%~1 -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 set "PY=%~1"
exit /b 0

:missing
echo Python 3.12 or newer was not found. Install it from https://www.python.org/downloads/ and run this file again.
pause
exit /b 1
