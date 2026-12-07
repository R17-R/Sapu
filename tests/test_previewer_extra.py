"""Extra tests for backend.previewer (T08)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from backend.previewer import (
    classify_preview_kind,
    get_preview_metadata,
    guess_mime,
    render_first_page,
    resolve_preview_target,
)


@pytest.mark.parametrize(
    "name,expected",
    [
        ("photo.jpg", "image"),
        ("photo.png", "image"),
        ("clip.mp4", "video"),
        ("clip.mkv", "video"),
        ("song.mp3", "audio"),
        ("doc.pdf", "pdf"),
        ("letter.docx", "word"),
        ("letter.doc", "word"),
        ("deck.pptx", "ppt"),
        ("notes.txt", "text"),
        ("data.json", "text"),
        ("archive.zip", "unsupported"),
    ],
)
def test_classify_preview_kind(name, expected):
    assert classify_preview_kind(Path(name)) == expected


@pytest.mark.parametrize(
    "name,expected",
    [
        ("clip.mp4", "video/mp4"),
        ("doc.pdf", "application/pdf"),
    ],
)
def test_guess_mime(name, expected):
    assert guess_mime(Path(name)) == expected


def test_resolve_preview_target_inside_root(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    f = root / "a.txt"
    f.write_text("hello", encoding="utf-8")

    result = resolve_preview_target(str(root), str(f))
    assert isinstance(result, Path)
    assert result.resolve() == f.resolve()


def test_resolve_preview_target_outside_root_raises(tmp_path):
    root = tmp_path / "root"
    other = tmp_path / "other"
    root.mkdir()
    other.mkdir()
    f = other / "a.txt"
    f.write_text("hello", encoding="utf-8")

    with pytest.raises(HTTPException) as exc:
        resolve_preview_target(str(root), str(f))
    assert exc.value.status_code == 403


def test_resolve_preview_target_folder_raises(tmp_path):
    root = tmp_path / "root"
    sub = root / "sub"
    sub.mkdir(parents=True)

    with pytest.raises(HTTPException) as exc:
        resolve_preview_target(str(root), str(sub))
    assert exc.value.status_code == 404


def test_get_preview_metadata_text_snippet(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    f = root / "notes.txt"
    f.write_text("first line of content", encoding="utf-8")

    info = get_preview_metadata(str(root), str(f))
    assert info["kind"] == "text"
    assert info["text_snippet"] is not None
    assert "first line of content" in info["text_snippet"]
    assert info["truncated"] is False


def test_get_preview_metadata_large_text_is_truncated(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    f = root / "big.txt"
    f.write_text("x" * 20000, encoding="utf-8")

    info = get_preview_metadata(str(root), str(f))
    assert info["kind"] == "text"
    assert info["truncated"] is True


def test_render_first_page_docx_png_and_cache(tmp_path):
    docx = pytest.importorskip("docx")

    root = tmp_path / "root"
    root.mkdir()
    p = root / "doc.docx"
    d = docx.Document()
    d.add_paragraph("Hello")
    d.save(str(p))

    cache_dir = tmp_path / "cache"
    png_bytes, meta = render_first_page(str(root), str(p), cache_dir=cache_dir, allow_com=False)
    assert png_bytes.startswith(b"\x89PNG")
    assert isinstance(meta, dict)

    png_bytes2, meta2 = render_first_page(str(root), str(p), cache_dir=cache_dir, allow_com=False)
    assert png_bytes2 == png_bytes
    assert meta2 == meta

    pngs = list(cache_dir.glob("*.png"))
    metas = list(cache_dir.glob("*.meta.json"))
    assert len(pngs) == 1
    assert len(metas) == 1
    assert json.loads(metas[0].read_text(encoding="utf-8")) == meta


def test_render_first_page_txt_raises_400(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    f = root / "notes.txt"
    f.write_text("hello", encoding="utf-8")

    with pytest.raises(HTTPException) as exc:
        render_first_page(str(root), str(f), cache_dir=tmp_path / "cache", allow_com=False)
    assert exc.value.status_code == 400
