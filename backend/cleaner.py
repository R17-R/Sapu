from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

from send2trash import send2trash

from backend.categorizer import (
    CATEGORY_ARCHIVES,
    CATEGORY_AUDIO,
    CATEGORY_CODE_DATA,
    CATEGORY_DOCUMENTS,
    CATEGORY_IMAGES,
    CATEGORY_INSTALLERS,
    CATEGORY_OTHER,
    CATEGORY_VIDEOS,
)
from backend.config import is_protected_path
from backend.scanner import validate_scan_path

DEFAULT_HISTORY_PATH = Path(__file__).resolve().parent.parent / "data" / "cleanup_history.json"

ORGANIZE_FOLDER_MAP: dict[str, str] = {
    CATEGORY_DOCUMENTS: "_Documents",
    CATEGORY_IMAGES: "_Images",
    CATEGORY_VIDEOS: "_Videos",
    CATEGORY_AUDIO: "_Audio",
    CATEGORY_ARCHIVES: "_Archives",
    CATEGORY_INSTALLERS: "_Installers",
    CATEGORY_CODE_DATA: "_Code_and_Data",
    CATEGORY_OTHER: "_Other",
}


def _ensure_inside_root(root: Path, target_str: str) -> Path:
    target = Path(target_str).resolve()
    root_norm = os.path.normcase(str(root))
    target_norm = os.path.normcase(str(target))
    if target_norm == root_norm:
        raise ValueError("Cannot operate on the scanned root folder itself.")
    if os.path.commonpath([root_norm, target_norm]) != root_norm:
        raise ValueError(f"Path is outside scanned folder: {target}")
    if is_protected_path(target):
        raise ValueError(f"Protected system path blocked: {target}")
    return target


