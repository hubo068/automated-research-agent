@echo off
setlocal
title Automated Research Platform
cd /d "%~dp0" || (
    echo Could not open the Automated Research Platform folder.
    pause
    exit /b 1
)
python -B "%~dp0server.py" --open %*
if errorlevel 1 pause
