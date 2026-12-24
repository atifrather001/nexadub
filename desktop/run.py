"""Desktop entry point for NexaDub.

Launches the FastAPI server on a local port and opens a native pywebview window
pointing at it. Designed to be bundled with PyInstaller/py2app for distribution.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Ensure the parent directory (urdu-dub/) is on sys.path so `desktop` and `app`
# packages can be imported regardless of how this script is launched.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import socket
import threading
import time as _time
import urllib.request

import uvicorn
import webview

from desktop.api import DesktopAPI
from desktop.app import app as fastapi_app, APP_NAME


def find_free_port() -> int:
    """Find a free TCP port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(port: int) -> None:
    """Run the FastAPI app on the given port."""
    uvicorn.run(fastapi_app, host="127.0.0.1", port=port, log_level="warning")


def main() -> None:
    port = find_free_port()

    # Start FastAPI server in a background thread
    server_thread = threading.Thread(target=start_server, args=(port,), daemon=True)
    server_thread.start()

    # Give the server a moment to start
    base_url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(f"{base_url}/healthz", timeout=1.0)
            break
        except Exception:
            _time.sleep(0.1)

    # Open the desktop window with the Desktop API exposed to JavaScript
    api = DesktopAPI()
    webview.create_window(
        title=f"{APP_NAME} — Dub any video into Urdu",
        url=base_url,
        width=1200,
        height=800,
        min_size=(900, 700),
        resizable=True,
        js_api=api,
    )
    webview.start(debug=False)


if __name__ == "__main__":
    main()
