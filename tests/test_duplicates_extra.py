from __future__ import annotations

import pytest

from backend.config import CleanupConfig
from backend.recommender import TIER_SAFE_DELETE, _has_copy_suffix, analyze_scan, detect_exact_duplicates
from backend.scanner import scan_directory


def _write(path, data: bytes):
    path.write_bytes(data)


def test_three_identical_files_form_one_group_with_clean_canonical(tmp_path):
    payload = b"quarterly report contents" * 10
    _write(tmp_path / "report.pdf", payload)
    _write(tmp_path / "report (1).pdf", payload)
    _write(tmp_path / "Copy of report.pdf", payload)

    result = scan_directory(str(tmp_path), CleanupConfig(recursive=True))
    dup_map, groups = detect_exact_duplicates(result.items)

    assert len(groups) == 1
    group = groups[0]
    assert group["canonical_rel_path"] == "report.pdf"
    assert group["duplicate_count"] == 2
    assert group["reclaimable_bytes"] == 2 * len(payload)
    assert sorted(group["duplicates"]) == ["Copy of report.pdf", "report (1).pdf"]
    assert len(dup_map) == 2


def test_zero_byte_files_are_never_grouped(tmp_path):
    _write(tmp_path / "empty_a.txt", b"")
    _write(tmp_path / "empty_b.txt", b"")
    _write(tmp_path / "empty_c.txt", b"")

    result = scan_directory(str(tmp_path), CleanupConfig(recursive=True))
    dup_map, groups = detect_exact_duplicates(result.items)

    assert groups == []
    assert dup_map == {}


def test_same_size_different_content_is_not_grouped(tmp_path):
    _write(tmp_path / "a.bin", b"A" * 512)
    _write(tmp_path / "b.bin", b"B" * 512)

    result = scan_directory(str(tmp_path), CleanupConfig(recursive=True))
    dup_map, groups = detect_exact_duplicates(result.items)

    assert groups == []
    assert dup_map == {}


def test_groups_sorted_by_reclaimable_bytes_descending(tmp_path):
    small = b"s" * 64
    big = b"b" * 4096
    _write(tmp_path / "small_a.bin", small)
    _write(tmp_path / "small_b.bin", small)
    _write(tmp_path / "small_c.bin", small)
    _write(tmp_path / "big_a.bin", big)
    _write(tmp_path / "big_b.bin", big)
    _write(tmp_path / "big_c.bin", big)

    result = scan_directory(str(tmp_path), CleanupConfig(recursive=True))
    _, groups = detect_exact_duplicates(result.items)

    assert len(groups) == 2
    reclaimable = [g["reclaimable_bytes"] for g in groups]
    assert reclaimable == sorted(reclaimable, reverse=True)
    assert reclaimable[0] == 2 * len(big)
    assert reclaimable[1] == 2 * len(small)


def test_analyze_scan_marks_duplicate_copies_safe_and_canonical_kept(tmp_path):
    payload = b"identical bytes" * 20
    _write(tmp_path / "report.pdf", payload)
    _write(tmp_path / "report (1).pdf", payload)
    _write(tmp_path / "Copy of report.pdf", payload)

    analysis = analyze_scan(
        scan_directory(str(tmp_path), CleanupConfig(recursive=True)),
        CleanupConfig(recursive=True),
    )

    by_rel = {item["rel_path"]: item for item in analysis["items"]}
    assert by_rel["report.pdf"]["duplicate_of"] is None
    for name in ("report (1).pdf", "Copy of report.pdf"):
        item = by_rel[name]
        assert item["tier"] == TIER_SAFE_DELETE
        assert item["duplicate_of"] == "report.pdf"
        assert any(r.startswith("Exact duplicate of") for r in item["reasons"])


def test_include_duplicates_false_disables_duplicate_detection(tmp_path):
    payload = b"same same same" * 8
    _write(tmp_path / "a.txt", payload)
    _write(tmp_path / "a (1).txt", payload)

    analysis = analyze_scan(
        scan_directory(str(tmp_path), CleanupConfig(recursive=True)),
        CleanupConfig(recursive=True, include_duplicates=False),
    )

    assert analysis["duplicate_groups"] == []
    for item in analysis["items"]:
        assert not any(r.startswith("Exact duplicate") for r in item["reasons"])


@pytest.mark.parametrize(
    "name,expected",
    [
        ("file (1)", True),
        ("file - Copy", True),
        ("file_copy2", True),
        ("Copy of file", True),
        ("file", False),
        ("copycat", False),
        ("report 2024", False),
    ],
)
def test_has_copy_suffix(name, expected):
    assert _has_copy_suffix(name) is expected
