@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "APP_PYTHON=.runtime\venv\Scripts\python.exe"
if exist ".runtime\INSTALL_INCOMPLETE" goto unfinished
if exist "%APP_PYTHON%" goto run
if /i "%~1"=="--check-runtime" goto missing
if exist ".runtime" goto unfinished
where py >nul 2>nul || goto missing
py -3.11 tools\prepare_windows_runtime.py .runtime || goto failed

:run
if /i "%~1"=="--check-runtime" goto verify
if not exist ".env" copy ".env.example" ".env" >nul
"%APP_PYTHON%" -I tools\prepare_windows_runtime.py .runtime --launch
if errorlevel 1 goto failed
exit /b 0

:verify
"%APP_PYTHON%" -I tools\prepare_windows_runtime.py .runtime --verify
exit /b %errorlevel%

:unfinished
echo The private runtime has an incomplete installation. Follow WINDOWS_RUNTIME.md to prepare a fresh one.
goto failed
:missing
echo Prepare a supported Python environment using WINDOWS_RUNTIME.md.
:failed
echo Deerstalker could not start. Check the message above.
pause
exit /b 1
