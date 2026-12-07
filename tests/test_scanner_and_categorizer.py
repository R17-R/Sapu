from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend.categorizer import (
    CATEGORY_ARCHIVES,
    CATEGORY_CODE_DATA,
    CATEGORY_DOCUMENTS,
    CATEGORY_FOLDERS,
    CATEGORY_IMAGES,
    CATEGORY_INSTALLERS,
    CATEGORY_OTHER,
    CATEGORY_TEMP,
    categorize_item,
)
from backend.config import CleanupConfig, is_protected_path
from backend.scanner import scan_directory, validate_scan_path


def test_protected_paths_blocked():
    assert is_protected_path(Path("C:\\"))
    assert is_protected_path(Path(r"C:\Windows"))
    assert is_protected_path(Path(r"C:\Windows\System32"))
    assert is_protected_path(Path(r"C:\Program Files"))

    with pytest.raises(ValueError):
        validate_scan_path(r"C:\Windows")


def test_recursive_vs_non_recursive_scan(tmp_path: Path):
    (tmp_path / "notes.pdf").write_bytes(b"pdfdata")
    sub = tmp_path / "ExtractedApp"
    sub.mkdir()
    (sub / "readme.txt").write_bytes(b"hello world")
    empty_dir = tmp_path / "EmptyDir"
    empty_dir.mkdir()

    # Non-recursive collapses top-level folders
    res_flat = scan_directory(tmp_path, CleanupConfig(recursive=False))
    names_flat = {i.name: i for i in res_flat.items}
    assert set(names_flat.keys()) == {"notes.pdf", "ExtractedApp", "EmptyDir"}
    assert names_flat["ExtractedApp"].is_dir is True
    assert names_flat["ExtractedApp"].size_bytes == 11
    assert names_flat["ExtractedApp"].child_file_count == 1
    assert categorize_item(names_flat["ExtractedApp"]) == CATEGORY_FOLDERS

    # Recursive visits nested files + detects empty folder
    res_rec = scan_directory(tmp_path, CleanupConfig(recursive=True))
    rel_rec = {i.rel_path.replace("\\", "/"): i for i in res_rec.items}
    assert "notes.pdf" in rel_rec
    assert "ExtractedApp/readme.txt" in rel_rec
    assert "EmptyDir" in rel_rec
    assert rel_rec["EmptyDir"].is_dir is True
    assert rel_rec["EmptyDir"].child_file_count == 0


def test_categorization_rules(tmp_path: Path):
    files = {
        "setup.exe": CATEGORY_INSTALLERS,
        "archive.7z": CATEGORY_ARCHIVES,
        "invoice.pdf": CATEGORY_DOCUMENTS,
        "photo.png": CATEGORY_IMAGES,
        "download.crdownload": CATEGORY_TEMP,
        "~$draft.docx": CATEGORY_TEMP,
        "app.log": CATEGORY_CODE_DATA,
        "mystery.xyz123": CATEGORY_OTHER,
    }
    for fname in files:
        (tmp_path / fname).write_bytes(b"abc")

    res = scan_directory(tmp_path, CleanupConfig(recursive=True))
    by_name = {i.name: categorize_item(i) for i in res.items}
    assert by_name == files
