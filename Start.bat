@echo off
rem Teardown real-place map tool. Opens its window; everything stays on this computer.
if not exist "%~dp0.venv\Scripts\pythonw.exe" goto setup
"%~dp0.venv\Scripts\python.exe" -c "import flask" 1>nul 2>nul || goto setup
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0start.py"
exit /b 0
:setup
echo The tool's Python setup is missing or the folder was moved. Run Setup.bat in this folder first.
pause
