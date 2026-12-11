@echo off
REM MOSN Salon Assistant – Windows launcher. Double-click this file.
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py -3
if not exist ".venv\Scripts\python.exe" (
  echo First run: creating a Python environment and installing packages. This takes a minute...
  %PY% -m venv .venv || (echo Python 3.10+ is not installed. Get it from https://www.python.org/downloads/ and tick "Add Python to PATH". & pause & exit /b 1)
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || (echo Package install failed - check your internet connection. & pause & exit /b 1)
)
".venv\Scripts\python.exe" run.py %*
pause
