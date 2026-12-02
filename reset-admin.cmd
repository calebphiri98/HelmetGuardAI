@echo off
setlocal
cd /d "%~dp0"
set "PY=%USERPROFILE%\Downloads\HelmetDetection\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Run start.cmd to configure the Python environment first.
  exit /b 1
)
"%PY%" admin_auth.py reset
exit /b %errorlevel%
