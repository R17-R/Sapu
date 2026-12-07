from __future__ import annotations

import argparse
import ctypes
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

from backend.main import app, set_webview_window

LOG_FILE = Path(__file__).resolve().parent / "data" / "app.log"


def _ensure_stdio() -> None:
    """Ensure sys.stdout and sys.stderr are valid writable streams under pythonw.exe."""
    if sys.stdout is None or sys.stderr is None:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        log_stream = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_stream
        if sys.stderr is None:
            sys.stderr = log_stream


def _show_error_dialog(message: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(
            None,
            message,
            "FolderSweep Startup Error",
            0x10,  # MB_ICONERROR
        )
    except Exception:
        pass


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_server(url: str, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


def _start_server(port: int) -> uvicorn.Server:
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server


def main() -> None:
    _ensure_stdio()

    parser = argparse.ArgumentParser(description="FolderSweep — PC Folder Cleanup App")
    parser.add_argument(
        "--web",
        action="store_true",
        help="Run as a local web server and open in default browser instead of native desktop window.",
    )
    parser.add_argument("--port", type=int, default=0, help="Port to bind on 127.0.0.1.")
    args = parser.parse_args()

    port = args.port or _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    server = _start_server(port)

    if not _wait_for_server(f"{base_url}/api/health"):
        raise RuntimeError("Local backend server failed to start.")

    if args.web:
        print(f"FolderSweep running at {base_url}")
        webbrowser.open(base_url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            server.should_exit = True
        return

    import webview

    window = webview.create_window(
        title="FolderSweep v0.3",
        url=base_url,
        width=1320,
        height=840,
        min_size=(980, 660),
    )
    set_webview_window(window)
    try:
        webview.start(debug=False)
    finally:
        server.should_exit = True


if __name__ == "__main__":
    try:
        main()
    except Exception:
        _ensure_stdio()
        err_text = traceback.format_exc()
        print(err_text, file=sys.stderr, flush=True)
        _show_error_dialog(f"FolderSweep failed to start:\n\n{err_text}")
        sys.exit(1)
