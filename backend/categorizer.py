from __future__ import annotations

from backend.scanner import ScannedItem

CATEGORY_TEMP = "Temp & Partial"
CATEGORY_INSTALLERS = "Installers & Setup"
CATEGORY_ARCHIVES = "Archives & Disk Images"
CATEGORY_DOCUMENTS = "Documents"
CATEGORY_IMAGES = "Images"
CATEGORY_VIDEOS = "Videos"
CATEGORY_AUDIO = "Audio"
CATEGORY_CODE_DATA = "Code & Data"
CATEGORY_FOLDERS = "Folders"
CATEGORY_OTHER = "Other"

ALL_CATEGORIES = [
    CATEGORY_TEMP,
    CATEGORY_INSTALLERS,
    CATEGORY_ARCHIVES,
    CATEGORY_DOCUMENTS,
    CATEGORY_IMAGES,
    CATEGORY_VIDEOS,
    CATEGORY_AUDIO,
    CATEGORY_CODE_DATA,
    CATEGORY_FOLDERS,
    CATEGORY_OTHER,
]

EXTENSION_MAP: dict[str, str] = {
    # Temp & Partial
    ".tmp": CATEGORY_TEMP,
    ".temp": CATEGORY_TEMP,
    ".crdownload": CATEGORY_TEMP,
    ".part": CATEGORY_TEMP,
    ".opdownload": CATEGORY_TEMP,
    ".download": CATEGORY_TEMP,
    ".bak": CATEGORY_TEMP,
    ".old": CATEGORY_TEMP,
    # Installers & Setup
    ".exe": CATEGORY_INSTALLERS,
    ".msi": CATEGORY_INSTALLERS,
    ".msix": CATEGORY_INSTALLERS,
    ".msp": CATEGORY_INSTALLERS,
    ".appx": CATEGORY_INSTALLERS,
    ".appxbundle": CATEGORY_INSTALLERS,
    ".dmg": CATEGORY_INSTALLERS,
    ".pkg": CATEGORY_INSTALLERS,
    ".deb": CATEGORY_INSTALLERS,
    ".rpm": CATEGORY_INSTALLERS,
    ".appimage": CATEGORY_INSTALLERS,
    # Archives & Disk Images
    ".zip": CATEGORY_ARCHIVES,
    ".rar": CATEGORY_ARCHIVES,
    ".7z": CATEGORY_ARCHIVES,
    ".tar": CATEGORY_ARCHIVES,
    ".gz": CATEGORY_ARCHIVES,
    ".tgz": CATEGORY_ARCHIVES,
    ".bz2": CATEGORY_ARCHIVES,
    ".xz": CATEGORY_ARCHIVES,
    ".iso": CATEGORY_ARCHIVES,
    ".img": CATEGORY_ARCHIVES,
    ".cab": CATEGORY_ARCHIVES,
    # Documents
    ".pdf": CATEGORY_DOCUMENTS,
    ".doc": CATEGORY_DOCUMENTS,
    ".docx": CATEGORY_DOCUMENTS,
    ".xls": CATEGORY_DOCUMENTS,
    ".xlsx": CATEGORY_DOCUMENTS,
    ".ppt": CATEGORY_DOCUMENTS,
    ".pptx": CATEGORY_DOCUMENTS,
    ".txt": CATEGORY_DOCUMENTS,
    ".rtf": CATEGORY_DOCUMENTS,
    ".csv": CATEGORY_DOCUMENTS,
    ".md": CATEGORY_DOCUMENTS,
    ".epub": CATEGORY_DOCUMENTS,
    ".odt": CATEGORY_DOCUMENTS,
    ".ods": CATEGORY_DOCUMENTS,
    # Images
    ".jpg": CATEGORY_IMAGES,
    ".jpeg": CATEGORY_IMAGES,
    ".png": CATEGORY_IMAGES,
    ".gif": CATEGORY_IMAGES,
    ".webp": CATEGORY_IMAGES,
    ".svg": CATEGORY_IMAGES,
    ".heic": CATEGORY_IMAGES,
    ".heif": CATEGORY_IMAGES,
    ".bmp": CATEGORY_IMAGES,
    ".ico": CATEGORY_IMAGES,
    ".tif": CATEGORY_IMAGES,
    ".tiff": CATEGORY_IMAGES,
    ".raw": CATEGORY_IMAGES,
    ".psd": CATEGORY_IMAGES,
    # Videos
    ".mp4": CATEGORY_VIDEOS,
    ".mkv": CATEGORY_VIDEOS,
    ".avi": CATEGORY_VIDEOS,
    ".mov": CATEGORY_VIDEOS,
    ".webm": CATEGORY_VIDEOS,
    ".wmv": CATEGORY_VIDEOS,
    ".flv": CATEGORY_VIDEOS,
    ".m4v": CATEGORY_VIDEOS,
    # Audio
    ".mp3": CATEGORY_AUDIO,
    ".wav": CATEGORY_AUDIO,
    ".flac": CATEGORY_AUDIO,
    ".aac": CATEGORY_AUDIO,
    ".ogg": CATEGORY_AUDIO,
    ".m4a": CATEGORY_AUDIO,
    ".wma": CATEGORY_AUDIO,
    ".opus": CATEGORY_AUDIO,
    # Code & Data
    ".json": CATEGORY_CODE_DATA,
    ".xml": CATEGORY_CODE_DATA,
    ".yaml": CATEGORY_CODE_DATA,
    ".yml": CATEGORY_CODE_DATA,
    ".sql": CATEGORY_CODE_DATA,
    ".sqlite": CATEGORY_CODE_DATA,
    ".db": CATEGORY_CODE_DATA,
    ".log": CATEGORY_CODE_DATA,
    ".dmp": CATEGORY_CODE_DATA,
    ".py": CATEGORY_CODE_DATA,
    ".js": CATEGORY_CODE_DATA,
    ".ts": CATEGORY_CODE_DATA,
    ".html": CATEGORY_CODE_DATA,
    ".css": CATEGORY_CODE_DATA,
    ".ini": CATEGORY_CODE_DATA,
    ".cfg": CATEGORY_CODE_DATA,
    ".ps1": CATEGORY_CODE_DATA,
    ".bat": CATEGORY_CODE_DATA,
    ".sh": CATEGORY_CODE_DATA,
}


def categorize_item(item: ScannedItem) -> str:
    """Classify a scanned file or folder into a user-facing cleanup category."""
    if item.is_dir:
        return CATEGORY_FOLDERS

    name_lower = item.name.lower()

    # Office lock/temp files (e.g. ~$report.docx) or OS thumbnail caches
    if name_lower.startswith("~$") or name_lower in {"thumbs.db", "desktop.ini", ".ds_store"}:
        return CATEGORY_TEMP

    if item.extension in EXTENSION_MAP:
        return EXTENSION_MAP[item.extension]

    return CATEGORY_OTHER
