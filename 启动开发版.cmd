@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Automated Research Platform - Development
cd /d "%~dp0" || goto :project_error
if not exist "%~dp0server.py" goto :project_error

set "ARP_DEV_PORT=8792"
set "ARP_DEV_DATA=%~dp0.research-data\dev"
set "ARP_DEV_PYTHON="
set "ARP_DEV_PY_ARGS="

if defined CONDA_PREFIX call :try_python "%CONDA_PREFIX%\python.exe"
if not defined ARP_DEV_PYTHON call :try_python "%USERPROFILE%\anaconda3\python.exe"
if not defined ARP_DEV_PYTHON (
    for /f "delims=" %%P in ('where.exe python.exe 2^>nul') do if not defined ARP_DEV_PYTHON call :try_python "%%P"
)
if not defined ARP_DEV_PYTHON (
    for /f "delims=" %%P in ('where.exe py.exe 2^>nul') do if not defined ARP_DEV_PYTHON call :try_python "%%P" -3
)
if not defined ARP_DEV_PYTHON goto :python_error

for %%P in ("%ARP_DEV_PYTHON%") do if exist "%%~dpPconda-meta\" set "PATH=%%~dpPLibrary\bin;%%~dpP;%PATH%"
echo Development port: %ARP_DEV_PORT%
echo Development data: "%ARP_DEV_DATA%"
echo Press Ctrl+C in this window to stop the development server.
echo.
"%ARP_DEV_PYTHON%" %ARP_DEV_PY_ARGS% -B "%~dp0server.py" --port %ARP_DEV_PORT% --data-dir "%ARP_DEV_DATA%" --remember-secrets --open
set "ARP_DEV_EXIT=%ERRORLEVEL%"
if "%ARP_DEV_EXIT%"=="0" exit /b 0

echo.
echo The development server exited with code %ARP_DEV_EXIT%.
echo If port %ARP_DEV_PORT% is busy, inspect the program using it.
echo To reload a running development copy, press Ctrl+C in its own window,
echo then launch this script again. The stable server can remain running.
pause
exit /b %ARP_DEV_EXIT%

:try_python
if not exist "%~1" exit /b 0
if /i "%~dp1"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" exit /b 0
"%~1" %2 -B -c "import sys; raise SystemExit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 exit /b 0
set "ARP_DEV_PYTHON=%~1"
set "ARP_DEV_PY_ARGS=%~2"
exit /b 0

:project_error
echo Could not find server.py next to this script.
echo Place this launcher in the Automated Research Platform project folder.
pause
exit /b 1

:python_error
echo Python 3.10 or newer is required.
echo Activate your Anaconda environment, or add your Python installation to PATH.
pause
exit /b 1
