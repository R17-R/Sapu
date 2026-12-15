"""Safety net for every test run.

No test may move real files to the Recycle Bin, open files or Explorer
windows, show folder dialogs, or write to the real history / preview cache.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

_TEMP_ROOT = os.path.normcase(os.path.realpath(tempfile.gettempdir()))


def _inside_temp(p: str) -> bool:
    real = os.path.normcase(os.path.realpath(p))
    return real == _TEMP_ROOT or real.startswith(_TEMP_ROOT + os.sep)


def _safe_send2trash(p: str) -> None:
    """Stand-in for send2trash: only deletes inside the temp folder."""
    if not _inside_temp(str(p)):
        raise RuntimeError(f"Test tried to recycle a non-temp path: {p}")
    target = Path(p)
    if target.is_dir():
        shutil.rmtree(target)
    elif target.exists():
        target.unlink()


class _NoProcess:
    def __init__(self, *args, **kwargs):
        self.args = args

    def wait(self, *a, **k):
        return 0


class _DummyTk:
    def __init__(self, *a, **k):
        pass

    def withdraw(self):
        pass

    def attributes(self, *a, **k):
        pass

    def destroy(self):
        pass


@pytest.fixture(autouse=True)
def _sapu_safety(monkeypatch, tmp_path_factory):
    import backend.cleaner as cleaner
    import backend.main as main
    import backend.previewer as previewer

    sandbox = tmp_path_factory.mktemp("sapu_data")
    monkeypatch.setattr(cleaner, "send2trash", _safe_send2trash)
    monkeypatch.setattr(cleaner, "DEFAULT_HISTORY_PATH", sandbox / "cleanup_history.json")
    monkeypatch.setattr(previewer, "DEFAULT_PREVIEW_CACHE_DIR", sandbox / "preview_cache")
    monkeypatch.setattr(main.subprocess, "Popen", _NoProcess)
    monkeypatch.setattr(main.webbrowser, "open", lambda *a, **k: True)
    if hasattr(os, "startfile"):
        monkeypatch.setattr(os, "startfile", lambda *a, **k: None)
    try:
        import tkinter
        from tkinter import filedialog

        monkeypatch.setattr(tkinter, "Tk", _DummyTk)
        monkeypatch.setattr(filedialog, "askdirectory", lambda *a, **k: "")
    except Exception:
        pass
    yield
