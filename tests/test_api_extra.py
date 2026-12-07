"""API endpoint tests for the Sapu PC FastAPI backend (task T06)."""
from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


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


@pytest.fixture()
def client():
    return TestClient(create_app())


@pytest.fixture()
def sample_tree(tmp_path):
    """A small deterministic folder tree inside tmp_path."""
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "b.log").write_text("log line", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "c.txt").write_text("nested", encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------- health / presets


def test_health_endpoint(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_presets_endpoint_shape(client):
    resp = client.get("/api/presets")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data["presets"], list)
    assert data["default_config"]["recursive"] is True


def test_index_serves_frontend_html(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "<title>Sapu PC</title>" in resp.text


# ---------------------------------------------------------------- scan


def test_scan_lists_files_and_summary(client, sample_tree):
    resp = client.post("/api/scan", json={"path": str(sample_tree)})
    assert resp.status_code == 200
    data = resp.json()
    assert data["root_path"] == str(sample_tree)
    names = sorted(Path(item["path"]).name for item in data["items"])
    assert names == ["a.txt", "b.log", "c.txt"]
    assert data["summary"]["total_files"] == 3
    assert [Path(f["path"]).name for f in data["folders"]] == ["sub"]


def test_scan_missing_folder_returns_400(client, tmp_path):
    missing = tmp_path / "does-not-exist"
    resp = client.post("/api/scan", json={"path": str(missing)})
    assert resp.status_code == 400


def test_scan_protected_system_folder_returns_400(client):
    resp = client.post("/api/scan", json={"path": "C:\\Windows"})
    assert resp.status_code == 400


def test_scan_config_installer_age_days_zero_is_rejected(client, tmp_path):
    resp = client.post(
        "/api/scan",
        json={"path": str(tmp_path), "config": {"installer_age_days": 0}},
    )
    assert resp.status_code == 422


def test_scan_recursive_false_only_top_level(client, sample_tree):
    resp = client.post(
        "/api/scan",
        json={"path": str(sample_tree), "config": {"recursive": False}},
    )
    assert resp.status_code == 200
    data = resp.json()
    names = {Path(item["path"]).name for item in data["items"]}
    assert "a.txt" in names
    assert "c.txt" not in names


# ---------------------------------------------------------------- delete


def test_delete_empty_paths_returns_400(client, tmp_path):
    resp = client.post("/api/delete", json={"root_path": str(tmp_path), "paths": []})
    assert resp.status_code == 400


def test_delete_removes_file(client, tmp_path):
    target = tmp_path / "gone.txt"
    target.write_text("bye", encoding="utf-8")
    resp = client.post(
        "/api/delete",
        json={"root_path": str(tmp_path), "paths": [str(target)]},
    )
    assert resp.status_code == 200
    assert resp.json()["deleted_count"] == 1
    assert not target.exists()


# ---------------------------------------------------------------- organize


def test_organize_preview_move_count(client, tmp_path):
    top_level = tmp_path / "a.txt"
    top_level.write_text("doc", encoding="utf-8")
    _set_age_days(top_level, 30)
    resp = client.post(
        "/api/organize/preview",
        json={
            "root_path": str(tmp_path),
            "items": [{"path": str(top_level), "category": "Documents"}],
        },
    )
    assert resp.status_code == 200
    assert resp.json()["move_count"] == 1


# ---------------------------------------------------------------- preview info


def test_preview_info_outside_root_is_rejected(client, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    resp = client.get(
        "/api/preview/info",
        params={"root_path": str(root), "path": str(outside)},
    )
    # The previewer refuses paths outside the scan root with HTTP 403.
    assert resp.status_code == 403


def test_preview_info_small_text_file(client, tmp_path):
    target = tmp_path / "note.txt"
    target.write_text("short note", encoding="utf-8")
    resp = client.get(
        "/api/preview/info",
        params={"root_path": str(tmp_path), "path": str(target)},
    )
    assert resp.status_code == 200
    assert resp.json()["kind"] == "text"


# ---------------------------------------------------------------- reveal / open-file


def test_reveal_missing_path_returns_400(client, tmp_path):
    missing = tmp_path / "nope.txt"
    resp = client.post("/api/reveal", json={"path": str(missing)})
    assert resp.status_code == 400


def test_open_file_outside_root_is_rejected(client, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    resp = client.post(
        "/api/open-file",
        json={"root_path": str(root), "path": str(outside)},
    )
    # resolve_preview_target refuses paths outside the root with HTTP 403.
    assert resp.status_code == 403


# ---------------------------------------------------------------- history


def test_history_returns_records_list(client):
    resp = client.get("/api/history")
    assert resp.status_code == 200
    assert isinstance(resp.json()["records"], list)
