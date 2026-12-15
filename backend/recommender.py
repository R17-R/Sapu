from __future__ import annotations

import hashlib
import os
import re
import time
import zipfile
from collections import defaultdict
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

from backend.categorizer import (
    ALL_CATEGORIES,
    CATEGORY_ARCHIVES,
    CATEGORY_FOLDERS,
    CATEGORY_IMAGES,
    CATEGORY_INSTALLERS,
    CATEGORY_TEMP,
    CATEGORY_VIDEOS,
    categorize_item,
)
from backend.config import CleanupConfig
from backend.scanner import FolderSummary, ScanResult, ScannedItem

TIER_SAFE_DELETE = "safe_to_delete"
TIER_REVIEW = "review"
TIER_KEEP = "keep"

PARTIAL_EXTENSIONS = {".crdownload", ".part", ".opdownload", ".download", ".tmp", ".temp"}
ARCHIVE_EXTENSIONS = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz"}
DISK_IMAGE_EXTENSIONS = {".iso", ".img"}
DEFINITE_INSTALLER_EXTENSIONS = {".msi", ".msix", ".msp", ".appx", ".appxbundle"}

INSTALLER_NAME_RE = re.compile(
    r"(setup|install|installer|uninst|update|updater|redist|bootstrap|v?\d+\.\d+)",
    re.IGNORECASE,
)
COPY_SUFFIX_RE = re.compile(
    r"(\s*\(\d+\)$|\s+-\s*copy(\s*\(\d+\))?$|_copy(\d+)?$|^copy\s+of\s+)",
    re.IGNORECASE,
)
SCREENSHOT_RE = re.compile(
    r"^(screenshot|screen\s*shot|capture|snip|whatsapp\s+image|untitled|image\s*\(\d+\))",
    re.IGNORECASE,
)
PROJECT_MARKERS = {
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "cargo.toml",
    "go.mod",
    ".git",
    "setup.py",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
}


@dataclass
class AnalyzedItem:
    """Scanned item enriched with category, recommendation tier, and reason tags."""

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
    is_hidden: bool
    child_file_count: int
    child_dir_count: int
    category: str
    tier: str
    reasons: list[str]
    duplicate_of: str | None = None
    duplicate_group: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _format_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


def _partial_hash(path: str, size_bytes: int) -> str | None:
    chunk = 4096
    try:
        h = hashlib.sha256()
        h.update(str(size_bytes).encode("ascii"))
        with open(path, "rb") as f:
            h.update(f.read(chunk))
            if size_bytes > chunk:
                f.seek(max(0, size_bytes - chunk))
                h.update(f.read(chunk))
        return h.hexdigest()
    except OSError:
        return None


def _full_hash(path: str) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                buf = f.read(65536)
                if not buf:
                    break
                h.update(buf)
        return h.hexdigest()
    except OSError:
        return None


def _has_copy_suffix(name: str) -> bool:
    stem = Path(name).stem
    return bool(COPY_SUFFIX_RE.search(stem))


def _pick_canonical(group: list[ScannedItem]) -> ScannedItem:
    """Choose the best file to keep among exact duplicates."""
    return min(
        group,
        key=lambda item: (
            1 if _has_copy_suffix(item.name) else 0,
            item.depth,
            len(item.name),
            item.effective_ts,
            item.rel_path.lower(),
        ),
    )


