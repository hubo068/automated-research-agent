@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Research Platform Integration Update
set "ERRORLEVEL="
set "PYTHONUTF8=1"
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYLAUNCHER_ALWAYS_INSTALL="
set "ARP_BOOT_EXIT=1"
set "ARP_BOOT_PAUSE=1"
set "ARP_BOOT_PUSHED="
set "ARP_BOOT_PYTHON="
set "ARP_BOOT_PYARGS="
set "ARP_BOOT_ORIGIN="
set "ARP_BOOT_INCOMPLETE="
set "ARP_BOOT_LOGDIR=%TEMP%"
if not defined ARP_BOOT_LOGDIR set "ARP_BOOT_LOGDIR=%TMP%"
if not defined ARP_BOOT_LOGDIR set "ARP_BOOT_LOGDIR=%SystemRoot%\Temp"
set "RESEARCH_INTEGRATION_LOG=%ARP_BOOT_LOGDIR%\research-platform-update.log"

echo ==========================================================
echo Research Platform - Integration Update
echo Starting the Windows launcher...
echo Diagnostic log: "%RESEARCH_INTEGRATION_LOG%"
echo ==========================================================
call :log Update launcher started.
if "%RESEARCH_INTEGRATION_NONINTERACTIVE%"=="1" set "ARP_BOOT_PAUSE=0"

:parse_args
if "%~1"=="" goto :folder
if /i "%~1"=="--no-open" set "ARP_BOOT_PAUSE=0"
shift /1
goto :parse_args

:folder
pushd "%~dp0"
if errorlevel 1 goto :folder_error
set "ARP_BOOT_PUSHED=1"

call :check_file release.json
call :check_file payload\server.py
call :check_file integration_installer.py
if defined ARP_BOOT_INCOMPLETE goto :layout_error
call :log Release package layout verified.

if exist "payload\runtime\python.exe" (
    echo Checking the bundled portable Python...
    call :try_archive_portable
) else (
    call :log No bundled portable runtime was found. Checking local Python.
)
if not defined ARP_BOOT_PYTHON echo Checking for a working local Python 3.10 or newer...
if defined CONDA_PREFIX if not defined ARP_BOOT_PYTHON (
    set "ARP_BOOT_CANDIDATE=%CONDA_PREFIX%\python.exe"
    set "ARP_BOOT_CANDIDATE_ARGS="
    set "ARP_BOOT_CANDIDATE_SOURCE=active Conda environment"
    call :try_python
)

if not defined ARP_BOOT_PYTHON (
    for /f "delims=" %%P in ('where.exe $PATH:python.exe 2^>nul') do if not defined ARP_BOOT_PYTHON (
        set "ARP_BOOT_CANDIDATE=%%P"
        set "ARP_BOOT_CANDIDATE_ARGS="
        set "ARP_BOOT_CANDIDATE_SOURCE=PATH python"
        call :try_python
    )
)

if not defined ARP_BOOT_PYTHON (
    for /f "delims=" %%P in ('where.exe $PATH:py.exe 2^>nul') do if not defined ARP_BOOT_PYTHON (
        set "ARP_BOOT_CANDIDATE=%%P"
        set "ARP_BOOT_CANDIDATE_ARGS=-3"
        set "ARP_BOOT_CANDIDATE_SOURCE=PATH py launcher"
        call :try_python
    )
)

if not defined ARP_BOOT_PYTHON (
    for %%P in (
        "%USERPROFILE%\anaconda3\python.exe"
        "%USERPROFILE%\miniconda3\python.exe"
        "%USERPROFILE%\miniforge3\python.exe"
        "%LOCALAPPDATA%\anaconda3\python.exe"
        "%LOCALAPPDATA%\miniconda3\python.exe"
        "%ProgramData%\anaconda3\python.exe"
        "%ProgramData%\miniconda3\python.exe"
        "%ProgramData%\miniforge3\python.exe"
    ) do if not defined ARP_BOOT_PYTHON (
        set "ARP_BOOT_CANDIDATE=%%~P"
        set "ARP_BOOT_CANDIDATE_ARGS="
        set "ARP_BOOT_CANDIDATE_SOURCE=known Python installation folder"
        call :try_python
    )
)

if not defined ARP_BOOT_PYTHON goto :python_error
for %%P in ("%ARP_BOOT_PYTHON%") do if exist "%%~dpPconda-meta\" set "PATH=%%~dpPLibrary\bin;%%~dpP;%PATH%"
echo Python validated. Starting the release update helper...
call :log Python validated via %ARP_BOOT_ORIGIN%.
"%ARP_BOOT_PYTHON%" %ARP_BOOT_PYARGS% -X utf8 -B "integration_installer.py" %*
set "ARP_BOOT_EXIT=%ERRORLEVEL%"
if "%ARP_BOOT_EXIT%"=="0" goto :success
echo.
echo ERROR: The integration helper exited with code %ARP_BOOT_EXIT%.
call :log Helper exited with code %ARP_BOOT_EXIT%.
goto :finish

