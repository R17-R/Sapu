@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "FolderSweep" ".venv\Scripts\pythonw.exe" "%~dp0app.py"
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "%~dp0app.py"
) else (
    python "%~dp0app.py"
)
