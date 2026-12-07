from __future__ import annotations

import hashlib
import io
import json
import mimetypes
import os
import re
import tempfile
import textwrap
import threading
import zipfile
from pathlib import Path
from typing import Any, Iterator

from fastapi import HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from PIL import Image, ImageDraw, ImageFont

from backend.config import is_protected_path
from backend.scanner import validate_scan_path

DEFAULT_PREVIEW_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "preview_cache"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".ico", ".tif", ".tiff"}
PILLOW_CONVERT_IMAGE_EXTS = {".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v", ".mkv", ".avi", ".wmv"}
BROWSER_SAFE_VIDEO_EXTS = {".mp4", ".webm", ".m4v", ".mov"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".aac", ".m4a", ".flac", ".opus", ".wma"}
BROWSER_SAFE_AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".aac", ".m4a", ".opus", ".flac"}
PDF_EXTS = {".pdf"}
WORD_EXTS = {".docx", ".doc"}
PPT_EXTS = {".pptx", ".ppt"}
TEXT_EXTS = {
    ".txt", ".md", ".csv", ".json", ".log", ".xml", ".yaml", ".yml",
    ".py", ".js", ".ts", ".html", ".css", ".ini", ".cfg", ".ps1", ".bat", ".sh",
}

EXTRA_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".wmv": "video/x-ms-wmv",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".aac": "audio/aac",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".wma": "audio/x-ms-wma",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".pdf": "application/pdf",
}

_com_lock = threading.Lock()


def resolve_preview_target(root_path: str, file_path: str) -> Path:
    """Validate that file_path is an existing regular file inside root_path."""
    resolved_root = validate_scan_path(root_path)
    target = Path(file_path).resolve()
    root_norm = os.path.normcase(str(resolved_root))
    target_norm = os.path.normcase(str(target))

    if os.path.commonpath([root_norm, target_norm]) != root_norm:
        raise HTTPException(status_code=403, detail="Preview path is outside scanned folder.")
    if is_protected_path(target):
        raise HTTPException(status_code=403, detail="Protected system path blocked.")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found for preview.")
    return target


def guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in EXTRA_MIME_TYPES:
        return EXTRA_MIME_TYPES[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def classify_preview_kind(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in PDF_EXTS:
        return "pdf"
    if ext in WORD_EXTS:
        return "word"
    if ext in PPT_EXTS:
        return "ppt"
    if ext in TEXT_EXTS:
        return "text"
    return "unsupported"


def get_preview_metadata(root_path: str, file_path: str) -> dict[str, Any]:
    """Return preview descriptor for the UI inspector."""
    target = resolve_preview_target(root_path, file_path)
    kind = classify_preview_kind(target)
    ext = target.suffix.lower()
    mime = guess_mime(target)
    st = target.stat()

    info: dict[str, Any] = {
        "path": str(target),
        "name": target.name,
        "extension": ext,
        "size_bytes": st.st_size,
        "kind": kind,
        "mime_type": mime,
        "browser_playable": True,
        "text_snippet": None,
    }

    if kind == "image":
        if ext in PILLOW_CONVERT_IMAGE_EXTS:
            info["needs_convert"] = True
    elif kind == "video":
        info["browser_playable"] = ext in BROWSER_SAFE_VIDEO_EXTS
    elif kind == "audio":
        info["browser_playable"] = ext in BROWSER_SAFE_AUDIO_EXTS
    elif kind == "text":
        try:
            with open(target, "rb") as f:
                raw = f.read(4096)
            info["text_snippet"] = raw.decode("utf-8", errors="replace")
            info["truncated"] = st.st_size > 4096
        except OSError:
            info["text_snippet"] = None

    return info


def _iter_file_range(path: Path, start: int, end: int, chunk_size: int = 262144) -> Iterator[bytes]:
    with open(path, "rb") as f:
        f.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            data = f.read(min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


def build_media_response(root_path: str, file_path: str, request: Request) -> Response:
    """Stream image/video/audio with HTTP Range (206 Partial Content) support."""
    target = resolve_preview_target(root_path, file_path)
    ext = target.suffix.lower()

    if ext in PILLOW_CONVERT_IMAGE_EXTS:
        with Image.open(target) as img:
            img.thumbnail((1600, 1600))
            buf = io.BytesIO()
            img.convert("RGBA").save(buf, format="PNG")
            return Response(content=buf.getvalue(), media_type="image/png")

    file_size = target.stat().st_size
    mime = guess_mime(target)
    range_header = request.headers.get("range")

    if file_size == 0:
        return Response(content=b"", media_type=mime, headers={"Accept-Ranges": "bytes"})

    if range_header:
        match = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
        if not match:
            raise HTTPException(status_code=416, detail="Invalid Range header.")
        start_str, end_str = match.groups()
        if start_str == "" and end_str == "":
            raise HTTPException(status_code=416, detail="Invalid Range header.")

        if start_str == "":
            suffix_len = int(end_str)
            start = max(0, file_size - suffix_len)
            end = file_size - 1
        else:
            start = int(start_str)
            end = int(end_str) if end_str else file_size - 1

        if start >= file_size or end < start:
            raise HTTPException(
                status_code=416,
                detail="Requested range not satisfiable.",
                headers={"Content-Range": f"bytes */{file_size}"},
            )
        end = min(end, file_size - 1)
        content_length = end - start + 1
        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Cache-Control": "no-store",
        }
        return StreamingResponse(
            _iter_file_range(target, start, end),
            status_code=206,
            media_type=mime,
            headers=headers,
        )

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(file_size),
        "Cache-Control": "no-store",
    }
    return StreamingResponse(
        _iter_file_range(target, 0, file_size - 1),
        status_code=200,
        media_type=mime,
        headers=headers,
    )


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
        if bold
        else [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]
    )
    for font_path in candidates:
        if os.path.exists(font_path):
            try:
                return ImageFont.truetype(font_path, size=size)
            except OSError:
                pass
    return ImageFont.load_default()


