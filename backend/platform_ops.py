"""Cross-platform helpers that isolate OS-specific operations.

Draft for the future macOS/Linux builds; the app does not use this module yet.

Every function accepts an optional ``platform`` argument (``"win32"``,
``"darwin"`` or ``"linux"``) and defaults to the current ``sys.platform``.
Only the standard library is used.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

WINDOWS = "win32"
DARWIN = "darwin"
LINUX = "linux"

_DARWIN_PROTECTED = [
    "/System",
    "/Library",
    "/Applications",
    "/usr",
    "/bin",
    "/sbin",
    "/private",
    "/cores",
    # TODO before wiring this in for macOS: external drives mount under /Volumes/<name>,
    # so only the bare /Volumes folder should be blocked, not everything inside it.
    "/Volumes",
]

_LINUX_PROTECTED = [
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/lib64",
    "/proc",
    "/root",
    "/run",
    "/sbin",
    "/sys",
    "/usr",
    "/var",
]


def _resolve_platform(platform: str | None) -> str:
    """Return the requested platform name, or the current one."""
    if platform is None:
        return sys.platform
    return platform


def _env_lookup(env: Mapping[str, str] | None, key: str, default: str = "") -> str:
    """Read ``key`` from ``env`` (default ``os.environ``) with a fallback."""
    source: Mapping[str, str] = os.environ if env is None else env
    value = source.get(key, "")
    return value or default


def protected_paths(platform: str | None = None, env: Mapping[str, str] | None = None) -> list[str]:
    """Return OS folders that must never be scanned or cleaned."""
    plat = _resolve_platform(platform)
    if plat == WINDOWS:
        paths = [
            _env_lookup(env, "SystemRoot", r"C:\Windows"),
            _env_lookup(env, "ProgramFiles", r"C:\Program Files"),
            _env_lookup(env, "ProgramFiles(x86)", r"C:\Program Files (x86)"),
            _env_lookup(env, "ProgramData", r"C:\ProgramData"),
            r"C:\$Recycle.Bin",
            r"C:\System Volume Information",
            r"C:\Recovery",
        ]
        return [p for p in paths if p]
    if plat == DARWIN:
        return list(_DARWIN_PROTECTED)
    if plat == LINUX:
        return list(_LINUX_PROTECTED)
    return []


def quick_folder_candidates(
    home: Path,
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
) -> list[tuple[str, Path]]:
    """Return (label, path) pairs of common cleanup folders (unfiltered)."""
    plat = _resolve_platform(platform)
    home = Path(home)
    candidates: list[tuple[str, Path]] = [
        ("Downloads", home / "Downloads"),
        ("Desktop", home / "Desktop"),
        ("Documents", home / "Documents"),
    ]
    if plat == WINDOWS:
        candidates.append(("C:\\download", Path(r"C:\download")))
        candidates.append(("C:\\Downloads", Path(r"C:\Downloads")))
        temp_dir = _env_lookup(env, "TEMP", "")
        if temp_dir:
            candidates.append(("User Temp", Path(temp_dir)))
    return candidates


def open_command(path: str, platform: str | None = None) -> list[str] | None:
    """Return the command that opens ``path`` with its default app, or None."""
    plat = _resolve_platform(platform)
    if plat == WINDOWS:
        return None  # Windows uses os.startfile instead
    if plat == DARWIN:
        return ["open", path]
    if plat == LINUX:
        return ["xdg-open", path]
    raise ValueError(f"Unsupported platform: {plat!r}")


def reveal_command(path: str, platform: str | None = None) -> list[str]:
    """Return the command that shows ``path`` selected in the file manager."""
    plat = _resolve_platform(platform)
    if plat == WINDOWS:
        return ["explorer", "/select,", path]
    if plat == DARWIN:
        return ["open", "-R", path]
    if plat == LINUX:
        return ["xdg-open", str(Path(path).parent)]
    raise ValueError(f"Unsupported platform: {plat!r}")


def open_path(
    path: str | Path,
    platform: str | None = None,
    runner: Callable[..., Any] | None = None,
) -> None:
    """Open ``path`` with its default application."""
    plat = _resolve_platform(platform)
    if plat == WINDOWS:
        os.startfile(str(path))  # looked up at call time so tests can patch it
        return
    cmd = open_command(str(path), plat)
    if cmd is None:
        raise ValueError(f"No open command for platform {plat!r}")
    _run(cmd, runner)


def reveal_path(
    path: str | Path,
    platform: str | None = None,
    runner: Callable[..., Any] | None = None,
) -> None:
    """Show ``path`` selected inside the platform file manager."""
    cmd = reveal_command(str(path), _resolve_platform(platform))
    _run(cmd, runner)


def _run(cmd: Sequence[str], runner: Callable[..., Any] | None) -> None:
    """Launch ``cmd`` with the given runner (default ``subprocess.Popen``)."""
    if runner is None:
        import subprocess

        runner = subprocess.Popen
    runner(list(cmd))
