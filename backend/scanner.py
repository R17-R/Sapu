from __future__ import annotations

import os
import stat
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

from backend.config import CleanupConfig, is_protected_path


@dataclass
class ScannedItem:
    """Metadata for a single scanned file or folder unit."""

    path: str
    rel_path: str
    name: str
    parent_dir: str
    is_dir: bool
    size_bytes: int
    created_ts: float
    modified_ts: float
    effective_ts: float
    age_days: float
    extension: str
    depth: int
    is_hidden: bool = False
    child_file_count: int = 0
    child_dir_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FolderSummary:
    """Aggregated size and file count for a directory."""

    path: str
    rel_path: str
    name: str
    size_bytes: int
    file_count: int
    dir_count: int
    depth: int
    is_empty: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScanResult:
    """Full output of scanning a target directory."""

    root_path: str
    scanned_at: float
    duration_ms: int
    recursive: bool
    items: list[ScannedItem]
    folders: list[FolderSummary]
    skipped_count: int
    errors: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "root_path": self.root_path,
            "scanned_at": self.scanned_at,
            "duration_ms": self.duration_ms,
            "recursive": self.recursive,
            "items": [i.to_dict() for i in self.items],
            "folders": [f.to_dict() for f in self.folders],
            "skipped_count": self.skipped_count,
            "errors": self.errors,
        }


def validate_scan_path(path_str: str) -> Path:
    """Expand, resolve, and validate that the path is a safe, scannable directory."""
    if not path_str or not path_str.strip():
        raise ValueError("Folder path cannot be empty.")

    expanded = os.path.expandvars(os.path.expanduser(path_str.strip()))
    candidate = Path(expanded)

    if not candidate.exists():
        raise ValueError(f"Folder does not exist: {candidate}")
    if not candidate.is_dir():
        raise ValueError(f"Path is not a folder: {candidate}")

    resolved = candidate.resolve()
    if is_protected_path(resolved):
        raise ValueError(
            f"Scanning protected system folder or drive root is blocked for safety: {resolved}"
        )
    return resolved


def _is_entry_hidden(entry: os.DirEntry[str], st: os.stat_result | None) -> bool:
    if entry.name.startswith("."):
        return True
    if st is not None:
        attrs = getattr(st, "st_file_attributes", 0)
        if attrs & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM):
            return True
    return False


def _measure_folder(
    folder_path: str,
    include_hidden: bool,
    visited_inodes: set[tuple[int, int]],
    errors: list[str],
) -> tuple[int, int, int, int]:
    """Return (total_bytes, file_count, dir_count, skipped_count) for a directory tree."""
    total_bytes = 0
    file_count = 0
    dir_count = 0
    skipped = 0
    stack = [folder_path]

    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            skipped += 1
                            continue
                        st = entry.stat(follow_symlinks=False)
                        if not include_hidden and _is_entry_hidden(entry, st):
                            skipped += 1
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            inode_key = (st.st_dev, st.st_ino)
                            if st.st_ino and inode_key in visited_inodes:
                                skipped += 1
                                continue
                            if st.st_ino:
                                visited_inodes.add(inode_key)
                            dir_count += 1
                            stack.append(entry.path)
                        else:
                            file_count += 1
                            total_bytes += st.st_size
                    except OSError as exc:
                        skipped += 1
                        if len(errors) < 50:
                            errors.append(f"{entry.path}: {exc}")
        except OSError as exc:
            skipped += 1
            if len(errors) < 50:
                errors.append(f"{current}: {exc}")

    return total_bytes, file_count, dir_count, skipped