def _render_pdf_first_page(pdf_path: Path) -> tuple[bytes, int, str]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        page_count = len(doc)
        if page_count == 0:
            raise ValueError("PDF has 0 pages.")
        page = doc[0]
        bitmap = page.render(scale=2.0)
        pil_img = bitmap.to_pil()
        pil_img.thumbnail((1400, 1800))
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        return buf.getvalue(), page_count, "pdfium"
    finally:
        doc.close()


def _render_word_via_com(doc_path: Path) -> tuple[bytes, int, str]:
    import pythoncom
    import win32com.client

    with _com_lock:
        pythoncom.CoInitialize()
        word = None
        doc = None
        tmp_pdf = None
        try:
            word = win32com.client.DispatchEx("Word.Application")
            word.Visible = False
            word.DisplayAlerts = 0
            doc = word.Documents.Open(
                str(doc_path),
                ConfirmConversions=False,
                ReadOnly=True,
                AddToRecentFiles=False,
            )
            page_count = int(doc.ComputeStatistics(2))  # wdStatisticPages = 2
            fd, tmp_pdf_str = tempfile.mkstemp(suffix=".pdf")
            os.close(fd)
            tmp_pdf = Path(tmp_pdf_str)
            doc.ExportAsFixedFormat(
                OutputFileName=str(tmp_pdf),
                ExportFormat=17,  # wdExportFormatPDF
                OpenAfterExport=False,
                OptimizeFor=0,
                Range=3,  # wdExportFromTo
                From=1,
                To=1,
            )
            png_bytes, _, _ = _render_pdf_first_page(tmp_pdf)
            return png_bytes, max(1, page_count), "word_com"
        finally:
            if doc is not None:
                try:
                    doc.Close(SaveChanges=False)
                except Exception:
                    pass
            if word is not None:
                try:
                    word.Quit(SaveChanges=False)
                except Exception:
                    pass
            if tmp_pdf and tmp_pdf.exists():
                try:
                    tmp_pdf.unlink()
                except OSError:
                    pass
            pythoncom.CoUninitialize()


