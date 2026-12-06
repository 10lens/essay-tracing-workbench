@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONUTF8=1"

where py >nul 2>&1
if not errorlevel 1 goto use_py
where python >nul 2>&1
if not errorlevel 1 goto use_python
echo Python 3 was not found. Install Python 3.11 or newer first.
pause
exit /b 1

:use_py
set "PY=py -3"
goto check_python

:use_python
set "PY=python"

:check_python
echo Checking Python 3.11+ runtime...
%PY% -c "import sys, encodings; print(sys.version); sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 goto fail

echo Checking required packages...
%PY% -c "import fitz, PIL" >nul 2>&1
if not errorlevel 1 goto run_app

echo Installing packages from the official PyPI index...
%PY% -m pip install --user --disable-pip-version-check --index-url https://pypi.org/simple -r requirements.txt
if not errorlevel 1 goto run_app

echo Official PyPI failed. Trying Aliyun mirror...
%PY% -m pip install --user --disable-pip-version-check --index-url https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt
if not errorlevel 1 goto run_app

echo Dependency installation failed. Check network access and review the errors above.
goto fail

:run_app
echo Starting Essay Tracing Workbench...
%PY% app.py
if errorlevel 1 goto fail
exit /b 0

:fail
echo.
echo Startup failed. Copy the error text above for troubleshooting.
pause
exit /b 1
