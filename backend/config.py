from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any


@dataclass
class CleanupConfig:
    """Configurable thresholds and scan options for folder cleanup."""

    installer_age_days: int = 30
    extracted_archive_age_days: int = 7
    large_file_mb: int = 100
    stale_file_age_days: int = 90
    screenshot_age_days: int = 60
    log_age_days: int = 30
    log_size_mb: int = 20
    partial_age_hours: int = 24
    grace_period_days: int = 7
    recursive: bool = False
    include_duplicates: bool = True
    include_hidden: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _norm_path(p: Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def get_protected_paths() -> list[Path]:
    """Return Windows system/OS paths that must never be scanned or cleaned."""
    candidates = [
        os.environ.get("SystemRoot", r"C:\Windows"),
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.environ.get("ProgramData", r"C:\ProgramData"),
        r"C:\$Recycle.Bin",
        r"C:\System Volume Information",
        r"C:\Recovery",
    ]
    paths: list[Path] = []
    for raw in candidates:
        if raw:
            paths.append(Path(raw))
    return paths


def is_protected_path(target: Path) -> bool:
    """Return True if target is a drive root or inside a protected OS directory."""
    try:
        resolved = target.resolve()
    except OSError:
        resolved = Path(os.path.abspath(str(target)))

    # Block bare drive roots like C:\ or D:\
    if len(resolved.parts) <= 1:
        return True

    norm_target = _norm_path(resolved)
    for prot in get_protected_paths():
        norm_prot = _norm_path(prot)
        if norm_target == norm_prot or norm_target.startswith(norm_prot + os.sep):
            return True

    # Block user AppData root or Windows system folders if passed directly
    name_lower = resolved.name.lower()
    if name_lower in {"$recycle.bin", "system volume information"}:
        return True

    return False


def get_quick_folders() -> list[dict[str, str]]:
    """Return common Windows user cleanup folders that currently exist."""
    home = Path.home()
    candidates = [
        ("Downloads", home / "Downloads"),
        ("C:\\download", Path(r"C:\download")),
        ("C:\\Downloads", Path(r"C:\Downloads")),
        ("Desktop", home / "Desktop"),
        ("Documents", home / "Documents"),
    ]
    temp_dir = os.environ.get("TEMP")
    if temp_dir:
        candidates.append(("User Temp", Path(temp_dir)))

    seen: set[str] = set()
    presets: list[dict[str, str]] = []
    for label, path in candidates:
        norm = _norm_path(path)
        if norm in seen:
            continue
        if path.exists() and path.is_dir() and not is_protected_path(path):
            seen.add(norm)
            presets.append({"label": label, "path": str(path)})
    return presets
