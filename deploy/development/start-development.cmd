@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Research Platform Development
set "ERRORLEVEL="
set "DEV_BOOT_RESULT=1"
set "DEV_BOOT_PAUSE=1"
if "%RESEARCH_DEVELOPMENT_NONINTERACTIVE%"=="1" set "DEV_BOOT_PAUSE=0"
echo ==========================================================
echo Research Platform - Development Edition
echo Default address: http://127.0.0.1:8792
echo ==========================================================
:scan
if "%~1"=="" goto :load
if /i "%~1"=="--no-open" set "DEV_BOOT_PAUSE=0"
shift /1
goto :scan
:load
pushd "%~dp0"
if errorlevel 1 goto :directory_error
if not exist "runtime\python.exe" goto :layout_error
if not exist "development_launcher.py" goto :layout_error
if not exist "server.py" goto :layout_error
"runtime\python.exe" -B -X utf8 "development_launcher.py" %*
set "DEV_BOOT_RESULT=%ERRORLEVEL%"
goto :finish
:layout_error
echo ERROR: The embedded Python or development source files are missing.
echo Extract the complete Windows x64 development ZIP and launch it from that folder.
goto :finish
:directory_error
echo ERROR: The development folder could not be opened.
goto :done
:finish
popd
:done
if "%DEV_BOOT_RESULT%"=="0" exit /b 0
echo Development launcher exited with code %DEV_BOOT_RESULT%.
if "%DEV_BOOT_PAUSE%"=="1" pause
exit /b %DEV_BOOT_RESULT%
