"""Desktop API exposed to the pywebview frontend.

Handles file selection dialogs and other desktop-specific operations
that the web UI cannot do natively.
"""
from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Optional

from app import cuda
from desktop import keystore
from desktop.cuda_setup import CudaSetup
from desktop.updates import Updater
from desktop.version import APP_NAME, APP_VERSION, REPO_URL, installer_name


def open_path(path: Path) -> None:
    """Open a file or folder with the system's default app."""
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", str(path)], check=True)


def _windows_dialog(kind: str, title: str, filt: str = "All files|*.*", default_name: str = "") -> Optional[str]:
    """Show a native Windows open/save dialog via PowerShell + WinForms."""
    if kind == "open":
        dialog = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.OpenFileDialog; "
            "$d.Title = '" + title + "'; $d.Filter = '" + filt + "'; "
            "if ($d.ShowDialog() -eq 'OK') { [Console]::Out.WriteLine($d.FileName) }"
        )
    else:
        dialog = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.SaveFileDialog; "
            "$d.Title = '" + title + "'; $d.Filter = '" + filt + "'; "
            "$d.FileName = '" + default_name + "'; "
            "if ($d.ShowDialog() -eq 'OK') { [Console]::Out.WriteLine($d.FileName) }"
        )
    # File names may contain Urdu, which the default console code page can't carry.
    dialog = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; " + dialog
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", dialog],
            capture_output=True, text=True, encoding="utf-8", timeout=600,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[-1].strip()
    except Exception:
        pass
    return None


class DesktopAPI:
    """API exposed to the webview frontend via js_api."""

    def __init__(self) -> None:
        # Underscore: pywebview exposes every public attribute to the page.
        self._updater = Updater(
            app_name=APP_NAME,
            version=APP_VERSION,
            repo_url=REPO_URL,
            installer_name=installer_name,
            open_path=open_path,
        )
        self._cuda = CudaSetup(cuda.folder())

    def update_state(self) -> dict:
        """What the Check for Updates button and the line under it show."""
        return self._updater.state()

    def update_act(self, action: str) -> dict:
        """Do what the Check for Updates button currently offers."""
        if action == "run":
            return self._updater.start()
        if action == "cancel":
            self._updater.cancel()
        elif action == "quit":
            import webview

            for window in list(webview.windows):
                window.destroy()
        return self._updater.state()

    def gpu_state(self) -> dict:
        """What the graphics card part of Settings shows."""
        return self._cuda.state()

    def gpu_act(self, action: str) -> dict:
        if action == "run":
            return self._cuda.start()
        if action == "remove":
            return self._cuda.remove()
        if action == "cancel":
            self._cuda.cancel()
        return self._cuda.state()

    # The saved key only travels over this bridge, never over the local web
    # server, which other programs on the computer could call.
    def save_key(self, key: str, provider: str = "openai") -> dict:
        return {"error": keystore.save(key, provider), "store": keystore.STORE_NAME}

    def load_key(self, provider: str = "openai") -> dict:
        key, error = keystore.load(provider)
        return {"key": key, "error": error}

    def delete_key(self, provider: str = "openai") -> dict:
        return {"error": keystore.delete(provider)}

    def open_link(self, kind: str) -> None:
        """Open one of the app's own links in the browser, or the output folder."""
        if kind == "output":
            from desktop.config import DesktopConfig

            open_path(DesktopConfig().output_dir)
        elif kind == "repo":
            webbrowser.open(REPO_URL)
        elif kind == "issue":
            webbrowser.open(f"{REPO_URL}/issues/new")

    def select_file(self, kind: str = "media") -> Optional[str]:
        """Open a file dialog for a video ("media") or a "cookies" text file.

        On macOS, uses AppleScript to show a native file picker.
        Falls back to an empty string on other platforms.
        """
        import sys

        if sys.platform == "win32" and kind == "cookies":
            return _windows_dialog("open", "Select cookies.txt", "Text files|*.txt|All files|*.*")
        if sys.platform == "win32":
            return _windows_dialog(
                "open",
                "Select video or audio file to dub",
                "Media files|*.mp4;*.mov;*.mkv;*.avi;*.webm;*.wmv;*.flv;*.m4v;*.3gp;*.wav;*.mp3;*.aac;*.flac;*.ogg;*.m4a;*.wma|All files|*.*",
            )
        if sys.platform != "darwin":
            return None

        prompt, types = (
            ("Select cookies.txt", '{"public.text"}')
            if kind == "cookies"
            else ("Select video or audio file to dub", '{"public.movie", "public.audio", "public.item"}')
        )
        script = f'POSIX path of (choose file with prompt "{prompt}" of type {types})'
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=600,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except Exception:
            pass
        return None

    def select_folder(self) -> Optional[str]:
        """Open a folder selection dialog and return the selected folder path."""
        import sys

        if sys.platform != "darwin":
            return None

        script = 'POSIX path of (choose folder with prompt "Select output folder")'
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=600,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except Exception:
            pass
        return None

    def get_system_info(self) -> dict:
        """Return system capabilities."""
        import platform

        mlx_available = False
        try:
            import mlx_whisper  # noqa: F401
            mlx_available = True
        except Exception:
            pass

        return {
            "platform": platform.system(),
            "arch": platform.machine(),
            "mlx_available": mlx_available,
        }

    def save_output(self, job_id: str = "", kind: str = "video") -> Optional[str]:
        """Save a job output (video or subtitle) to a user-chosen location.

        Opens a native macOS "save file name" dialog and copies the file there.
        Returns the saved path, or None if the user cancelled / file is missing.
        """
        import re
        import shutil
        from pathlib import Path

        if not re.match(r"^[0-9a-f]{12}$", job_id or ""):
            return None
        try:
            from desktop.config import DesktopConfig

            out = DesktopConfig().output_dir
        except Exception:
            return None

        if kind == "video":
            src = out / f"{job_id}_dubbed.mp4"
            default_name = f"NexaDub_{job_id}.mp4"
        elif kind == "target":
            src = out / job_id / "subtitles.srt"
            default_name = f"NexaDub_{job_id}_urdu.srt"
        elif kind == "bilingual":
            src = out / job_id / "subtitles_bilingual.srt"
            default_name = f"NexaDub_{job_id}_bilingual.srt"
        elif kind == "source":
            src = out / job_id / "subtitles_source.srt"
            default_name = f"NexaDub_{job_id}_source.srt"
        else:
            return None

        if not src.exists():
            return None

        if sys.platform == "win32":
            dest = _windows_dialog("save", "Save NexaDub output as", "All files|*.*", default_name)
            if not dest:
                return None
        else:
            script = (
                'POSIX path of (choose file name with prompt "Save NexaDub output as" '
                f'default name "{default_name}")'
            )
            try:
                result = subprocess.run(
                    ["osascript", "-e", script],
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
            except Exception:
                return None
            if result.returncode != 0:
                return None
            dest = (result.stdout or "").strip()
        if not dest:
            return None
        try:
            shutil.copyfile(str(src), dest)
            return dest
        except Exception:
            return None
