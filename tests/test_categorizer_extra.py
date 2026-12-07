"""Extra tests for backend.categorizer: extension mapping, folders, temp files, fallbacks."""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.categorizer import (
    ALL_CATEGORIES,
    CATEGORY_FOLDERS,
    CATEGORY_OTHER,
    CATEGORY_TEMP,
    EXTENSION_MAP,
    categorize_item,
)
from backend.scanner import ScannedItem


def make_item(name: str, is_dir: bool = False, extension: str | None = None) -> ScannedItem:
    """Build a ScannedItem in memory; no filesystem access required.

    Folders get an empty extension, matching backend.scanner.scan_directory.
    """
    if extension is None:
        extension = "" if is_dir else Path(name).suffix.lower()
    return ScannedItem(
        path=str(Path("C:/sandbox") / name),
        rel_path=name,
        name=name,
        parent_dir="C:/sandbox",
        is_dir=is_dir,
        size_bytes=0,
        created_ts=0.0,
        modified_ts=0.0,
        effective_ts=0.0,
        age_days=0.0,
        extension=extension,
        depth=0,
        is_hidden=False,
    )


# --- extension map -------------------------------------------------------


@pytest.mark.parametrize(
    "extension,expected",
    sorted(EXTENSION_MAP.items(), key=lambda kv: kv[0]),
    ids=lambda v: str(v),
)
def test_categorize_item_matches_extension_map(extension, expected):
    item = make_item(f"file{extension}")
    assert item.extension == extension
    assert categorize_item(item) == expected


def test_extension_map_is_not_empty():
    assert EXTENSION_MAP


def test_extension_map_values_are_known_categories():
    known = set(ALL_CATEGORIES)
    for ext, category in EXTENSION_MAP.items():
        assert category in known, f"{ext} -> unknown category {category!r}"


def test_extension_map_keys_start_with_dot_and_are_lowercase():
    for ext in EXTENSION_MAP:
        assert ext.startswith("."), f"extension key missing leading dot: {ext!r}"
        assert ext == ext.lower(), f"extension key is not lowercase: {ext!r}"
        assert len(ext) > 1, f"extension key is just a dot: {ext!r}"


# --- folders ----------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["", "downloads", "project.zip", "report.docx", "~$report.docx", "Thumbs.db", "desktop.ini"],
)
def test_folders_are_categorized_as_folders(name):
    assert categorize_item(make_item(name, is_dir=True)) == CATEGORY_FOLDERS


def test_folder_wins_over_extension_map():
    item = make_item("archive.zip", is_dir=True, extension=".zip")
    assert item.is_dir is True
    assert categorize_item(item) == CATEGORY_FOLDERS


# --- temp / partial files -------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["~$report.docx", "~$data.xlsx", "Thumbs.db", "thumbs.db", "desktop.ini", ".DS_Store"],
)
def test_temp_and_cache_files_are_categorized_as_temp(name):
    assert categorize_item(make_item(name)) == CATEGORY_TEMP


def test_temp_lock_file_is_temp_even_if_extension_unknown():
    assert categorize_item(make_item("~$notes.xyz")) == CATEGORY_TEMP


# --- fallback ------------------------------------------------------------------


def test_unknown_extension_is_other():
    assert categorize_item(make_item("mystery.xyz")) == CATEGORY_OTHER


def test_file_without_extension_is_other():
    item = make_item("README")
    assert item.extension == ""
    assert categorize_item(item) == CATEGORY_OTHER


def test_extension_is_derived_lowercase():
    item = make_item("PHOTO.JPG")
    assert item.extension == ".jpg"
    assert categorize_item(item) == EXTENSION_MAP[".jpg"]


# --- ALL_CATEGORIES consistency ---------------------------------------------------


def test_all_categories_has_no_duplicates():
    assert len(ALL_CATEGORIES) == len(set(ALL_CATEGORIES))


def test_all_categories_contains_every_mapped_category():
    assert set(ALL_CATEGORIES) >= set(EXTENSION_MAP.values())


@pytest.mark.parametrize("category", [CATEGORY_FOLDERS, CATEGORY_OTHER])
def test_all_categories_contains_special_categories(category):
    assert category in ALL_CATEGORIES


def test_all_categories_entries_are_non_empty_strings():
    for category in ALL_CATEGORIES:
        assert isinstance(category, str)
        assert category.strip() == category
        assert category
