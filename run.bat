@echo off
cd /d "%~dp0"
set PYTHONPATH=%~dp0src
start "" "%~dp0.venv\Scripts\pythonw.exe" -m ecrivez_librement.main