def scan_directory(root_path: str | Path, config: CleanupConfig | None = None) -> ScanResult:
    """Scan root_path and collect file/folder metadata according to config."""
    cfg = config or CleanupConfig()
    resolved_root = validate_scan_path(str(root_path))
    now = time.time()
    t0 = time.perf_counter()

    items: list[ScannedItem] = []
    folders: list[FolderSummary] = []
    errors: list[str] = []
    skipped_count = 0
    visited_inodes: set[tuple[int, int]] = set()

    try:
        root_stat = resolved_root.stat()
        if root_stat.st_ino:
            visited_inodes.add((root_stat.st_dev, root_stat.st_ino))
    except OSError:
        pass

    root_str = str(resolved_root)

    if not cfg.recursive:
        # Top-level files + collapsed top-level folder units
        try:
            with os.scandir(root_str) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            skipped_count += 1
                            continue
                        st = entry.stat(follow_symlinks=False)
                        hidden = _is_entry_hidden(entry, st)
                        if not cfg.include_hidden and hidden:
                            skipped_count += 1
                            continue

                        created_ts = getattr(st, "st_birthtime", st.st_ctime)
                        modified_ts = st.st_mtime
                        effective_ts = max(created_ts, modified_ts)
                        age_days = max(0.0, (now - effective_ts) / 86400.0)

                        if entry.is_dir(follow_symlinks=False):
                            inode_key = (st.st_dev, st.st_ino)
                            if st.st_ino:
                                visited_inodes.add(inode_key)
                            f_bytes, f_files, f_dirs, f_skip = _measure_folder(
                                entry.path, cfg.include_hidden, visited_inodes, errors
                            )
                            skipped_count += f_skip
                            items.append(
                                ScannedItem(
                                    path=entry.path,
                                    rel_path=entry.name,
                                    name=entry.name,
                                    parent_dir=root_str,
                                    is_dir=True,
                                    size_bytes=f_bytes,
                                    created_ts=created_ts,
                                    modified_ts=modified_ts,
                                    effective_ts=effective_ts,
                                    age_days=round(age_days, 2),
                                    extension="",
                                    depth=0,
                                    is_hidden=hidden,
                                    child_file_count=f_files,
                                    child_dir_count=f_dirs,
                                )
                            )
                            folders.append(
                                FolderSummary(
                                    path=entry.path,
                                    rel_path=entry.name,
                                    name=entry.name,
                                    size_bytes=f_bytes,
                                    file_count=f_files,
                                    dir_count=f_dirs,
                                    depth=0,
                                    is_empty=(f_files == 0 and f_dirs == 0),
                                )
                            )
                        else:
                            ext = Path(entry.name).suffix.lower()
                            items.append(
                                ScannedItem(
                                    path=entry.path,
                                    rel_path=entry.name,
                                    name=entry.name,
                                    parent_dir=root_str,
                                    is_dir=False,
                                    size_bytes=st.st_size,
                                    created_ts=created_ts,
                                    modified_ts=modified_ts,
                                    effective_ts=effective_ts,
                                    age_days=round(age_days, 2),
                                    extension=ext,
                                    depth=0,
                                    is_hidden=hidden,
                                )
                            )
                    except OSError as exc:
                        skipped_count += 1
                        if len(errors) < 50:
                            errors.append(f"{entry.path}: {exc}")
        except OSError as exc:
            raise ValueError(f"Unable to read folder {root_str}: {exc}") from exc
    else:
        # Recursive scan: collect all files + detect empty dirs + compute folder summaries
        dir_stats: dict[str, dict[str, Any]] = {}
        stack: list[tuple[str, int, os.stat_result | None]] = [(root_str, -1, None)]

        while stack:
            current_dir, parent_depth, current_st = stack.pop()
            child_files = 0
            child_dirs = 0
            direct_bytes = 0

            try:
                with os.scandir(current_dir) as it:
                    entries = list(it)
            except OSError as exc:
                skipped_count += 1
                if len(errors) < 50:
                    errors.append(f"{current_dir}: {exc}")
                continue

            for entry in entries:
                try:
                    if entry.is_symlink():
                        skipped_count += 1
                        continue
                    st = entry.stat(follow_symlinks=False)
                    hidden = _is_entry_hidden(entry, st)
                    if not cfg.include_hidden and hidden:
                        skipped_count += 1
                        continue

                    if entry.is_dir(follow_symlinks=False):
                        inode_key = (st.st_dev, st.st_ino)
                        if st.st_ino and inode_key in visited_inodes:
                            skipped_count += 1
                            continue
                        if st.st_ino:
                            visited_inodes.add(inode_key)
                        child_dirs += 1
                        stack.append((entry.path, parent_depth + 1, st))
                    else:
                        child_files += 1
                        direct_bytes += st.st_size
                        created_ts = getattr(st, "st_birthtime", st.st_ctime)
                        modified_ts = st.st_mtime
                        effective_ts = max(created_ts, modified_ts)
                        age_days = max(0.0, (now - effective_ts) / 86400.0)
                        rel = os.path.relpath(entry.path, root_str)
                        ext = Path(entry.name).suffix.lower()

                        items.append(
                            ScannedItem(
                                path=entry.path,
                                rel_path=rel,
                                name=entry.name,
                                parent_dir=current_dir,
                                is_dir=False,
                                size_bytes=st.st_size,
                                created_ts=created_ts,
                                modified_ts=modified_ts,
                                effective_ts=effective_ts,
                                age_days=round(age_days, 2),
                                extension=ext,
                                depth=parent_depth + 1,
                                is_hidden=hidden,
                            )
                        )
                except OSError as exc:
                    skipped_count += 1
                    if len(errors) < 50:
                        errors.append(f"{entry.path}: {exc}")

            if current_dir != root_str:
                rel_dir = os.path.relpath(current_dir, root_str)
                dir_stats[current_dir] = {
                    "path": current_dir,
                    "rel_path": rel_dir,
                    "name": os.path.basename(current_dir),
                    "depth": parent_depth,
                    "direct_bytes": direct_bytes,
                    "direct_files": child_files,
                    "direct_dirs": child_dirs,
                    "stat": current_st,
                }
                if child_files == 0 and child_dirs == 0 and current_st is not None:
                    created_ts = getattr(current_st, "st_birthtime", current_st.st_ctime)
                    modified_ts = current_st.st_mtime
                    effective_ts = max(created_ts, modified_ts)
                    age_days = max(0.0, (now - effective_ts) / 86400.0)
                    items.append(
                        ScannedItem(
                            path=current_dir,
                            rel_path=rel_dir,
                            name=os.path.basename(current_dir),
                            parent_dir=os.path.dirname(current_dir),
                            is_dir=True,
                            size_bytes=0,
                            created_ts=created_ts,
                            modified_ts=modified_ts,
                            effective_ts=effective_ts,
                            age_days=round(age_days, 2),
                            extension="",
                            depth=parent_depth,
                            is_hidden=False,
                            child_file_count=0,
                            child_dir_count=0,
                        )
                    )

        # Aggregate recursive folder sizes bottom-up (deepest first)
        ordered_dirs = sorted(dir_stats.values(), key=lambda d: d["depth"], reverse=True)
        agg_bytes: dict[str, int] = {d["path"]: d["direct_bytes"] for d in ordered_dirs}
        agg_files: dict[str, int] = {d["path"]: d["direct_files"] for d in ordered_dirs}
        agg_dirs: dict[str, int] = {d["path"]: d["direct_dirs"] for d in ordered_dirs}

        for d in ordered_dirs:
            p = d["path"]
            parent = os.path.dirname(p)
            if parent in agg_bytes:
                agg_bytes[parent] += agg_bytes[p]
                agg_files[parent] += agg_files[p]
                agg_dirs[parent] += agg_dirs[p]

        for d in sorted(dir_stats.values(), key=lambda x: (x["depth"], -agg_bytes[x["path"]])):
            p = d["path"]
            folders.append(
                FolderSummary(
                    path=p,
                    rel_path=d["rel_path"],
                    name=d["name"],
                    size_bytes=agg_bytes[p],
                    file_count=agg_files[p],
                    dir_count=agg_dirs[p],
                    depth=d["depth"],
                    is_empty=(agg_files[p] == 0 and agg_dirs[p] == 0),
                )
            )

    duration_ms = int((time.perf_counter() - t0) * 1000)
    return ScanResult(
        root_path=root_str,
        scanned_at=now,
        duration_ms=duration_ms,
        recursive=cfg.recursive,
        items=items,
        folders=folders,
        skipped_count=skipped_count,
        errors=errors,
    )
