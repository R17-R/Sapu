from __future__ import annotations

import os
import subprocess
import webbrowser
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.cleaner import delete_items, execute_organize, get_history, plan_organize
from backend.config import CleanupConfig, get_quick_folders, is_protected_path
from backend.previewer import (
    build_media_response,
    get_preview_metadata,
    render_first_page,
    resolve_preview_target,
)
from backend.recommender import analyze_scan
from backend.scanner import scan_directory, validate_scan_path

from backend.paths import APP_VERSION, resource_dir
from backend.updates import RELEASES_URL, check_for_update

FRONTEND_DIR = resource_dir() / "frontend"

# Optional reference to active pywebview window for native folder dialog
_active_window: Any = None


def set_webview_window(window: Any) -> None:
    global _active_window
    _active_window = window


class ConfigPayload(BaseModel):
    installer_age_days: int = Field(default=30, ge=1, le=3650)
    extracted_archive_age_days: int = Field(default=7, ge=1, le=3650)
    large_file_mb: int = Field(default=100, ge=1, le=102400)
    stale_file_age_days: int = Field(default=90, ge=1, le=3650)
    screenshot_age_days: int = Field(default=60, ge=1, le=3650)
    log_age_days: int = Field(default=30, ge=1, le=3650)
    log_size_mb: int = Field(default=20, ge=1, le=10240)
    partial_age_hours: int = Field(default=24, ge=1, le=8760)
    grace_period_days: int = Field(default=7, ge=0, le=365)
    recursive: bool = True
    include_duplicates: bool = True
    include_hidden: bool = False


class ScanRequest(BaseModel):
    path: str
    config: ConfigPayload | None = None


class DeleteRequest(BaseModel):
    root_path: str
    paths: list[str]


class OrganizeItem(BaseModel):
    path: str
    category: str


class OrganizeRequest(BaseModel):
    root_path: str
    items: list[OrganizeItem]


class RevealRequest(BaseModel):
    path: str


def create_app() -> FastAPI:
    app = FastAPI(title="Sapu PC", version=APP_VERSION)

    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    def index() -> FileResponse:
        index_file = FRONTEND_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="Frontend index.html not found.")
        return FileResponse(str(index_file))

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/version")
    def version() -> dict[str, str]:
        return {"version": APP_VERSION}

    @app.get("/api/update-check")
    def update_check() -> dict[str, Any]:
        try:
            return check_for_update(APP_VERSION)
        except Exception as exc:  # network down, rate limit, bad JSON
            raise HTTPException(status_code=502, detail="Couldn't reach GitHub to check.") from exc

    @app.post("/api/open-releases")
    def open_releases() -> dict[str, bool]:
        webbrowser.open(RELEASES_URL)
        return {"ok": True}

    @app.get("/api/presets")
    def presets() -> dict[str, Any]:
        default_cfg = CleanupConfig(recursive=True)
        return {
            "presets": get_quick_folders(),
            "default_config": default_cfg.to_dict(),
        }

    @app.post("/api/browse-folder")
    def browse_folder() -> dict[str, str | None]:
        """Open a native Windows folder selection dialog."""
        if _active_window is not None:
            try:
                import webview

                dialog_type = getattr(
                    getattr(webview, "FileDialog", None),
                    "FOLDER",
                    getattr(webview, "FOLDER_DIALOG", None),
                )
                result = _active_window.create_file_dialog(dialog_type)
                if result and len(result) > 0:
                    return {"path": str(result[0])}
                return {"path": None}
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Folder dialog failed: {exc}") from exc

        # Fallback using tkinter if running outside pywebview
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            selected = filedialog.askdirectory(title="Select folder to scan")
            root.destroy()
            return {"path": selected or None}
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Folder dialog failed: {exc}") from exc

    @app.post("/api/scan")
    def scan(req: ScanRequest) -> dict[str, Any]:
        cfg_data = req.config.model_dump() if req.config else {"recursive": True}
        cfg = CleanupConfig(**cfg_data)
        try:
            scan_result = scan_directory(req.path, cfg)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return analyze_scan(scan_result, cfg)

    @app.post("/api/delete")
    def delete(req: DeleteRequest) -> dict[str, Any]:
        if not req.paths:
            raise HTTPException(status_code=400, detail="No items selected for deletion.")
        try:
            return delete_items(req.root_path, req.paths)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/organize/preview")
    def organize_preview(req: OrganizeRequest) -> dict[str, Any]:
        try:
            return plan_organize(
                req.root_path,
                [item.model_dump() for item in req.items],
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/organize/execute")
    def organize_execute(req: OrganizeRequest) -> dict[str, Any]:
        try:
            return execute_organize(
                req.root_path,
                [item.model_dump() for item in req.items],
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/history")
    def history() -> dict[str, Any]:
        return {"records": get_history()}

    @app.post("/api/reveal")
    def reveal(req: RevealRequest) -> dict[str, bool]:
        try:
            target = Path(req.path).resolve()
            if not target.exists() or is_protected_path(target):
                raise HTTPException(status_code=400, detail="Invalid or protected path.")
            # Ensure parent or target is valid
            validate_scan_path(str(target if target.is_dir() else target.parent))
            subprocess.Popen(["explorer", "/select,", str(target)])
            return {"ok": True}
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/preview/info")
    def preview_info(
        root_path: str = Query(...),
        path: str = Query(...),
    ) -> dict[str, Any]:
        try:
            return get_preview_metadata(root_path, path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/preview/media")
    def preview_media(
        request: Request,
        root_path: str = Query(...),
        path: str = Query(...),
    ) -> Response:
        try:
            return build_media_response(root_path, path, request)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/preview/first-page")
    def preview_first_page(
        root_path: str = Query(...),
        path: str = Query(...),
    ) -> Response:
        try:
            png_bytes, meta = render_first_page(root_path, path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        headers = {
            "Cache-Control": "no-store",
            "X-Preview-Method": str(meta.get("method", "")),
        }
        if meta.get("page_count") is not None:
            headers["X-Page-Count"] = str(meta["page_count"])
        return Response(content=png_bytes, media_type="image/png", headers=headers)

    @app.post("/api/open-file")
    def open_file(req: dict[str, str]) -> dict[str, bool]:
        root_path = req.get("root_path", "")
        file_path = req.get("path", "")
        try:
            target = resolve_preview_target(root_path, file_path)
            os.startfile(str(target))
            return {"ok": True}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    return app


app = create_app()
