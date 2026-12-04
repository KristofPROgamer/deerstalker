@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".env" copy ".env.example" ".env" >nul
set "APP_PYTHON=.runtime\venv\Scripts\python.exe"
if exist ".runtime\INSTALL_INCOMPLETE" goto unfinished
if exist "%APP_PYTHON%" goto run
if exist ".venv\Scripts\python.exe" (
  set "APP_PYTHON=.venv\Scripts\python.exe"
  goto run
)
where py >nul 2>nul || goto missing
py -3.11 tools\prepare_windows_runtime.py .runtime || goto failed

:run
set "OLLAMA_NO_CLOUD=1"
powershell -NoProfile -Command "$bin=(Get-Command ollama.exe -ErrorAction SilentlyContinue).Source; if ($bin -and -not (Get-Process ollama -ErrorAction SilentlyContinue)) { Start-Process -FilePath $bin -ArgumentList 'serve' -WindowStyle Hidden }"
"%APP_PYTHON%" main.py
if errorlevel 1 goto failed
exit /b 0

:unfinished
echo The private runtime has an incomplete installation. Follow WINDOWS_RUNTIME.md to prepare a fresh one.
goto failed
:missing
echo Prepare a supported Python environment using WINDOWS_RUNTIME.md.
:failed
echo Deerstalker could not start. Check the message above.
pause
exit /b 1
