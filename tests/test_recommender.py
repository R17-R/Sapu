from __future__ import annotations

import zipfile
import ctypes
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

from backend.config import CleanupConfig
from backend.recommender import TIER_KEEP, TIER_REVIEW, TIER_SAFE_DELETE, analyze_scan
from backend.scanner import scan_directory


def _set_age_days(path: Path, days: float) -> None:
    ts = time.time() - days * 86400.0
    os.utime(path, (ts, ts))
    if sys.platform == "win32":
        # Update Windows creation time (st_birthtime) as well
        win_epoch_offset = 116444736000000000
        ft_val = int(ts * 10000000) + win_epoch_offset
        ft = wintypes.FILETIME(ft_val & 0xFFFFFFFF, ft_val >> 32)
        handle = ctypes.windll.kernel32.CreateFileW(
            str(path), 0x0100, 0x07, None, 3, 0x02000000, None
        )
        if handle != -1:
            try:
                ctypes.windll.kernel32.SetFileTime(handle, ctypes.byref(ft), ctypes.byref(ft), ctypes.byref(ft))
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)


def _by_rel(analysis: dict) -> dict[str, dict]:
    return {it["rel_path"].replace("\\", "/"): it for it in analysis["items"]}


def test_three_stage_duplicate_detection(tmp_path: Path):
    # Two exact duplicates + one different file with identical size and identical first/last 4KB
    head = b"A" * 5000
    tail = b"Z" * 5000
    orig = tmp_path / "report.pdf"
    dup = tmp_path / "report (1).pdf"
    same_size_diff_mid = tmp_path / "other.pdf"

    orig.write_bytes(head + b"MIDDLE_ONE" + tail)
    dup.write_bytes(head + b"MIDDLE_ONE" + tail)
    same_size_diff_mid.write_bytes(head + b"MIDDLE_TWO" + tail)

    res = scan_directory(tmp_path, CleanupConfig(recursive=True))
    analysis = analyze_scan(res, CleanupConfig(recursive=True))
    items = _by_rel(analysis)

    assert items["report.pdf"]["tier"] == TIER_KEEP
    assert items["report (1).pdf"]["tier"] == TIER_SAFE_DELETE
    assert items["report (1).pdf"]["duplicate_of"] == "report.pdf"
    assert items["other.pdf"]["tier"] == TIER_KEEP
    assert analysis["summary"]["duplicate_groups_count"] == 1


def test_installers_archives_temp_and_bundle_guard(tmp_path: Path):
    # Old installer in root -> safe_to_delete
    installer = tmp_path / "ChromeSetup.exe"
    installer.write_bytes(b"MZ" * 100)
    _set_age_days(installer, 45)

    # Generic portable exe in root -> review (not auto-safe)
    portable = tmp_path / "putty.exe"
    portable.write_bytes(b"MZ" * 100)
    _set_age_days(portable, 45)

    # Portable app folder with DLLs -> exe inside should be review, not safe_to_delete
    bundle = tmp_path / "PortableTool"
    bundle.mkdir()
    (bundle / "a.dll").write_bytes(b"dll")
    (bundle / "b.dll").write_bytes(b"dll")
    bundle_exe = bundle / "setup_helper.exe"
    bundle_exe.write_bytes(b"MZ")
    _set_age_days(bundle_exe, 45)

    # Extracted archive alongside non-empty matching folder -> safe_to_delete
    zip_file = tmp_path / "sdk-v2.zip"
    with zipfile.ZipFile(zip_file, "w") as z:
        z.writestr("lib.txt", b"content")
    _set_age_days(zip_file, 10)
    extracted = tmp_path / "sdk-v2"
    extracted.mkdir()
    (extracted / "lib.txt").write_bytes(b"content")

    # Partial download > 24h -> safe_to_delete
    part = tmp_path / "movie.mp4.crdownload"
    part.write_bytes(b"partial")
    _set_age_days(part, 2)

    # Old screenshot -> review
    shot = tmp_path / "Screenshot 2026-01-01.png"
    shot.write_bytes(b"png")
    _set_age_days(shot, 70)

    # Recent document -> keep
    recent = tmp_path / "notes.pdf"
    recent.write_bytes(b"pdf")

    cfg = CleanupConfig(recursive=True, include_duplicates=False)
    res = scan_directory(tmp_path, cfg)
    analysis = analyze_scan(res, cfg)
    items = _by_rel(analysis)

    assert items["ChromeSetup.exe"]["tier"] == TIER_SAFE_DELETE
    assert items["putty.exe"]["tier"] == TIER_REVIEW
    assert items["PortableTool/setup_helper.exe"]["tier"] == TIER_REVIEW
    assert items["sdk-v2.zip"]["tier"] == TIER_SAFE_DELETE
    assert items["movie.mp4.crdownload"]["tier"] == TIER_SAFE_DELETE
    assert items["Screenshot 2026-01-01.png"]["tier"] == TIER_REVIEW
    assert items["notes.pdf"]["tier"] == TIER_KEEP