def _render_text_card_png(
    title: str,
    subtitle: str,
    lines: list[str],
    dark: bool = False,
    width: int = 880,
    height: int = 1120,
    embedded_img: Image.Image | None = None,
) -> bytes:
    bg = (22, 29, 41) if dark else (255, 255, 255)
    fg = (232, 238, 247) if dark else (24, 31, 42)
    muted = (147, 163, 186) if dark else (100, 116, 139)
    border = (42, 54, 75) if dark else (226, 232, 240)
    accent = (59, 130, 246)

    canvas = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, width - 1, height - 1], outline=border, width=2)
    draw.rectangle([0, 0, width, 8], fill=accent)

    font_title = _load_font(26, bold=True)
    font_sub = _load_font(15, bold=False)
    font_body = _load_font(17, bold=False)

    y = 34
    for wrapped in textwrap.wrap(title, width=48)[:2]:
        draw.text((40, y), wrapped, fill=fg, font=font_title)
        y += 34

    draw.text((40, y + 2), subtitle, fill=muted, font=font_sub)
    y += 34
    draw.line([(40, y), (width - 40, y)], fill=border, width=1)
    y += 22

    if embedded_img is not None:
        thumb = embedded_img.copy()
        thumb.thumbnail((width - 80, 320))
        canvas.paste(thumb, (40, y))
        y += thumb.height + 20

    max_y = height - 48
    wrap_cols = 76 if width >= 1000 else 66
    for raw_line in lines:
        if y >= max_y:
            break
        cleaned = raw_line.strip()
        if not cleaned:
            y += 12
            continue
        for sub_line in textwrap.wrap(cleaned, width=wrap_cols):
            if y >= max_y:
                break
            draw.text((40, y), sub_line, fill=fg, font=font_body)
            y += 24

    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    return buf.getvalue()


def _render_word_fallback(doc_path: Path) -> tuple[bytes, int | None, str]:
    ext = doc_path.suffix.lower()
    if ext == ".docx":
        import docx

        document = docx.Document(str(doc_path))
        lines: list[str] = []
        for para in document.paragraphs:
            txt = para.text.strip()
            if txt:
                lines.append(txt)
            if len(lines) >= 35:
                break
        if not lines and document.tables:
            for row in document.tables[0].rows[:10]:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                lines.append(" | ".join(cells))
        if not lines:
            lines = ["(Document contains no plain text on the first page)"]
        png = _render_text_card_png(
            title=doc_path.name,
            subtitle="Word Document — First Page Content Preview",
            lines=lines,
            dark=False,
        )
        return png, None, "docx_fallback"

    png = _render_text_card_png(
        title=doc_path.name,
        subtitle="Legacy Word (.doc) — Preview requires Microsoft Word",
        lines=["Unable to render legacy .doc binary format without Word COM."],
        dark=False,
    )
    return png, None, "doc_fallback"


def _render_ppt_via_com(ppt_path: Path) -> tuple[bytes, int, str]:
    import pythoncom
    import win32com.client

    with _com_lock:
        pythoncom.CoInitialize()
        ppt_app = None
        pres = None
        tmp_png = None
        try:
            ppt_app = win32com.client.DispatchEx("PowerPoint.Application")
            pres = ppt_app.Presentations.Open(
                str(ppt_path),
                ReadOnly=True,
                Untitled=False,
                WithWindow=False,
            )
            slide_count = int(pres.Slides.Count)
            if slide_count == 0:
                raise ValueError("Presentation has 0 slides.")
            fd, tmp_png_str = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            tmp_png = Path(tmp_png_str)
            pres.Slides(1).Export(str(tmp_png), "PNG", 1280, 720)
            return tmp_png.read_bytes(), slide_count, "powerpoint_com"
        finally:
            if pres is not None:
                try:
                    pres.Close()
                except Exception:
                    pass
            if ppt_app is not None:
                try:
                    ppt_app.Quit()
                except Exception:
                    pass
            if tmp_png and tmp_png.exists():
                try:
                    tmp_png.unlink()
                except OSError:
                    pass
            pythoncom.CoUninitialize()


