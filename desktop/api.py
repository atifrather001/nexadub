"""Desktop API exposed to the pywebview frontend.

Handles file selection dialogs and other desktop-specific operations
that the web UI cannot do natively.
"""
from __future__ import annotations

import subprocess
import sys
from typing import Optional


class DesktopAPI:
    """API exposed to the webview frontend via js_api."""

    def select_file(self) -> Optional[str]:
        """Open a file selection dialog and return the selected file path.

        On macOS, uses AppleScript to show a native file picker.
        Falls back to an empty string on other platforms.
        """
        import sys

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
