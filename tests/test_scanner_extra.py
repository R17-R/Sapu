"""Extra tests for backend.scanner: path validation and recursive/non-recursive scanning."""
from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes

import pytest

from backend.config import CleanupConfig
from backend.scanner import scan_directory, validate_scan_path


def _set_age_days(path, days):
    ts = time.time() - days * 86400.0
    os.utime(path, (ts, ts))
    if sys.platform == "win32":
        win_epoch_offset = 116444736000000000
        ft_val = int(ts * 10000000) + win_epoch_offset
        ft = wintypes.FILETIME(ft_val & 0xFFFFFFFF, ft_val >> 32)
        handle = ctypes.windll.kernel32.CreateFileW(str(path), 0x0100, 0x07, None, 3, 0x02000000, None)
        if handle != -1:
            try:
                ctypes.windll.kernel32.SetFileTime(handle, ctypes.byref(ft), ctypes.byref(ft), ctypes.byref(ft))
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)


def _norm_rel(rel: str) -> str:
    return rel.replace("\\", "/")


@pytest.fixture
def tree(tmp_path):
    """a.txt(10), B.PDF(20), sub/c.txt(30), sub/deeper/d.txt(40), .hidden.txt(5), emptydir/"""
    (tmp_path / "a.txt").write_bytes(b"a" * 10)
    (tmp_path / "B.PDF").write_bytes(b"b" * 20)

    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "c.txt").write_bytes(b"c" * 30)
    deeper = sub / "deeper"
    deeper.mkdir()
    (deeper / "d.txt").write_bytes(b"d" * 40)

    (tmp_path / ".hidden.txt").write_bytes(b"h" * 5)
    (tmp_path / "emptydir").mkdir()
    return tmp_path


# ---------------------------------------------------------------- validate_scan_path


@pytest.mark.parametrize("bad", ["", "   ", "\t", "\n"])
def test_validate_scan_path_rejects_empty(bad):
    with pytest.raises(ValueError):
        validate_scan_path(bad)


def test_validate_scan_path_rejects_missing_folder(tmp_path):
    missing = tmp_path / "does_not_exist_anywhere"
    with pytest.raises(ValueError):
        validate_scan_path(str(missing))


def test_validate_scan_path_rejects_file(tmp_path):
    f = tmp_path / "plain.txt"
    f.write_bytes(b"hello")
    with pytest.raises(ValueError):
        validate_scan_path(str(f))


def test_validate_scan_path_rejects_protected_system_folder():
    candidates = [os.environ.get("SystemRoot", r"C:\Windows"), r"C:\Windows"]
    for cand in candidates:
        if cand and os.path.isdir(cand):
            with pytest.raises(ValueError):
                validate_scan_path(cand)
            return
    pytest.skip("no Windows system folder available on this machine")


def test_validate_scan_path_returns_resolved_path(tmp_path):
    resolved = validate_scan_path(str(tmp_path))
    assert resolved.is_dir()
    assert str(resolved) == str(tmp_path.resolve())


def test_validate_scan_path_strips_whitespace(tmp_path):
    assert str(validate_scan_path(f"  {tmp_path}  ")) == str(tmp_path.resolve())


# ---------------------------------------------------------------- recursive scan


def test_recursive_lists_all_files_with_sizes(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tree, cfg)
    files = {_norm_rel(i.rel_path): i for i in result.items if not i.is_dir}
    assert set(files) == {"a.txt", "B.PDF", "sub/c.txt", "sub/deeper/d.txt"}
    assert files["a.txt"].size_bytes == 10
    assert files["B.PDF"].size_bytes == 20
    assert files["sub/c.txt"].size_bytes == 30
    assert files["sub/deeper/d.txt"].size_bytes == 40


def test_recursive_extension_is_lowercase(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tree, cfg)
    files = {_norm_rel(i.rel_path): i for i in result.items if not i.is_dir}
    assert files["B.PDF"].extension == ".pdf"
    assert files["a.txt"].extension == ".txt"


def test_recursive_depth_increases_with_nesting(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tree, cfg)
    files = {_norm_rel(i.rel_path): i for i in result.items if not i.is_dir}
    assert files["a.txt"].depth == 0
    assert files["sub/c.txt"].depth == 1
    assert files["sub/deeper/d.txt"].depth == 2
    assert files["a.txt"].depth < files["sub/c.txt"].depth < files["sub/deeper/d.txt"].depth


def test_recursive_parent_dir_points_to_containing_folder(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tree, cfg)
    files = {_norm_rel(i.rel_path): i for i in result.items if not i.is_dir}
    root_str = str(tree.resolve())
    assert files["a.txt"].parent_dir == root_str
    assert _norm_rel(files["sub/c.txt"].parent_dir) == _norm_rel(str(tree.resolve() / "sub"))


