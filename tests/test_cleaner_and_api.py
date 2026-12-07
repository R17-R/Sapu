from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.cleaner import delete_items, execute_organize, get_history, plan_organize
from backend.main import create_app


def test_delete_items_security_and_mocked_recycle(tmp_path: Path):
    target = tmp_path / "old.tmp"
    target.write_bytes(b"123456")
    outside = tmp_path.parent / "outside.txt"
    outside.write_bytes(b"keep")
    hist = tmp_path / "history.json"

    trashed: list[str] = []

    def fake_send2trash(p: str) -> None:
        trashed.append(p)
        Path(p).unlink()

    with patch("backend.cleaner.send2trash", side_effect=fake_send2trash):
        res = delete_items(
            str(tmp_path),
            [str(target), str(outside), str(tmp_path)],
            history_path=hist,
        )

    assert res["deleted_count"] == 1
    assert res["reclaimed_bytes"] == 6
    assert len(res["failed"]) == 2
    assert not target.exists()
    assert outside.exists()
    assert len(trashed) == 1

    records = get_history(hist)
    assert len(records) == 1
    assert records[0]["action"] == "recycle_bin"
    assert records[0]["reclaimed_bytes"] == 6


def test_organize_preview_and_execute_with_collision(tmp_path: Path):
    doc1 = tmp_path / "report.pdf"
    doc1.write_bytes(b"newpdf")
    img = tmp_path / "pic.jpg"
    img.write_bytes(b"jpgdata")
    # Pre-existing file in _Documents to trigger safe rename
    docs_dir = tmp_path / "_Documents"
    docs_dir.mkdir()
    (docs_dir / "report.pdf").write_bytes(b"existing")

    # Nested file should be skipped by organizer
    sub = tmp_path / "Project"
    sub.mkdir()
    nested = sub / "readme.txt"
    nested.write_bytes(b"nested")

    hist = tmp_path / "history.json"
    req_items = [
        {"path": str(doc1), "category": "Documents"},
        {"path": str(img), "category": "Images"},
        {"path": str(nested), "category": "Documents"},
    ]

    plan = plan_organize(str(tmp_path), req_items)
    assert plan["move_count"] == 2
    assert plan["skipped_count"] == 1

    res = execute_organize(str(tmp_path), req_items, history_path=hist)
    assert res["moved_count"] == 2
    assert (docs_dir / "report (1).pdf").read_bytes() == b"newpdf"
    assert (tmp_path / "_Images" / "pic.jpg").read_bytes() == b"jpgdata"
    assert nested.exists()

    records = get_history(hist)
    assert len(records) == 1
    assert records[0]["action"] == "organize"


def test_api_end_to_end(tmp_path: Path):
    (tmp_path / "a.pdf").write_bytes(b"hello")
    (tmp_path / "a (1).pdf").write_bytes(b"hello")

    app = create_app()
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/api/presets").status_code == 200

    scan_resp = client.post("/api/scan", json={"path": str(tmp_path)})
    assert scan_resp.status_code == 200
    data = scan_resp.json()
    assert data["summary"]["duplicate_groups_count"] == 1
    assert data["summary"]["safe_delete_count"] == 1

    bad_scan = client.post("/api/scan", json={"path": r"C:\Windows"})
    assert bad_scan.status_code == 400
