@echo off
rem Builds dist\SapuPC.exe (single file, no console window).
cd /d "%~dp0"
rem Clean PATH: PyInstaller bundles DLLs it finds on PATH (a Swift toolchain once added 20 MB).
set "PATH=%SystemRoot%\system32;%SystemRoot%"
".venv\Scripts\python.exe" -m pip install -q "pyinstaller>=6.10" || goto :fail
".venv\Scripts\python.exe" packaging\make_icon.py || goto :fail
".venv\Scripts\python.exe" -m PyInstaller packaging\SapuPC.spec --noconfirm --distpath dist --workpath build\pyinstaller || goto :fail
echo.
echo Built: %~dp0dist\SapuPC.exe
exit /b 0
:fail
echo Build failed.
exit /b 1
