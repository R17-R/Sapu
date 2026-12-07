"""Tests for backend/config.py: protected paths, quick folders and CleanupConfig."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from backend.config import (
    CleanupConfig,
    get_quick_folders,
    get_protected_paths,
    is_protected_path,
)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _system_root() -> Path:
    return Path(os.environ.get("SystemRoot", r"C:\Windows"))


def _program_files() -> Path:
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files"))


# --------------------------------------------------------------------------
# is_protected_path
# --------------------------------------------------------------------------
@pytest.mark.parametrize("root", ["C:\\", "D:\\"])
def test_drive_roots_are_protected(root, monkeypatch):
    monkeypatch.setenv("SystemRoot", str(_system_root()))
    assert is_protected_path(Path(root)) is True


def test_windows_folder_is_protected(monkeypatch):
    monkeypatch.setenv("SystemRoot", str(_system_root()))
    assert is_protected_path(_system_root()) is True


def test_system32_folder_is_protected(monkeypatch):
    monkeypatch.setenv("SystemRoot", str(_system_root()))
    assert is_protected_path(_system_root() / "System32") is True


def test_lowercase_system32_is_protected(monkeypatch):
    monkeypatch.setenv("SystemRoot", str(_system_root()))
    assert is_protected_path(Path("c:\\windows\\system32")) is True


def test_program_files_is_protected():
    assert is_protected_path(_program_files()) is True


def test_longer_sibling_of_windows_is_not_protected(monkeypatch):
    monkeypatch.setenv("SystemRoot", str(_system_root()))
    sibling = _system_root().parent / (_system_root().name + "2")
    assert is_protected_path(sibling) is False


def test_tmp_path_is_not_protected(tmp_path):
    assert is_protected_path(tmp_path) is False


def test_subfolder_of_tmp_path_is_not_protected(tmp_path):
    sub = tmp_path / "some_folder"
    sub.mkdir()
    assert is_protected_path(sub) is False


@pytest.mark.parametrize("name", ["$Recycle.Bin", "System Volume Information"])
def test_special_system_folder_names_are_protected(tmp_path, name):
    folder = tmp_path / name
    folder.mkdir()
    assert is_protected_path(folder) is True


def test_get_protected_paths_returns_paths():
    paths = get_protected_paths()
    assert paths, "protected path list must not be empty"
    assert all(isinstance(p, Path) for p in paths)


# --------------------------------------------------------------------------
# get_quick_folders
# --------------------------------------------------------------------------
def _labels(presets):
    return [p["label"] for p in presets]


def _paths_by_label(presets):
    return {p["label"]: p["path"] for p in presets}


def test_quick_folders_contains_created_home_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("TEMP", str(tmp_path))
    (tmp_path / "Downloads").mkdir()
    (tmp_path / "Desktop").mkdir()

    presets = get_quick_folders()
    by_label = _paths_by_label(presets)

    assert "Downloads" in by_label
    assert os.path.normcase(by_label["Downloads"]) == os.path.normcase(str(tmp_path / "Downloads"))
    assert "Desktop" in by_label
    assert os.path.normcase(by_label["Desktop"]) == os.path.normcase(str(tmp_path / "Desktop"))
    assert "Documents" not in by_label


def test_quick_folders_skips_missing_documents(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("TEMP", str(tmp_path))
    assert "Documents" not in _labels(get_quick_folders())


def test_quick_folders_includes_user_temp(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    temp_dir = tmp_path / "my_temp"
    temp_dir.mkdir()
    monkeypatch.setenv("TEMP", str(temp_dir))

    presets = get_quick_folders()
    assert "User Temp" in _labels(presets)
    assert os.path.normcase(_paths_by_label(presets)["User Temp"]) == os.path.normcase(str(temp_dir))


def test_quick_folders_deduplicates_temp_and_downloads(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    monkeypatch.setenv("TEMP", str(downloads))

    presets = get_quick_folders()
    norm = os.path.normcase(str(downloads))
    matches = [p for p in presets if os.path.normcase(p["path"]) == norm]
    assert len(matches) == 1


def test_quick_folders_entries_are_all_existing_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("TEMP", str(tmp_path))
    (tmp_path / "Downloads").mkdir()

    for preset in get_quick_folders():
        p = Path(preset["path"])
        assert p.is_dir()
        assert is_protected_path(p) is False


# --------------------------------------------------------------------------
# CleanupConfig
# --------------------------------------------------------------------------
def test_cleanup_config_defaults():
    cfg = CleanupConfig()
    assert cfg.installer_age_days == 30
    assert cfg.grace_period_days == 7
    assert cfg.recursive is False
    assert cfg.include_duplicates is True


def test_cleanup_config_to_dict_round_trip():
    cfg = CleanupConfig()
    restored = CleanupConfig(**cfg.to_dict())
    assert restored == cfg


def test_cleanup_config_to_dict_contains_all_fields():
    cfg = CleanupConfig()
    d = cfg.to_dict()
    assert d == {f: getattr(cfg, f) for f in cfg.__dataclass_fields__}


def test_cleanup_config_custom_values_round_trip():
    cfg = CleanupConfig(installer_age_days=5, grace_period_days=1, recursive=True, include_duplicates=False)
    restored = CleanupConfig(**cfg.to_dict())
    assert restored.installer_age_days == 5
    assert restored.grace_period_days == 1
    assert restored.recursive is True
    assert restored.include_duplicates is False
    assert restored == cfg