def detect_exact_duplicates(
    items: list[ScannedItem],
) -> tuple[dict[str, tuple[str, str]], list[dict[str, Any]]]:
    """
    3-stage exact duplicate detector (byte size -> partial hash -> full SHA-256).

    Returns:
        duplicate_map: {duplicate_path: (canonical_rel_path, group_id)}
        duplicate_groups: summary list for UI display
    """
    by_size: dict[int, list[ScannedItem]] = defaultdict(list)
    for item in items:
        if not item.is_dir and item.size_bytes > 0:
            by_size[item.size_bytes].append(item)

    by_partial: dict[tuple[int, str], list[ScannedItem]] = defaultdict(list)
    for size, size_group in by_size.items():
        if len(size_group) < 2:
            continue
        for item in size_group:
            ph = _partial_hash(item.path, size)
            if ph is not None:
                by_partial[(size, ph)].append(item)

    by_full: dict[str, list[ScannedItem]] = defaultdict(list)
    for (_, _), partial_group in by_partial.items():
        if len(partial_group) < 2:
            continue
        for item in partial_group:
            fh = _full_hash(item.path)
            if fh is not None:
                by_full[fh].append(item)

    duplicate_map: dict[str, tuple[str, str]] = {}
    duplicate_groups: list[dict[str, Any]] = []

    for idx, (fh, group) in enumerate(by_full.items(), start=1):
        if len(group) < 2:
            continue
        canonical = _pick_canonical(group)
        group_id = fh[:12]
        dups = [g for g in group if g.path != canonical.path]
        for dup in dups:
            duplicate_map[dup.path] = (canonical.rel_path, group_id)
        duplicate_groups.append(
            {
                "group_id": group_id,
                "canonical_path": canonical.path,
                "canonical_rel_path": canonical.rel_path,
                "size_bytes": canonical.size_bytes,
                "duplicate_count": len(dups),
                "reclaimable_bytes": canonical.size_bytes * len(dups),
                "duplicates": [d.rel_path for d in dups],
            }
        )

    duplicate_groups.sort(key=lambda g: g["reclaimable_bytes"], reverse=True)
    return duplicate_map, duplicate_groups


def _archive_stem(name: str) -> str:
    lower = name.lower()
    for compound in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if lower.endswith(compound):
            return lower[: -len(compound)]
    return Path(lower).stem


def _is_extracted(archive: str, folder: str) -> bool:
    """True only if every file in the zip is in the folder with the same size."""
    # shortcut: sizes only (no CRC), and only .zip; other formats stay "review".
    try:
        with zipfile.ZipFile(archive) as z:
            entries = [i for i in z.infolist() if not i.is_dir()]
    except (OSError, zipfile.BadZipFile):
        return False
    bases = (folder, os.path.dirname(folder))  # zip with or without its own top folder
    for entry in entries:
        parts = entry.filename.split("/")
        if parts[0] == "__MACOSX" or parts[-1] == ".DS_Store":
            continue
        for base in bases:
            path = os.path.join(base, *parts)
            if os.path.isfile(path) and os.path.getsize(path) == entry.file_size:
                break
        else:
            return False
    return True


def _build_folder_lookup(folders: list[FolderSummary]) -> dict[tuple[str, str], FolderSummary]:
    lookup: dict[tuple[str, str], FolderSummary] = {}
    for folder in folders:
        parent_norm = os.path.normcase(os.path.dirname(folder.path))
        lookup[(parent_norm, folder.name.lower())] = folder
    return lookup


def _detect_bundle_dirs(items: list[ScannedItem]) -> set[str]:
    """Identify directories that look like extracted apps or code projects."""
    dir_files: dict[str, list[ScannedItem]] = defaultdict(list)
    for item in items:
        if not item.is_dir:
            dir_files[os.path.normcase(item.parent_dir)].append(item)

    bundle_dirs: set[str] = set()
    for p_dir, children in dir_files.items():
        names_lower = {c.name.lower() for c in children}
        if names_lower & PROJECT_MARKERS:
            bundle_dirs.add(p_dir)
            continue
        dll_or_lib_count = sum(1 for c in children if c.extension in {".dll", ".so", ".pyd"})
        if dll_or_lib_count >= 2:
            bundle_dirs.add(p_dir)
    return bundle_dirs


def _inside(path: str, dirs: set[str], root_norm: str) -> bool:
    """True if `path` or any folder above it (below the scan root) is in `dirs`."""
    p = os.path.normcase(path)
    while len(p) > len(root_norm) and p != root_norm:
        if p in dirs:
            return True
        p = os.path.dirname(p)
    return False


