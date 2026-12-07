"""Tests for backend.platform_ops across win32 / darwin / linux."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend.platform_ops import (
    DARWIN,
    LINUX,
    WINDOWS,
    open_command,
    open_path,
    protected_paths,
    quick_folder_candidates,
    reveal_command,
    reveal_path,
)

ALL_PLATFORMS = [WINDOWS, DARWIN, LINUX]


class FakeRunner:
    """Records commands instead of launching processes."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, cmd, *args, **kwargs):
        self.commands.append(list(cmd))
        return object()


@pytest.fixture()
def fake_runner() -> FakeRunner:
    return FakeRunner()


@pytest.fixture()
def win_env(tmp_path) -> dict[str, str]:
    """Explicit Windows-like environment built from a temp folder."""
    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    return {
        "SystemRoot": r"C:\Windows",
        "ProgramFiles": r"C:\Program Files",
        "ProgramFiles(x86)": r"C:\Program Files (x86)",
        "ProgramData": r"C:\ProgramData",
        "TEMP": str(temp_dir),
    }


# ---------------------------------------------------------------- protected_paths


def test_protected_paths_win32_uses_env(win_env):
    paths = protected_paths(WINDOWS, env=win_env)
    assert r"C:\Windows" in paths
    assert r"C:\Program Files" in paths
    assert r"C:\Program Files (x86)" in paths
    assert r"C:\ProgramData" in paths
    assert r"C:\$Recycle.Bin" in paths
    assert r"C:\System Volume Information" in paths
    assert r"C:\Recovery" in paths


def test_protected_paths_win32_falls_back_without_env(monkeypatch):
    for key in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
        monkeypatch.delenv(key, raising=False)
    paths = protected_paths(WINDOWS, env={})
    assert r"C:\Windows" in paths
    assert r"C:\Program Files" in paths
    assert r"C:\Program Files (x86)" in paths
    assert r"C:\ProgramData" in paths


def test_protected_paths_win32_reads_real_environ(monkeypatch, win_env):
    for key, value in win_env.items():
        monkeypatch.setenv(key, value)
    assert protected_paths(WINDOWS) == protected_paths(WINDOWS, env=win_env)


@pytest.mark.parametrize("plat", [DARWIN, LINUX])
def test_protected_paths_posix_has_common_dirs(plat):
    paths = protected_paths(plat, env={})
    assert "/usr" in paths
    assert "/bin" in paths


def test_protected_paths_darwin_exact():
    assert protected_paths(DARWIN, env={}) == [
        "/System",
        "/Library",
        "/Applications",
        "/usr",
        "/bin",
        "/sbin",
        "/private",
        "/cores",
        "/Volumes",
    ]


