"""Where Sapu PC keeps its bundled resources and its writable data."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "Sapu PC"
APP_VERSION = "0.3.1"
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def is_frozen() -> bool:
    """True when running as a packaged .exe (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """Folder holding read-only bundled files such as frontend/."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return _PROJECT_ROOT


def data_dir() -> Path:
    """Writable folder for history, logs and preview cache.

    Source runs keep using <project>/data; the packaged app uses
    %LOCALAPPDATA%/Sapu PC so data survives updates and isn't written
    into a temporary extraction folder.
    """
    if is_frozen():
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        path = Path(base) / APP_NAME
    else:
        path = _PROJECT_ROOT / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path