def _measure_size(path: Path) -> int:
    if path.is_file() or path.is_symlink():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    stack = [str(path)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


def _load_history(history_path: Path) -> list[dict[str, Any]]:
    if not history_path.exists():
        return []
    try:
        data = json.loads(history_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _append_history(history_path: Path, entry: dict[str, Any]) -> None:
    history_path.parent.mkdir(parents=True, exist_ok=True)
    records = _load_history(history_path)
    records.insert(0, entry)
    records = records[:200]
    history_path.write_text(json.dumps(records, indent=2), encoding="utf-8")


def get_history(history_path: Path | None = None) -> list[dict[str, Any]]:
    return _load_history(history_path or DEFAULT_HISTORY_PATH)


def delete_items(
    root_path: str,
    paths: list[str],
    history_path: Path | None = None,
) -> dict[str, Any]:
    """Move validated files/folders inside root_path to the Windows Recycle Bin."""
    resolved_root = validate_scan_path(root_path)
    hist_file = history_path or DEFAULT_HISTORY_PATH

    deleted: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    reclaimed_bytes = 0

    # Deduplicate preserving order
    unique_paths = list(dict.fromkeys(paths))

    for raw_path in unique_paths:
        try:
            target = _ensure_inside_root(resolved_root, raw_path)
            if not target.exists():
                failed.append({"path": raw_path, "error": "Item no longer exists."})
                continue

            item_size = _measure_size(target)
            rel_path = os.path.relpath(str(target), str(resolved_root))
            is_dir = target.is_dir()

            send2trash(str(target))

            reclaimed_bytes += item_size
            deleted.append(
                {
                    "path": str(target),
                    "rel_path": rel_path,
                    "size_bytes": item_size,
                    "is_dir": is_dir,
                }
            )
        except Exception as exc:
            failed.append({"path": raw_path, "error": str(exc)})

    if deleted:
        _append_history(
            hist_file,
            {
                "id": f"del-{int(time.time() * 1000)}",
                "action": "recycle_bin",
                "timestamp": time.time(),
                "root_path": str(resolved_root),
                "count": len(deleted),
                "reclaimed_bytes": reclaimed_bytes,
                "items": deleted,
                "failed_count": len(failed),
            },
        )

    return {
        "root_path": str(resolved_root),
        "deleted_count": len(deleted),
        "reclaimed_bytes": reclaimed_bytes,
        "deleted": deleted,
        "failed": failed,
    }


def _unique_dest_path(dest_dir: Path, filename: str, reserved: set[str]) -> Path:
    candidate = dest_dir / filename
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while candidate.exists() or os.path.normcase(str(candidate)) in reserved:
        candidate = dest_dir / f"{stem} ({counter}){suffix}"
        counter += 1
    reserved.add(os.path.normcase(str(candidate)))
    return candidate


def plan_organize(
    root_path: str,
    items: list[dict[str, str]],
) -> dict[str, Any]:
    """
    Build a safe non-overwriting move plan for files into category subfolders.

    `items` is a list of {"path": "...", "category": "..."} dicts.
    """
    resolved_root = validate_scan_path(root_path)
    moves: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    reserved: set[str] = set()

    for entry in items:
        raw_path = entry.get("path", "")
        category = entry.get("category", CATEGORY_OTHER)
        folder_name = ORGANIZE_FOLDER_MAP.get(category)
        if not folder_name:
            skipped.append({"path": raw_path, "reason": f"Category '{category}' is not auto-organized."})
            continue

        try:
            src = _ensure_inside_root(resolved_root, raw_path)
        except ValueError as exc:
            skipped.append({"path": raw_path, "reason": str(exc)})
            continue

        if not src.exists() or not src.is_file():
            skipped.append({"path": raw_path, "reason": "Only existing regular files can be organized."})
            continue

        # Only organize files directly in root or not already inside the target category folder
        dest_dir = resolved_root / folder_name
        if os.path.normcase(str(src.parent)) == os.path.normcase(str(dest_dir)):
            skipped.append({"path": raw_path, "reason": f"Already in {folder_name}/."})
            continue

        # Skip files nested inside existing subfolders to avoid breaking extracted app/project trees
        if os.path.normcase(str(src.parent)) != os.path.normcase(str(resolved_root)):
            skipped.append(
                {
                    "path": raw_path,
                    "reason": "Inside a subfolder (kept in place to preserve folder structure).",
                }
            )
            continue

        dest = _unique_dest_path(dest_dir, src.name, reserved)
        moves.append(
            {
                "src": str(src),
                "dst": str(dest),
                "name": src.name,
                "category": category,
                "target_folder": folder_name,
                "rel_dst": os.path.relpath(str(dest), str(resolved_root)),
                "size_bytes": _measure_size(src),
            }
        )

    return {
        "root_path": str(resolved_root),
        "move_count": len(moves),
        "skipped_count": len(skipped),
        "moves": moves,
        "skipped": skipped,
    }


def execute_organize(
    root_path: str,
    items: list[dict[str, str]],
    history_path: Path | None = None,
) -> dict[str, Any]:
    """Execute an organize plan, moving top-level files into category subfolders."""
    resolved_root = validate_scan_path(root_path)
    hist_file = history_path or DEFAULT_HISTORY_PATH
    plan = plan_organize(str(resolved_root), items)

    moved: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    reserved: set[str] = set()

    for m in plan["moves"]:
        src = Path(m["src"])
        dest_dir = Path(m["dst"]).parent
        try:
            if not src.exists() or not src.is_file():
                failed.append({"path": str(src), "error": "Source file missing."})
                continue
            dest_dir.mkdir(parents=True, exist_ok=True)
            final_dst = _unique_dest_path(dest_dir, src.name, reserved)
            shutil.move(str(src), str(final_dst))
            moved.append(
                {
                    "src": str(src),
                    "dst": str(final_dst),
                    "rel_dst": os.path.relpath(str(final_dst), str(resolved_root)),
                    "category": m["category"],
                    "size_bytes": m["size_bytes"],
                }
            )
        except Exception as exc:
            failed.append({"path": str(src), "error": str(exc)})

    if moved:
        _append_history(
            hist_file,
            {
                "id": f"org-{int(time.time() * 1000)}",
                "action": "organize",
                "timestamp": time.time(),
                "root_path": str(resolved_root),
                "count": len(moved),
                "reclaimed_bytes": 0,
                "items": [
                    {
                        "rel_path": f"{Path(m['src']).name} -> {m['rel_dst']}",
                        "size_bytes": m["size_bytes"],
                    }
                    for m in moved
                ],
                "failed_count": len(failed),
            },
        )

    return {
        "root_path": str(resolved_root),
        "moved_count": len(moved),
        "moved": moved,
        "skipped": plan["skipped"],
        "failed": failed,
    }
