"""Check GitHub for a newer Sapu PC release. Only runs when the user clicks the button."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any, Callable

RELEASES_URL = "https://github.com/R17-R/Sapu/releases"
_API_URL = "https://api.github.com/repos/R17-R/Sapu/releases/latest"


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:3])


def _fetch_latest() -> dict[str, Any]:
    req = urllib.request.Request(
        _API_URL, headers={"User-Agent": "SapuPC-update-check", "Accept": "application/vnd.github+json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:  # nothing about the user is sent
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # no published (non pre-release) release yet
            return {}
        raise


def check_for_update(current: str, fetch: Callable[[], dict[str, Any]] = _fetch_latest) -> dict[str, Any]:
    data = fetch()
    latest = str(data.get("tag_name", "")).lstrip("vV")
    return {
        "current": current,
        "latest": latest,
        "newer": bool(_version(latest)) and _version(latest) > _version(current),
        "url": RELEASES_URL,
    }
