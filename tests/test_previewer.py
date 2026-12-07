from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from docx import Document
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation

from backend.main import create_app
from backend.previewer import render_first_page


def test_preview_security_blocks_outside_root(tmp_path: Path):
    root = tmp_path / "scan_root"
    root.mkdir()
    outside = tmp_path / "secret.png"
    Image.new("RGB", (20, 20), "red").save(outside)

    client = TestClient(create_app())
    r1 = client.get("/api/preview/info", params={"root_path": str(root), "path": str(outside)})
    r2 = client.get("/api/preview/media", params={"root_path": str(root), "path": str(outside)})
    r3 = client.get("/api/preview/first-page", params={"root_path": str(root), "path": str(outside)})

    assert r1.status_code == 403
    assert r2.status_code == 403
    assert r3.status_code == 403


def test_media_info_and_range_streaming(tmp_path: Path):
    img_path = tmp_path / "photo.png"
    Image.new("RGB", (40, 30), "blue").save(img_path)

    vid_path = tmp_path / "clip.mp4"
    vid_bytes = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    vid_path.write_bytes(vid_bytes)

    aud_path = tmp_path / "song.mp3"
    aud_path.write_bytes(b"ID3" + b"\x00" * 50)

    client = TestClient(create_app())

    info_img = client.get("/api/preview/info", params={"root_path": str(tmp_path), "path": str(img_path)})
    assert info_img.status_code == 200
    assert info_img.json()["kind"] == "image"

    media_img = client.get("/api/preview/media", params={"root_path": str(tmp_path), "path": str(img_path)})
    assert media_img.status_code == 200
    assert media_img.headers["content-type"].startswith("image/png")
    assert media_img.content.startswith(b"\x89PNG")

    info_vid = client.get("/api/preview/info", params={"root_path": str(tmp_path), "path": str(vid_path)})
    assert info_vid.status_code == 200
    assert info_vid.json()["kind"] == "video"
    assert info_vid.json()["browser_playable"] is True

    range_resp = client.get(
        "/api/preview/media",
        params={"root_path": str(tmp_path), "path": str(vid_path)},
        headers={"Range": "bytes=5-14"},
    )
    assert range_resp.status_code == 206
    assert range_resp.headers["accept-ranges"] == "bytes"
    assert range_resp.headers["content-range"] == f"bytes 5-14/{len(vid_bytes)}"
    assert range_resp.content == vid_bytes[5:15]

    info_aud = client.get("/api/preview/info", params={"root_path": str(tmp_path), "path": str(aud_path)})
    assert info_aud.status_code == 200
    assert info_aud.json()["kind"] == "audio"


def test_pdf_word_ppt_first_page_previews(tmp_path: Path):
    # 1. Create a real 2-page PDF
    pdf_path = tmp_path / "sample.pdf"
    p1 = Image.new("RGB", (200, 260), "white")
    p2 = Image.new("RGB", (200, 260), "gray")
    p1.save(pdf_path, "PDF", save_all=True, append_images=[p2])

    # 2. Create a real .docx
    docx_path = tmp_path / "memo.docx"
    doc = Document()
    doc.add_heading("Quarterly Review", level=1)
    doc.add_paragraph("First page summary text for preview test.")
    doc.save(docx_path)

    # 3. Create a real 2-slide .pptx
    pptx_path = tmp_path / "deck.pptx"
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[0])
    s1.shapes.title.text = "Welcome Deck"
    s1.placeholders[1].text = "Slide one subtitle"
    prs.slides.add_slide(prs.slide_layouts[1])
    prs.save(pptx_path)

    cache_dir = tmp_path / "cache"

    # PDF rendering via pypdfium2
    pdf_png, pdf_meta = render_first_page(str(tmp_path), str(pdf_path), cache_dir=cache_dir)
    assert pdf_png.startswith(b"\x89PNG")
    assert pdf_meta["page_count"] == 2
    assert pdf_meta["method"] == "pdfium"

    # Word & PPT fallback rendering (allow_com=False)
    doc_png, doc_meta = render_first_page(str(tmp_path), str(docx_path), cache_dir=cache_dir, allow_com=False)
    assert doc_png.startswith(b"\x89PNG")
    assert doc_meta["method"] == "docx_fallback"

    ppt_png, ppt_meta = render_first_page(str(tmp_path), str(pptx_path), cache_dir=cache_dir, allow_com=False)
    assert ppt_png.startswith(b"\x89PNG")
    assert ppt_meta["page_count"] == 2
    assert ppt_meta["method"] == "pptx_fallback"

    # API endpoint check for PDF
    client = TestClient(create_app())
    with patch("backend.previewer.DEFAULT_PREVIEW_CACHE_DIR", cache_dir):
        resp = client.get(
            "/api/preview/first-page",
            params={"root_path": str(tmp_path), "path": str(pdf_path)},
        )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.headers["x-page-count"] == "2"
    assert resp.content.startswith(b"\x89PNG")
