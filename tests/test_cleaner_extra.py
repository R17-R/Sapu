from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend import cleaner
from backend.categorizer import CATEGORY_DOCUMENTS, CATEGORY_IMAGES, CATEGORY_TEMP
from backend.cleaner import delete_items, execute_organize, get_history, plan_organize


def _write(path: Path, content: str = "x" * 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture()
def hist(tmp_path) -> Path:
    return tmp_path / "history.json"


# ---------------------------------------------------------------- plan_organize


def test_plan_organize_plans_top_level_files(tmp_path):
    root = tmp_path / "root"
    _write(root / "a.txt")
    _write(root / "b.png")

    plan = plan_organize(str(root), [
        {"path": str(root / "a.txt"), "category": CATEGORY_DOCUMENTS},
        {"path": str(root / "b.png"), "category": CATEGORY_IMAGES},
    ])

    assert plan["move_count"] == 2
    assert plan["skipped_count"] == 0
    by_name = {m["name"]: m for m in plan["moves"]}
    assert Path(by_name["a.txt"]["dst"]).parent == root / "_Documents"
    assert Path(by_name["a.txt"]["dst"]).name == "a.txt"
    assert Path(by_name["b.png"]["dst"]).parent == root / "_Images"
    assert Path(by_name["b.png"]["dst"]).name == "b.png"


def test_plan_organize_skips_file_in_subfolder(tmp_path):
    root = tmp_path / "root"
    _write(root / "sub" / "c.txt")

    plan = plan_organize(str(root), [
        {"path": str(root / "sub" / "c.txt"), "category": CATEGORY_DOCUMENTS},
    ])

    assert plan["move_count"] == 0
    assert plan["skipped_count"] == 1
    assert "subfolder" in plan["skipped"][0]["reason"].lower()


def test_plan_organize_skips_folder_path(tmp_path):
    root = tmp_path / "root"
    (root / "myfolder").mkdir(parents=True)

    plan = plan_organize(str(root), [
        {"path": str(root / "myfolder"), "category": CATEGORY_DOCUMENTS},
    ])

    assert plan["move_count"] == 0
    assert plan["skipped_count"] == 1


def test_plan_organize_skips_temp_category(tmp_path):
    root = tmp_path / "root"
    _write(root / "junk.tmp")

    plan = plan_organize(str(root), [
        {"path": str(root / "junk.tmp"), "category": CATEGORY_TEMP},
    ])

    assert plan["move_count"] == 0
    assert plan["skipped_count"] == 1


def test_plan_organize_skips_file_already_in_target_folder(tmp_path):
    root = tmp_path / "root"
    _write(root / "_Documents" / "a.txt")

    plan = plan_organize(str(root), [
        {"path": str(root / "_Documents" / "a.txt"), "category": CATEGORY_DOCUMENTS},
    ])

    assert plan["move_count"] == 0
    assert plan["skipped_count"] == 1


def test_plan_organize_avoids_existing_destination_name(tmp_path):
    root = tmp_path / "root"
    _write(root / "_Documents" / "a.txt", "existing")
    _write(root / "a.txt", "new")

    plan = plan_organize(str(root), [
        {"path": str(root / "a.txt"), "category": CATEGORY_DOCUMENTS},
    ])

    assert plan["move_count"] == 1
    assert Path(plan["moves"][0]["dst"]).name == "a (1).txt"
    assert Path(plan["moves"][0]["dst"]).parent == root / "_Documents"


def test_plan_organize_skips_path_outside_root(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    _write(outside)

    plan = plan_organize(str(root), [
        {"path": str(outside), "category": CATEGORY_DOCUMENTS},
    ])

    assert plan["move_count"] == 0
    assert plan["skipped_count"] == 1


# ---------------------------------------------------------------- execute_organize


def test_execute_organize_moves_files_and_writes_one_history_record(tmp_path, hist):
    root = tmp_path / "root"
    _write(root / "a.txt", "new")
    _write(root / "b.png", "img")
    _write(root / "_Documents" / "a.txt", "existing")

    result = execute_organize(
        str(root),
        [
            {"path": str(root / "a.txt"), "category": CATEGORY_DOCUMENTS},
            {"path": str(root / "b.png"), "category": CATEGORY_IMAGES},
        ],
        history_path=hist,
    )

    assert result["moved_count"] == 2
    assert result["failed"] == []
    assert (root / "_Documents" / "a (1).txt").read_text(encoding="utf-8") == "new"
    assert (root / "_Documents" / "a.txt").read_text(encoding="utf-8") == "existing"
    assert (root / "_Images" / "b.png").exists()
    assert not (root / "a.txt").exists()
    assert not (root / "b.png").exists()

    history = get_history(hist)
    assert len(history) == 1
    assert history[0]["action"] == "organize"
    assert history[0]["count"] == 2


def test_execute_organize_never_overwrites_existing_destination(tmp_path, hist):
    root = tmp_path / "root"
    _write(root / "_Documents" / "a.txt", "existing")
    _write(root / "_Documents" / "a (1).txt", "already renamed")
    _write(root / "a.txt", "new")

    result = execute_organize(
        str(root),
        [{"path": str(root / "a.txt"), "category": CATEGORY_DOCUMENTS}],
        history_path=hist,
    )

    assert result["moved_count"] == 1
    assert (root / "_Documents" / "a.txt").read_text(encoding="utf-8") == "existing"
    assert (root / "_Documents" / "a (1).txt").read_text(encoding="utf-8") == "already renamed"
    assert (root / "_Documents" / "a (2).txt").read_text(encoding="utf-8") == "new"


# ---------------------------------------------------------------- delete_items


def test_delete_items_removes_file_and_reports_stats(tmp_path, hist):
    root = tmp_path / "root"
    root.mkdir()
    f = _write(root / "junk.tmp", "y" * 42)
    size = f.stat().st_size

    result = delete_items(str(root), [str(f)], history_path=hist)

    assert result["deleted_count"] == 1
    assert result["reclaimed_bytes"] == size
    assert not f.exists()
    assert result["failed"] == []

    history = get_history(hist)
    assert len(history) == 1
    assert history[0]["action"] == "recycle_bin"
    assert history[0]["count"] == 1
    assert history[0]["reclaimed_bytes"] == size


def test_delete_items_rejects_outside_path_and_root_itself(tmp_path, hist):
    root = tmp_path / "root"
    root.mkdir()
    inside = _write(root / "inside.txt")
    outside = _write(tmp_path / "outside.txt")

    result = delete_items(str(root), [str(outside), str(root)], history_path=hist)

    assert result["deleted_count"] == 0
    assert len(result["failed"]) == 2
    assert inside.exists()
    assert outside.exists()
    assert root.exists()


def test_delete_items_reports_missing_file_as_failed(tmp_path, hist):
    root = tmp_path / "root"
    root.mkdir()
    missing = root / "gone.txt"

    result = delete_items(str(root), [str(missing)], history_path=hist)

    assert result["deleted_count"] == 0
    assert len(result["failed"]) == 1
    assert "no longer exists" in result["failed"][0]["error"].lower()


def test_delete_items_deduplicates_paths(tmp_path, hist):
    root = tmp_path / "root"
    root.mkdir()
    f = _write(root / "dup.txt")

    result = delete_items(str(root), [str(f), str(f), str(f)], history_path=hist)

    assert result["deleted_count"] == 1
    assert len(result["deleted"]) == 1


def test_delete_items_measures_folder_recursively(tmp_path, hist):
    root = tmp_path / "root"
    folder = root / "nested"
    _write(folder / "one.txt", "a" * 10)
    _write(folder / "sub" / "two.txt", "b" * 20)
    expected = (folder / "one.txt").stat().st_size + (folder / "sub" / "two.txt").stat().st_size

    result = delete_items(str(root), [str(folder)], history_path=hist)

    assert result["deleted_count"] == 1
    assert result["reclaimed_bytes"] == expected
    assert not folder.exists()


def test_delete_items_history_is_newest_first_and_capped_at_200(tmp_path, hist):
    root = tmp_path / "root"
    root.mkdir()
    f1 = _write(root / "one.txt")
    f2 = _write(root / "two.txt")

    delete_items(str(root), [str(f1)], history_path=hist)
    delete_items(str(root), [str(f2)], history_path=hist)

    history = get_history(hist)
    assert len(history) == 2
    assert history[0]["items"][0]["rel_path"] == "two.txt"
    assert history[1]["items"][0]["rel_path"] == "one.txt"

    for i in range(205):
        cleaner._append_history(hist, {"id": f"x-{i}", "action": "recycle_bin"})

    history = get_history(hist)
    assert len(history) == 200
    assert history[0]["id"] == "x-204"
