# Sapu PC

*Sapu* means "broom" in Indonesian. Sapu PC (formerly FolderSweep) is a folder cleanup app for Windows.

A Windows desktop app for scanning folders like `C:\download` or `Downloads`, categorizing files, detecting exact duplicates, and safely moving unneeded files to the Windows Recycle Bin.

## Features
- **Native Desktop Window** powered by `pywebview` (Edge WebView2) + FastAPI.
- **Smart Categorization**: Installers, Archives & Disk Images, Temp & Partial Downloads, Documents, Images, Videos, Audio, Code & Data, and Subfolders.
- **Transparent Recommendations**:
  - **Safe to Delete**: Abandoned partial downloads (`.crdownload`, `.part`, `.tmp`), 0-byte files, installers > 30 days, exact SHA-256 duplicates, and `.zip` archives > 7 days whose files are all in the extracted folder.
  - **Review Recommended**: Large & stale files or whole folders (> 100 MB & > 90 days untouched), old `.iso`/`.img` disk images, old screenshot clutter, large/old logs, empty folders (except inside code projects), and executables inside portable app bundles.
  - **Keep**: Recent files (< 7 days) and clean documents/media.
- **3-Stage Exact Duplicate Detection**: Byte size → partial SHA-256 (first/last 4 KB) → full SHA-256.
- **Auto-Organize**: Preview and move top-level files into category subfolders (`_Documents`, `_Images`, etc.) without overwriting existing files.
- **Safety Guardrails**: Sends deletions to the Windows Recycle Bin (`send2trash`), blocks OS system folders (`C:\Windows`, `Program Files`, drive roots), and logs every action to `data/cleanup_history.json`.

## Download / build the Windows app
Double-click `build_exe.bat`. It produces `dist\SapuPC.exe`, a single file you can copy anywhere and run.
The packaged app keeps its history and logs in `%LOCALAPPDATA%\Sapu PC`.
It needs Microsoft Edge WebView2, which comes with Windows 10 and 11.

## Running from source
Double-click `run.bat`, or run from PowerShell:

```powershell
.\.venv\Scripts\python.exe app.py
```

Run tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
