@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto fallback
py -3.10 -c "import sys" >nul 2>nul
if errorlevel 1 goto fallback
py -3.10 verify.py --install
set "RC=%ERRORLEVEL%"
goto finish
:fallback
python verify.py --install
set "RC=%ERRORLEVEL%"
:finish
echo Exit code: %RC%
echo Review the results folder for logs and screenshots.
pause
exit /b %RC%
