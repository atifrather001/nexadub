"""Desktop API exposed to the pywebview frontend.

Handles file selection dialogs and other desktop-specific operations
that the web UI cannot do natively.
"""
from __future__ import annotations

import subprocess
import sys
from typing import Optional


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
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", dialog],
            capture_output=True, text=True, timeout=600,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[-1].strip()
    except Exception:
        pass
    return None


class DesktopAPI:
    """API exposed to the webview frontend via js_api."""

    def select_file(self) -> Optional[str]:
        """Open a file selection dialog and return the selected file path.

        On macOS, uses AppleScript to show a native file picker.
        Falls back to an empty string on other platforms.
        """
        import sys

        if sys.platform == "win32":
            return _windows_dialog(
                "open",
                "Select video or audio file to dub",
                "Media files|*.mp4;*.mov;*.mkv;*.avi;*.webm;*.wmv;*.flv;*.m4v;*.3gp;*.wav;*.mp3;*.aac;*.flac;*.ogg;*.m4a;*.wma|All files|*.*",
            )
        if sys.platform != "darwin":
            return None

        script = (
            'POSIX path of (choose file with prompt '
            '"Select video or audio file to dub" '
            'of type {"public.movie", "public.audio", "public.item"})'
        )
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=30,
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
                timeout=30,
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
