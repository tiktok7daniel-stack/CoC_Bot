@echo off
setlocal
cd /d "%~dp0"

set "PY_CMD="
set "PY_ARG="

if defined OBSIDIAN_PYTHON if exist "%OBSIDIAN_PYTHON%" call :try_py "%OBSIDIAN_PYTHON%"
if not defined PY_CMD if exist "%~dp0.venv-obsidian\Scripts\python.exe" call :try_py "%~dp0.venv-obsidian\Scripts\python.exe"
if not defined PY_CMD if exist "%~dp0..\.venv-obsidian\Scripts\python.exe" call :try_py "%~dp0..\.venv-obsidian\Scripts\python.exe"
if not defined PY_CMD if exist "%~dp0..\..\.venv-obsidian\Scripts\python.exe" call :try_py "%~dp0..\..\.venv-obsidian\Scripts\python.exe"
if not defined PY_CMD if exist "%~dp0.venv\Scripts\python.exe" call :try_py "%~dp0.venv\Scripts\python.exe"
if not defined PY_CMD if exist "%~dp0..\.venv\Scripts\python.exe" call :try_py "%~dp0..\.venv\Scripts\python.exe"
if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" call :try_py "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" call :try_py "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" call :try_py "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" call :try_py "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if not defined PY_CMD (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        if not defined PY_CMD call :try_py "%%~fP"
    )
)
if not defined PY_CMD call :try_py_launcher

if not defined PY_CMD (
    echo Clash Farmer Obsidian could not find a Python environment with PySide6 installed. 1>&2
    echo Install dependencies with: python -m pip install -r obsidian_native_08\requirements.txt 1>&2
    exit /b 2
)

if defined PY_ARG (
    "%PY_CMD%" %PY_ARG% "%~dp0standalone_launcher.py" %*
) else (
    "%PY_CMD%" "%~dp0standalone_launcher.py" %*
)
exit /b %ERRORLEVEL%

:try_py
if "%~1"=="" exit /b 1
"%~1" -c "import PySide6.QtQml, PySide6.QtQuick" >nul 2>&1
if %ERRORLEVEL%==0 set "PY_CMD=%~1"
exit /b 0

:try_py_launcher
py -3 -c "import PySide6.QtQml, PySide6.QtQuick" >nul 2>&1
if %ERRORLEVEL%==0 (
    set "PY_CMD=py"
    set "PY_ARG=-3"
)
exit /b 0
