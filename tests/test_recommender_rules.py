"""Rule-level tests for backend.recommender.analyze_scan.

Every test builds a real, throw-away directory tree inside pytest's tmp_path,
ages the entries with _set_age_days, scans it with the real scanner and then
runs the real recommender.  Nothing outside tmp_path is ever touched.
"""
from __future__ import annotations

import zipfile
import ctypes
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

import pytest

from backend.config import CleanupConfig
from backend.recommender import (
    TIER_KEEP,
    TIER_REVIEW,
    TIER_SAFE_DELETE,
    analyze_scan,
)
from backend.scanner import scan_directory


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _set_age_days(path, days):
    ts = time.time() - days * 86400.0
    os.utime(path, (ts, ts))
    if sys.platform == "win32":
        win_epoch_offset = 116444736000000000
        ft_val = int(ts * 10000000) + win_epoch_offset
        ft = wintypes.FILETIME(ft_val & 0xFFFFFFFF, ft_val >> 32)
        handle = ctypes.windll.kernel32.CreateFileW(
            str(path), 0x0100, 0x07, None, 3, 0x02000000, None
        )
        if handle != -1:
            try:
                ctypes.windll.kernel32.SetFileTime(
                    handle, ctypes.byref(ft), ctypes.byref(ft), ctypes.byref(ft)
                )
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)