def test_protected_paths_linux_exact():
    assert protected_paths(LINUX, env={}) == [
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


def test_protected_paths_unknown_platform_is_empty():
    assert protected_paths("sunos", env={}) == []


# ------------------------------------------------------- quick_folder_candidates


@pytest.mark.parametrize("plat", ALL_PLATFORMS)
def test_quick_folder_candidates_common(tmp_path, plat):
    pairs = quick_folder_candidates(tmp_path, plat, {})
    labels = [label for label, _ in pairs]
    assert labels[:3] == ["Downloads", "Desktop", "Documents"]
    paths = dict(pairs)
    assert paths["Downloads"] == tmp_path / "Downloads"
    assert paths["Desktop"] == tmp_path / "Desktop"
    assert paths["Documents"] == tmp_path / "Documents"


def test_quick_folder_candidates_win32_extras(tmp_path, win_env):
    pairs = quick_folder_candidates(tmp_path, WINDOWS, win_env)
    labels = [label for label, _ in pairs]
    assert "C:\\download" in labels
    assert "C:\\Downloads" in labels
    assert "User Temp" in labels
    assert dict(pairs)["User Temp"] == Path(win_env["TEMP"])


def test_quick_folder_candidates_win32_without_temp(tmp_path):
    labels = [label for label, _ in quick_folder_candidates(tmp_path, WINDOWS, {})]
    assert "User Temp" not in labels


@pytest.mark.parametrize("plat", [DARWIN, LINUX])
def test_quick_folder_candidates_posix_has_no_temp(tmp_path, plat):
    labels = [label for label, _ in quick_folder_candidates(tmp_path, plat, {"TEMP": "/tmp"})]
    assert labels == ["Downloads", "Desktop", "Documents"]


# ------------------------------------------------------------------ open_command


def test_open_command_win32_is_none():
    assert open_command("C:\\file.txt", WINDOWS) is None


def test_open_command_darwin():
    assert open_command("/tmp/file.txt", DARWIN) == ["open", "/tmp/file.txt"]


def test_open_command_linux():
    assert open_command("/tmp/file.txt", LINUX) == ["xdg-open", "/tmp/file.txt"]


def test_open_command_unknown_platform_raises():
    with pytest.raises(ValueError):
        open_command("/tmp/file.txt", "sunos")


# --------------------------------------------------------------- reveal_command


def test_reveal_command_win32():
    assert reveal_command("C:\\file.txt", WINDOWS) == ["explorer", "/select,", "C:\\file.txt"]


def test_reveal_command_darwin():
    assert reveal_command("/tmp/file.txt", DARWIN) == ["open", "-R", "/tmp/file.txt"]


def test_reveal_command_linux_uses_parent(tmp_path):
    folder = tmp_path / "sub"
    folder.mkdir()
    target = folder / "file.txt"
    target.write_text("x", encoding="utf-8")
    assert reveal_command(str(target), LINUX) == ["xdg-open", str(folder)]


def test_reveal_command_unknown_platform_raises():
    with pytest.raises(ValueError):
        reveal_command("/tmp/file.txt", "sunos")


# --------------------------------------------------------------------- open_path


def test_open_path_win32_uses_startfile(tmp_path, monkeypatch):
    target = tmp_path / "file.txt"
    target.write_text("hello", encoding="utf-8")
    seen: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda p: seen.append(p), raising=False)
    open_path(str(target), WINDOWS)
    assert seen == [str(target)]


def test_open_path_darwin_uses_runner(fake_runner):
    open_path("/tmp/file.txt", DARWIN, runner=fake_runner)
    assert fake_runner.commands == [["open", "/tmp/file.txt"]]


def test_open_path_linux_uses_runner(fake_runner):
    open_path("/tmp/file.txt", LINUX, runner=fake_runner)
    assert fake_runner.commands == [["xdg-open", "/tmp/file.txt"]]


def test_open_path_unknown_platform_raises(fake_runner):
    with pytest.raises(ValueError):
        open_path("/tmp/file.txt", "sunos", runner=fake_runner)
    assert fake_runner.commands == []


# ------------------------------------------------------------------- reveal_path


def test_reveal_path_win32_uses_runner(fake_runner):
    reveal_path("C:\\file.txt", WINDOWS, runner=fake_runner)
    assert fake_runner.commands == [["explorer", "/select,", "C:\\file.txt"]]


def test_reveal_path_darwin_uses_runner(fake_runner):
    reveal_path("/tmp/file.txt", DARWIN, runner=fake_runner)
    assert fake_runner.commands == [["open", "-R", "/tmp/file.txt"]]


def test_reveal_path_linux_uses_parent_folder(tmp_path, fake_runner):
    folder = tmp_path / "sub"
    folder.mkdir()
    target = folder / "file.txt"
    target.write_text("x", encoding="utf-8")
    reveal_path(str(target), LINUX, runner=fake_runner)
    assert fake_runner.commands == [["xdg-open", str(folder)]]


def test_reveal_path_unknown_platform_raises(fake_runner):
    with pytest.raises(ValueError):
        reveal_path("/tmp/file.txt", "sunos", runner=fake_runner)
    assert fake_runner.commands == []