:try_archive_portable
if exist "payload\runtime\python.exe\" goto :archive_runtime_rejected
for %%P in ("payload" "payload\runtime" "payload\runtime\python.exe") do (
    call :portable_regular_path "%%~P"
    if errorlevel 1 goto :archive_runtime_rejected
)
for %%P in ("payload\runtime\python.exe") do set "ARP_BOOT_CANDIDATE=%%~fP"
set "ARP_BOOT_CANDIDATE_ARGS="
set "ARP_BOOT_CANDIDATE_SOURCE=bundled portable Python"
call :try_python
if defined ARP_BOOT_PYTHON exit /b 0

:archive_runtime_rejected
echo WARNING: The bundled portable Python could not be used. Trying local Python.
call :log Bundled portable Python unavailable or invalid.
exit /b 0

:portable_regular_path
set "ARP_BOOT_ATTRIBUTES="
for %%P in ("%~1") do set "ARP_BOOT_ATTRIBUTES=%%~aP"
if not defined ARP_BOOT_ATTRIBUTES exit /b 1
if not "%ARP_BOOT_ATTRIBUTES:l=%"=="%ARP_BOOT_ATTRIBUTES%" exit /b 1
if not "%ARP_BOOT_ATTRIBUTES:L=%"=="%ARP_BOOT_ATTRIBUTES%" exit /b 1
exit /b 0

:try_python
if not defined ARP_BOOT_CANDIDATE exit /b 0
if not exist "%ARP_BOOT_CANDIDATE%" exit /b 0
for %%P in ("%ARP_BOOT_CANDIDATE%") do set "ARP_BOOT_CANDIDATE_HOME=%%~dpP"
if /i "%ARP_BOOT_CANDIDATE_HOME%"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" (
    call :log Skipped a Microsoft Store execution alias.
    exit /b 0
)
setlocal
if exist "%ARP_BOOT_CANDIDATE_HOME%conda-meta\" set "PATH=%ARP_BOOT_CANDIDATE_HOME%Library\bin;%ARP_BOOT_CANDIDATE_HOME%;%PATH%"
rem A real interpreter forwards this sentinel status; a broken launcher can exit zero.
"%ARP_BOOT_CANDIDATE%" %ARP_BOOT_CANDIDATE_ARGS% -B -c "import sys; raise SystemExit(73 if sys.version_info >= (3, 10) else 0)" >nul 2>&1
set "ARP_BOOT_PROBE_EXIT=%ERRORLEVEL%"
if not "%ARP_BOOT_PROBE_EXIT%"=="73" goto :python_rejected
endlocal
set "ARP_BOOT_PYTHON=%ARP_BOOT_CANDIDATE%"
set "ARP_BOOT_PYARGS=%ARP_BOOT_CANDIDATE_ARGS%"
set "ARP_BOOT_ORIGIN=%ARP_BOOT_CANDIDATE_SOURCE%"
exit /b 0

:python_rejected
endlocal
call :log A Python candidate did not run the version probe successfully.
exit /b 0

:check_file
if exist "%~1\" goto :missing_file
if exist "%~1" exit /b 0
:missing_file
set "ARP_BOOT_INCOMPLETE=1"
echo ERROR: Missing required file "%~1".
call :log A required file is missing: %~1.
exit /b 0

:log
2>nul >>"%RESEARCH_INTEGRATION_LOG%" echo [bootstrap] %*
exit /b 0

:folder_error
echo ERROR: Cannot open the folder containing this launcher.
call :log Cannot open the launcher folder.
goto :finish

:layout_error
echo Extract the complete ZIP to a regular folder, then run update-integration.cmd there.
call :log Layout check failed.
goto :finish

:python_error
echo ERROR: No working Python 3.10 or newer was found.
echo If this is a portable package, extract the complete portable ZIP again.
echo Open Anaconda Prompt and activate a Python 3.10+ environment,
echo or install Python and enable it on PATH, then run this launcher again.
call :log No compatible Python candidate was found.
goto :finish

:success
echo.
echo Integration update completed successfully.
call :log Helper completed successfully.

:finish
if defined ARP_BOOT_PUSHED popd
echo Diagnostic log: "%RESEARCH_INTEGRATION_LOG%"
if not exist "%RESEARCH_INTEGRATION_LOG%" echo WARNING: The launcher could not create the diagnostic log.
if "%ARP_BOOT_PAUSE%"=="1" pause
exit /b %ARP_BOOT_EXIT%