def _write_file(path: Path, data: bytes = b"", age_days: float = 0.0) -> Path:
    """Create a file with the given content and then age it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if age_days:
        _set_age_days(path, age_days)
    return path


def _make_dir(path: Path, age_days: float = 0.0) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    if age_days:
        _set_age_days(path, age_days)
    return path


def _analyze(tmp_path: Path, cfg: CleanupConfig | None = None) -> dict:
    cfg = cfg if cfg is not None else CleanupConfig(recursive=True)
    scan = scan_directory(str(tmp_path), cfg)
    return analyze_scan(scan, cfg)


def _by_rel(result: dict) -> dict[str, dict]:
    return {item["rel_path"].replace("\\", "/"): item for item in result["items"]}


def _reasons(item: dict) -> str:
    return " | ".join(item["reasons"])


# --------------------------------------------------------------------------
# 1 + 2. abandoned partial downloads
# --------------------------------------------------------------------------
def test_old_crdownload_is_safe_to_delete(tmp_path):
    _write_file(tmp_path / "movie.mp4.crdownload", b"partial-bytes", age_days=2)

    item = _by_rel(_analyze(tmp_path))["movie.mp4.crdownload"]

    assert item["tier"] == TIER_SAFE_DELETE
    assert "partial download" in _reasons(item).lower()


@pytest.mark.parametrize("name", ["movie.mp4.crdownload", "movie.part", "movie.download"])
def test_old_partial_extensions_are_safe_to_delete(tmp_path, name):
    _write_file(tmp_path / name, b"x" * 64, age_days=3)

    item = _by_rel(_analyze(tmp_path))[name]

    assert item["tier"] == TIER_SAFE_DELETE
    assert "partial download" in _reasons(item).lower()


def test_fresh_partial_download_is_not_safe_to_delete(tmp_path):
    _write_file(tmp_path / "fresh.part", b"x" * 64, age_days=0)

    item = _by_rel(_analyze(tmp_path))["fresh.part"]

    assert item["tier"] != TIER_SAFE_DELETE
    assert "partial download" not in _reasons(item).lower()


# --------------------------------------------------------------------------
# 3 + 4. zero byte files
# --------------------------------------------------------------------------
def test_zero_byte_file_is_safe_to_delete(tmp_path):
    _write_file(tmp_path / "blank.txt", b"", age_days=2)

    item = _by_rel(_analyze(tmp_path))["blank.txt"]

    assert item["tier"] == TIER_SAFE_DELETE
    assert "Empty 0-byte file" in item["reasons"]


def test_zero_byte_gitkeep_is_not_flagged_as_empty_file(tmp_path):
    _write_file(tmp_path / ".gitkeep", b"", age_days=2)

    cfg = CleanupConfig(recursive=True, include_hidden=True)
    item = _by_rel(_analyze(tmp_path, cfg))[".gitkeep"]

    assert "Empty 0-byte file" not in item["reasons"]


# --------------------------------------------------------------------------
# 5 - 8. installers and setup executables
# --------------------------------------------------------------------------
def test_old_versioned_setup_installer_is_safe_to_delete(tmp_path):
    _write_file(tmp_path / "setup_v1.2.exe", b"MZ" + b"\0" * 64, age_days=45)

    item = _by_rel(_analyze(tmp_path))["setup_v1.2.exe"]

    assert item["tier"] == TIER_SAFE_DELETE
    assert "Old installer" in _reasons(item)


def test_old_plain_executable_goes_to_review(tmp_path):
    _write_file(tmp_path / "tool.exe", b"MZ" + b"\0" * 64, age_days=45)

    item = _by_rel(_analyze(tmp_path))["tool.exe"]

    assert item["tier"] == TIER_REVIEW
    assert "Old executable" in _reasons(item)


def test_old_msi_is_safe_to_delete(tmp_path):
    _write_file(tmp_path / "package.msi", b"\0" * 64, age_days=45)

    item = _by_rel(_analyze(tmp_path))["package.msi"]

    assert item["tier"] == TIER_SAFE_DELETE


def test_recent_setup_exe_is_kept(tmp_path):
    _write_file(tmp_path / "setup.exe", b"MZ" + b"\0" * 64, age_days=10)

    item = _by_rel(_analyze(tmp_path))["setup.exe"]

    assert item["tier"] == TIER_KEEP


# --------------------------------------------------------------------------
# 9 + 10. already extracted archives
# --------------------------------------------------------------------------
def test_archive_with_extracted_sibling_is_safe_to_delete(tmp_path):
    with zipfile.ZipFile(tmp_path / "sdk.zip", "w") as z:
        z.writestr("sdk/readme.txt", b"hello")
        z.writestr("__MACOSX/sdk/._readme.txt", b"junk")
    _set_age_days(tmp_path / "sdk.zip", 10)
    _make_dir(tmp_path / "sdk")
    _write_file(tmp_path / "sdk" / "readme.txt", b"hello", age_days=10)

    item = _by_rel(_analyze(tmp_path))["sdk.zip"]

    assert item["tier"] == TIER_SAFE_DELETE
    assert "Already extracted" in _reasons(item)


def test_lonely_archive_has_no_extracted_reason(tmp_path):
    _write_file(tmp_path / "lonely.zip", b"zip-bytes", age_days=10)

    item = _by_rel(_analyze(tmp_path))["lonely.zip"]

    assert "Already extracted" not in _reasons(item)


# --------------------------------------------------------------------------
# 11. disk images
# --------------------------------------------------------------------------
def test_old_disk_image_goes_to_review(tmp_path):
    _write_file(tmp_path / "ubuntu.iso", b"\0" * 64, age_days=45)

    item = _by_rel(_analyze(tmp_path))["ubuntu.iso"]

    assert item["tier"] == TIER_REVIEW
    assert "Old disk image" in _reasons(item)


# --------------------------------------------------------------------------
# 12. large & stale
# --------------------------------------------------------------------------
def test_large_stale_file_goes_to_review(tmp_path):
    _write_file(tmp_path / "big.bin", b"\0" * (2 * 1024 * 1024), age_days=120)

    cfg = CleanupConfig(recursive=True, large_file_mb=1)
    item = _by_rel(_analyze(tmp_path, cfg))["big.bin"]

    assert item["tier"] == TIER_REVIEW
    assert "Large & stale" in _reasons(item)


# --------------------------------------------------------------------------
# 13. screenshots
# --------------------------------------------------------------------------
def test_old_screenshot_goes_to_review(tmp_path):
    _write_file(tmp_path / "Screenshot 2024-01-01.png", b"\x89PNG", age_days=90)

    item = _by_rel(_analyze(tmp_path))["Screenshot 2024-01-01.png"]

    assert item["tier"] == TIER_REVIEW
    assert "Old screenshot" in _reasons(item)


# --------------------------------------------------------------------------
# 14 + 16. logs and the grace period
# --------------------------------------------------------------------------
def test_old_log_goes_to_review(tmp_path):
    _write_file(tmp_path / "app.log", b"log-line\n" * 10, age_days=40)

    item = _by_rel(_analyze(tmp_path))["app.log"]

    assert item["tier"] == TIER_REVIEW
    assert "Log" in _reasons(item)


def test_recent_large_log_is_protected_by_grace_period(tmp_path):
    _write_file(tmp_path / "recent.log", b"\0" * (2 * 1024 * 1024), age_days=2)

    cfg = CleanupConfig(recursive=True, log_size_mb=1)
    item = _by_rel(_analyze(tmp_path, cfg))["recent.log"]

    assert item["tier"] == TIER_KEEP
    assert any("Recent" in r for r in item["reasons"])


# --------------------------------------------------------------------------
# 15. empty folders
# --------------------------------------------------------------------------
def test_old_empty_folder_goes_to_review(tmp_path):
    _make_dir(tmp_path / "empty_dir", age_days=30)

    item = _by_rel(_analyze(tmp_path))["empty_dir"]

    assert item["is_dir"] is True
    assert item["tier"] == TIER_REVIEW
    assert "Empty folder" in _reasons(item)


# --------------------------------------------------------------------------
# 17. summary consistency
# --------------------------------------------------------------------------
def test_summary_counts_and_sizes_are_consistent(tmp_path):
    _write_file(tmp_path / "movie.mp4.crdownload", b"partial", age_days=5)
    _write_file(tmp_path / "blank.txt", b"", age_days=5)
    _write_file(tmp_path / "setup_v1.2.exe", b"MZ" + b"\0" * 64, age_days=45)
    _write_file(tmp_path / "tool.exe", b"MZ" + b"\0" * 64, age_days=45)
    _write_file(tmp_path / "app.log", b"log\n", age_days=40)
    _write_file(tmp_path / "big.bin", b"\0" * (2 * 1024 * 1024), age_days=120)
    _make_dir(tmp_path / "empty_dir", age_days=30)

    cfg = CleanupConfig(recursive=True, large_file_mb=1)
    result = _analyze(tmp_path, cfg)
    summary = result["summary"]
    items = result["items"]

    safe_count = sum(1 for i in items if i["tier"] == TIER_SAFE_DELETE)
    review_count = sum(1 for i in items if i["tier"] == TIER_REVIEW)
    keep_count = sum(1 for i in items if i["tier"] == TIER_KEEP)

    assert summary["safe_delete_count"] == safe_count
    assert summary["review_count"] == review_count
    assert summary["keep_count"] == keep_count
    assert summary["total_items"] == len(items)

    assert summary["total_size_bytes"] == sum(i["size_bytes"] for i in items)
    assert summary["total_size_bytes"] == sum(
        c["size_bytes"] for c in result["category_breakdown"]
    )
    assert summary["safe_delete_bytes"] == sum(
        i["size_bytes"] for i in items if i["tier"] == TIER_SAFE_DELETE
    )
    assert summary["review_bytes"] == sum(
        i["size_bytes"] for i in items if i["tier"] == TIER_REVIEW
    )
    assert summary["keep_bytes"] == sum(
        i["size_bytes"] for i in items if i["tier"] == TIER_KEEP
    )


def test_safe_items_are_sorted_first_in_the_result(tmp_path):
    _write_file(tmp_path / "keepme.txt", b"hello world", age_days=1)
    _write_file(tmp_path / "stale.log", b"log\n", age_days=40)

    result = _analyze(tmp_path)
    tiers = [i["tier"] for i in result["items"]]
    rank = {TIER_SAFE_DELETE: 0, TIER_REVIEW: 1, TIER_KEEP: 2}
    ranks = [rank[t] for t in tiers]

    assert ranks == sorted(ranks)
    assert set(tiers) <= set(rank)


def test_archive_with_different_folder_contents_is_review_only(tmp_path):
    with zipfile.ZipFile(tmp_path / "sdk.zip", "w") as z:
        z.writestr("only-in-zip.txt", b"keep me")
    _set_age_days(tmp_path / "sdk.zip", 10)
    _write_file(tmp_path / "sdk" / "other.txt", b"hello", age_days=10)

    item = _by_rel(_analyze(tmp_path))["sdk.zip"]

    assert item["tier"] == TIER_REVIEW
    assert "not verified" in _reasons(item)


def test_old_untitled_pdf_is_not_a_screenshot(tmp_path):
    _write_file(tmp_path / "Untitled design.pdf", b"%PDF", age_days=90)

    assert "Old screenshot" not in _reasons(_by_rel(_analyze(tmp_path))["Untitled design.pdf"])


# --------------------------------------------------------------------------
# stale folders are one row; empty folders inside projects are ignored
# --------------------------------------------------------------------------
def _big_old_folder(tmp_path: Path, age_days: float = 200) -> Path:
    folder = _make_dir(tmp_path / "old-footage", age_days=age_days)
    for name in ("a.bin", "b.bin"):
        _write_file(folder / name, name.encode() * 1_100_000, age_days=age_days)
    return folder


def test_old_big_folder_is_flagged_once_not_per_file(tmp_path):
    _big_old_folder(tmp_path)
    cfg = CleanupConfig(recursive=True, large_file_mb=1)
    items = _by_rel(_analyze(tmp_path, cfg))

    assert items["old-footage"]["tier"] == TIER_REVIEW
    assert "Large & stale folder" in _reasons(items["old-footage"])
    assert "2 files" in _reasons(items["old-footage"])
    for name in ("a.bin", "b.bin"):  # the files are not also listed one by one
        assert items[f"old-footage/{name}"]["tier"] == TIER_KEEP


def test_folder_with_one_recent_file_is_not_flagged(tmp_path):
    folder = _big_old_folder(tmp_path)
    _write_file(folder / "new.txt", b"hi", age_days=1)
    cfg = CleanupConfig(recursive=True, large_file_mb=1)
    items = _by_rel(_analyze(tmp_path, cfg))

    assert "old-footage" not in items  # no folder row
    assert items["old-footage/a.bin"]["tier"] == TIER_REVIEW  # files still flagged


def test_only_the_topmost_stale_folder_is_flagged(tmp_path):
    outer = _big_old_folder(tmp_path)
    inner = _make_dir(outer / "inner", age_days=200)
    _write_file(inner / "c.bin", b"c" * 1_100_000, age_days=200)
    cfg = CleanupConfig(recursive=True, large_file_mb=1)
    items = _by_rel(_analyze(tmp_path, cfg))

    assert "Large & stale folder" in _reasons(items["old-footage"])
    assert "old-footage/inner" not in items  # no second row for the nested folder


def test_empty_folder_inside_a_project_is_ignored(tmp_path):
    project = _make_dir(tmp_path / "app", age_days=90)
    _write_file(project / "build.gradle.kts", b"", age_days=90)
    _make_dir(project / "build" / "out", age_days=90)
    _make_dir(tmp_path / "plain-empty", age_days=90)
    items = _by_rel(_analyze(tmp_path))

    assert items["app/build/out"]["tier"] == TIER_KEEP
    assert items["plain-empty"]["tier"] == TIER_REVIEW