def _stale_dirs(
    items: list[ScannedItem], root_norm: str, min_bytes: int, stale_days: int
) -> tuple[dict[str, tuple[int, int, float]], set[str]]:
    """Folders whose files are all untouched for `stale_days` and total >= `min_bytes`.

    Returns ({folder: (bytes, files, youngest_age_days)}, topmost folders only).
    """
    stats: dict[str, list[float]] = {}
    for it in items:
        if it.is_dir:
            continue
        d = os.path.normcase(it.parent_dir)
        while len(d) > len(root_norm) and d != root_norm:
            s = stats.setdefault(d, [0, 0, float("inf")])
            s[0] += it.size_bytes
            s[1] += 1
            s[2] = min(s[2], it.age_days)
            d = os.path.dirname(d)
    stale = {d: (int(s[0]), int(s[1]), s[2]) for d, s in stats.items() if s[0] >= min_bytes and s[2] >= stale_days}
    top = {d for d in stale if os.path.dirname(d) not in stale}
    return stale, top


def analyze_scan(
    scan_result: ScanResult,
    config: CleanupConfig | None = None,
) -> dict[str, Any]:
    """Categorize items, detect duplicates, recommend cleanup tiers, and build summary."""
    cfg = config or CleanupConfig()

    duplicate_map: dict[str, tuple[str, str]] = {}
    duplicate_groups: list[dict[str, Any]] = []
    if cfg.include_duplicates:
        duplicate_map, duplicate_groups = detect_exact_duplicates(scan_result.items)

    folder_lookup = _build_folder_lookup(scan_result.folders)
    bundle_dirs = _detect_bundle_dirs(scan_result.items)
    root_norm = os.path.normcase(scan_result.root_path)

    large_threshold_bytes = cfg.large_file_mb * 1024 * 1024
    stale_dirs, top_stale_dirs = _stale_dirs(
        scan_result.items, root_norm, large_threshold_bytes, cfg.stale_file_age_days
    )
    log_threshold_bytes = cfg.log_size_mb * 1024 * 1024
    partial_min_days = cfg.partial_age_hours / 24.0

    analyzed: list[AnalyzedItem] = []

    for item in scan_result.items:
        category = categorize_item(item)
        safe_reasons: list[str] = []
        review_reasons: list[str] = []
        dup_of: str | None = None
        dup_group: str | None = None

        if item.is_dir:
            if item.child_file_count == 0 and item.child_dir_count == 0:
                # Empty folders are normal inside a code project (build output etc.).
                if not _inside(item.path, bundle_dirs, root_norm):
                    review_reasons.append("Empty folder (0 files)")
        else:
            name_lower = item.name.lower()
            parent_norm = os.path.normcase(item.parent_dir)
            in_bundle_dir = parent_norm != root_norm and parent_norm in bundle_dirs

            # 1. Exact duplicate check (applies regardless of grace period)
            if item.path in duplicate_map:
                dup_of, dup_group = duplicate_map[item.path]
                safe_reasons.append(f"Exact duplicate of {dup_of}")

            # 2. Abandoned partial/temp downloads
            if (
                item.extension in PARTIAL_EXTENSIONS or name_lower.startswith("~$")
            ) and item.age_days >= partial_min_days:
                safe_reasons.append(f"Temporary / partial download ({int(item.age_days)}d old)")

            # 3. Zero-byte files (excluding intentional marker files)
            if (
                item.size_bytes == 0
                and name_lower not in {".gitkeep", ".keep", "__init__.py"}
                and item.age_days >= partial_min_days
            ):
                safe_reasons.append("Empty 0-byte file")

            # 4. Installers & setup executables
            if category == CATEGORY_INSTALLERS and item.age_days >= cfg.installer_age_days:
                if in_bundle_dir:
                    review_reasons.append(
                        f"Executable inside app/project folder ({int(item.age_days)}d old)"
                    )
                elif item.extension in DEFINITE_INSTALLER_EXTENSIONS or INSTALLER_NAME_RE.search(
                    item.name
                ):
                    safe_reasons.append(f"Old installer ({int(item.age_days)}d old)")
                else:
                    review_reasons.append(
                        f"Old executable ({int(item.age_days)}d old — verify if portable tool)"
                    )

            # 5. Already-extracted archives
            if (
                item.extension in ARCHIVE_EXTENSIONS
                and item.age_days >= cfg.extracted_archive_age_days
            ):
                stem = _archive_stem(item.name)
                sibling = folder_lookup.get((parent_norm, stem))
                if sibling and not sibling.is_empty:
                    if _is_extracted(item.path, sibling.path):
                        safe_reasons.append(
                            f"Already extracted into '{sibling.name}/' ({int(item.age_days)}d old)"
                        )
                    else:
                        review_reasons.append(
                            f"Folder '{sibling.name}/' exists; contents not verified"
                        )

            # 6. Old disk images (.iso, .img)
            if (
                item.extension in DISK_IMAGE_EXTENSIONS
                and item.age_days >= cfg.installer_age_days
            ):
                review_reasons.append(
                    f"Old disk image ({_format_size(item.size_bytes)}, {int(item.age_days)}d old)"
                )

            # 7. Large & stale files
            if (
                item.size_bytes >= large_threshold_bytes
                and item.age_days >= cfg.stale_file_age_days
                and not in_bundle_dir
                and parent_norm not in stale_dirs  # the folder is flagged as one row instead
            ):
                review_reasons.append(
                    f"Large & stale ({_format_size(item.size_bytes)}, {int(item.age_days)}d untouched)"
                )

            # 8. Old screenshots / naming clutter
            if (
                category in (CATEGORY_IMAGES, CATEGORY_VIDEOS)
                and SCREENSHOT_RE.match(item.name)
                and item.age_days >= cfg.screenshot_age_days
            ):
                review_reasons.append(f"Old screenshot / capture ({int(item.age_days)}d old)")

            # 9. Large or old logs / crash dumps
            if item.extension in {".log", ".dmp"} and (
                item.size_bytes >= log_threshold_bytes or item.age_days >= cfg.log_age_days
            ):
                review_reasons.append(
                    f"Log / crash dump ({_format_size(item.size_bytes)}, {int(item.age_days)}d old)"
                )

        # Tier assignment with grace period protection for non-safe items
        if safe_reasons:
            tier = TIER_SAFE_DELETE
            reasons = safe_reasons + review_reasons
        elif review_reasons and item.age_days >= cfg.grace_period_days:
            tier = TIER_REVIEW
            reasons = review_reasons
        elif review_reasons and item.is_dir:
            # Empty folder created recently can still be reviewed if empty, or wait grace period?
            # Apply grace period consistently unless older than 1 day? Keep consistent with grace period.
            tier = TIER_KEEP
            reasons = [f"Recently modified (< {cfg.grace_period_days}d grace period)"]
        else:
            tier = TIER_KEEP
            if item.age_days < cfg.grace_period_days:
                reasons = [f"Recent (< {cfg.grace_period_days}d old)"]
            else:
                reasons = ["No cleanup flags"]

        analyzed.append(
            AnalyzedItem(
                path=item.path,
                rel_path=item.rel_path,
                name=item.name,
                parent_dir=item.parent_dir,
                is_dir=item.is_dir,
                size_bytes=item.size_bytes,
                created_ts=item.created_ts,
                modified_ts=item.modified_ts,
                effective_ts=item.effective_ts,
                age_days=item.age_days,
                extension=item.extension,
                depth=item.depth,
                is_hidden=item.is_hidden,
                child_file_count=item.child_file_count,
                child_dir_count=item.child_dir_count,
                category=category,
                tier=tier,
                reasons=reasons,
                duplicate_of=dup_of,
                duplicate_group=dup_group,
            )
        )

    # One "review" row per old, large folder. Its files stay listed but unflagged, so the
    # folder is not counted twice in totals or categories (see `rollups` below).
    now = time.time()
    rollups: list[AnalyzedItem] = []
    for folder in scan_result.folders:
        key = os.path.normcase(folder.path)
        if key not in top_stale_dirs:
            continue
        size, files, age = stale_dirs[key]
        rollups.append(
            AnalyzedItem(
                path=folder.path,
                rel_path=folder.rel_path,
                name=folder.name,
                parent_dir=os.path.dirname(folder.path),
                is_dir=True,
                size_bytes=size,
                created_ts=now - age * 86400,
                modified_ts=now - age * 86400,
                effective_ts=now - age * 86400,
                age_days=round(age, 2),
                extension="",
                depth=folder.depth,
                is_hidden=False,
                child_file_count=folder.file_count,
                child_dir_count=folder.dir_count,
                category=CATEGORY_FOLDERS,
                tier=TIER_REVIEW,
                reasons=[f"Large & stale folder ({_format_size(size)}, {files} files, {int(age)}d untouched)"],
            )
        )
    rollup_ids = {id(r) for r in rollups}
    analyzed.extend(rollups)

    # Sort default view: Safe to Delete first, then Review, then Keep; largest first within each tier
    tier_rank = {TIER_SAFE_DELETE: 0, TIER_REVIEW: 1, TIER_KEEP: 2}
    analyzed.sort(key=lambda a: (tier_rank.get(a.tier, 9), -a.size_bytes, a.rel_path.lower()))

    # Build aggregations
    counted = [a for a in analyzed if id(a) not in rollup_ids]
    total_size = sum(a.size_bytes for a in counted)
    safe_items = [a for a in analyzed if a.tier == TIER_SAFE_DELETE]
    review_items = [a for a in analyzed if a.tier == TIER_REVIEW]
    keep_items = [a for a in analyzed if a.tier == TIER_KEEP]

    cat_map: dict[str, dict[str, Any]] = {
        cat: {
            "category": cat,
            "count": 0,
            "size_bytes": 0,
            "safe_delete_bytes": 0,
            "review_bytes": 0,
        }
        for cat in ALL_CATEGORIES
    }
    for a in counted:
        entry = cat_map[a.category]
        entry["count"] += 1
        entry["size_bytes"] += a.size_bytes
        if a.tier == TIER_SAFE_DELETE:
            entry["safe_delete_bytes"] += a.size_bytes
        elif a.tier == TIER_REVIEW:
            entry["review_bytes"] += a.size_bytes

    category_breakdown = [v for v in cat_map.values() if v["count"] > 0]
    category_breakdown.sort(key=lambda c: c["size_bytes"], reverse=True)

    largest_files = [
        a.to_dict()
        for a in sorted((x for x in analyzed if not x.is_dir), key=lambda x: -x.size_bytes)[:20]
    ]

    return {
        "root_path": scan_result.root_path,
        "scanned_at": scan_result.scanned_at,
        "duration_ms": scan_result.duration_ms,
        "recursive": scan_result.recursive,
        "skipped_count": scan_result.skipped_count,
        "errors": scan_result.errors,
        "summary": {
            "total_items": len(analyzed),
            "total_files": sum(1 for a in analyzed if not a.is_dir),
            "total_dirs": len(scan_result.folders),
            "total_size_bytes": total_size,
            "safe_delete_count": len(safe_items),
            "safe_delete_bytes": sum(a.size_bytes for a in safe_items),
            "review_count": len(review_items),
            "review_bytes": sum(a.size_bytes for a in review_items),
            "keep_count": len(keep_items),
            "keep_bytes": sum(a.size_bytes for a in keep_items),
            "duplicate_groups_count": len(duplicate_groups),
            "duplicate_reclaimable_bytes": sum(
                g["reclaimable_bytes"] for g in duplicate_groups
            ),
        },
        "category_breakdown": category_breakdown,
        "duplicate_groups": duplicate_groups,
        "largest_files": largest_files,
        "folders": [f.to_dict() for f in scan_result.folders],
        "items": [a.to_dict() for a in analyzed],
    }