def _render_ppt_fallback(ppt_path: Path) -> tuple[bytes, int | None, str]:
    ext = ppt_path.suffix.lower()
    if ext == ".pptx":
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        pres = Presentation(str(ppt_path))
        slide_count = len(pres.slides)
        lines: list[str] = []
        title = ppt_path.name
        embedded_img: Image.Image | None = None

        if slide_count > 0:
            slide = pres.slides[0]
            if slide.shapes.title and slide.shapes.title.text.strip():
                title = slide.shapes.title.text.strip()
            for shape in slide.shapes:
                if shape.has_text_frame:
                    for p in shape.text_frame.paragraphs:
                        t = p.text.strip()
                        if t and t != title:
                            lines.append(f"• {t}")
                elif shape.shape_type == MSO_SHAPE_TYPE.PICTURE and embedded_img is None:
                    try:
                        embedded_img = Image.open(io.BytesIO(shape.image.blob)).convert("RGB")
                    except Exception:
                        pass
            if not lines and embedded_img is None:
                lines = ["(Slide 1 contains graphical elements only)"]
        else:
            lines = ["(Presentation contains 0 slides)"]

        png = _render_text_card_png(
            title=title,
            subtitle=f"PowerPoint Slide 1 of {slide_count}",
            lines=lines,
            dark=True,
            width=1120,
            height=680,
            embedded_img=embedded_img,
        )
        return png, slide_count, "pptx_fallback"

    png = _render_text_card_png(
        title=ppt_path.name,
        subtitle="Legacy PowerPoint (.ppt) — Preview requires PowerPoint",
        lines=["Unable to render legacy .ppt binary format without PowerPoint COM."],
        dark=True,
        width=1120,
        height=680,
    )
    return png, None, "ppt_fallback"


def _prune_cache(cache_dir: Path, max_files: int = 300) -> None:
    try:
        pngs = sorted(cache_dir.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old_png in pngs[max_files:]:
            old_png.unlink(missing_ok=True)
            old_png.with_suffix(".meta.json").unlink(missing_ok=True)
    except OSError:
        pass


def render_first_page(
    root_path: str,
    file_path: str,
    cache_dir: Path | None = None,
    allow_com: bool = True,
) -> tuple[bytes, dict[str, Any]]:
    """Render (with caching) page 1 / slide 1 of a PDF, Word, or PowerPoint file to PNG."""
    target = resolve_preview_target(root_path, file_path)
    ext = target.suffix.lower()
    if ext not in (PDF_EXTS | WORD_EXTS | PPT_EXTS):
        raise HTTPException(status_code=400, detail="First-page preview is only for PDF, Word, and PowerPoint files.")

    cdir = cache_dir or DEFAULT_PREVIEW_CACHE_DIR
    cdir.mkdir(parents=True, exist_ok=True)

    st = target.stat()
    cache_key = hashlib.sha256(
        f"{target}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")
    ).hexdigest()[:24]
    cached_png = cdir / f"{cache_key}.png"
    cached_meta = cdir / f"{cache_key}.meta.json"

    if cached_png.exists() and cached_meta.exists():
        try:
            meta = json.loads(cached_meta.read_text(encoding="utf-8"))
            return cached_png.read_bytes(), meta
        except (OSError, json.JSONDecodeError):
            pass

    png_bytes: bytes
    page_count: int | None
    method: str

    if ext in PDF_EXTS:
        try:
            png_bytes, page_count, method = _render_pdf_first_page(target)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Could not render PDF: {exc}") from exc
    elif ext in WORD_EXTS:
        if allow_com:
            try:
                png_bytes, page_count, method = _render_word_via_com(target)
            except Exception:
                png_bytes, page_count, method = _render_word_fallback(target)
        else:
            png_bytes, page_count, method = _render_word_fallback(target)
    else:
        if allow_com:
            try:
                png_bytes, page_count, method = _render_ppt_via_com(target)
            except Exception:
                png_bytes, page_count, method = _render_ppt_fallback(target)
        else:
            png_bytes, page_count, method = _render_ppt_fallback(target)

    meta = {"page_count": page_count, "method": method}
    try:
        cached_png.write_bytes(png_bytes)
        cached_meta.write_text(json.dumps(meta), encoding="utf-8")
        _prune_cache(cdir)
    except OSError:
        pass

    return png_bytes, meta