def test_recursive_reports_subfolders(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tree, cfg)
    folder_rels = {_norm_rel(f.rel_path): f for f in result.folders}
    assert "sub" in folder_rels
    assert "sub/deeper" in folder_rels
    assert "emptydir" in folder_rels


def test_recursive_marks_empty_folder_empty(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tree, cfg)
    folder_rels = {_norm_rel(f.rel_path): f for f in result.folders}
    assert folder_rels["emptydir"].is_empty is True
    assert folder_rels["emptydir"].file_count == 0
    assert folder_rels["emptydir"].dir_count == 0
    assert folder_rels["sub"].is_empty is False


def test_recursive_folder_sizes_aggregate(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tree, cfg)
    folder_rels = {_norm_rel(f.rel_path): f for f in result.folders}
    assert folder_rels["sub"].size_bytes == 70
    assert folder_rels["sub/deeper"].size_bytes == 40


def test_recursive_include_hidden_false_excludes_dotfile(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tree, cfg)
    rels = {_norm_rel(i.rel_path) for i in result.items}
    assert ".hidden.txt" not in rels


def test_recursive_include_hidden_true_includes_dotfile(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=True)
    result = scan_directory(tree, cfg)
    files = {_norm_rel(i.rel_path): i for i in result.items if not i.is_dir}
    assert ".hidden.txt" in files
    assert files[".hidden.txt"].size_bytes == 5
    assert files[".hidden.txt"].is_hidden is True


# ---------------------------------------------------------------- non-recursive scan


def test_non_recursive_collapses_top_level_folders(tree):
    cfg = CleanupConfig(recursive=False, include_hidden=False)
    result = scan_directory(tree, cfg)
    items = {_norm_rel(i.rel_path): i for i in result.items}
    assert "sub" in items
    sub = items["sub"]
    assert sub.is_dir is True
    assert sub.size_bytes == 70
    assert sub.child_file_count == 2
    assert sub.child_dir_count == 1


def test_non_recursive_does_not_list_nested_files(tree):
    cfg = CleanupConfig(recursive=False, include_hidden=False)
    result = scan_directory(tree, cfg)
    rels = {_norm_rel(i.rel_path) for i in result.items}
    assert "sub/c.txt" not in rels
    assert "sub/deeper/d.txt" not in rels
    assert rels == {"a.txt", "B.PDF", "sub", "emptydir"}


def test_non_recursive_lists_top_level_files(tree):
    cfg = CleanupConfig(recursive=False, include_hidden=False)
    result = scan_directory(tree, cfg)
    files = {_norm_rel(i.rel_path): i for i in result.items if not i.is_dir}
    assert files["a.txt"].size_bytes == 10
    assert files["B.PDF"].size_bytes == 20
    assert files["B.PDF"].extension == ".pdf"


def test_non_recursive_include_hidden_true_includes_dotfile(tree):
    cfg = CleanupConfig(recursive=False, include_hidden=True)
    result = scan_directory(tree, cfg)
    rels = {_norm_rel(i.rel_path) for i in result.items}
    assert ".hidden.txt" in rels


def test_non_recursive_empty_folder_summary(tree):
    cfg = CleanupConfig(recursive=False, include_hidden=False)
    result = scan_directory(tree, cfg)
    folder_rels = {_norm_rel(f.rel_path): f for f in result.folders}
    assert folder_rels["emptydir"].is_empty is True
    assert folder_rels["emptydir"].file_count == 0


# ---------------------------------------------------------------- timestamps


def test_every_item_has_non_negative_age_and_consistent_effective_ts(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=True)
    result = scan_directory(tree, cfg)
    assert result.items
    for item in result.items:
        assert item.age_days >= 0
        assert item.effective_ts == max(item.created_ts, item.modified_ts)


def test_aged_file_reports_positive_age(tmp_path):
    f = tmp_path / "old.txt"
    f.write_bytes(b"x" * 4)
    _set_age_days(f, 30)
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tmp_path, cfg)
    item = next(i for i in result.items if i.name == "old.txt")
    assert item.age_days >= 29


def test_root_path_matches_resolved_tmp_path(tree):
    cfg = CleanupConfig(recursive=True, include_hidden=False)
    result = scan_directory(tree, cfg)
    assert result.root_path == str(tree.resolve())
    assert result.recursive is True


def test_scan_directory_accepts_path_object(tree):
    result = scan_directory(tree, CleanupConfig(recursive=True))
    assert result.root_path == str(tree.resolve())
