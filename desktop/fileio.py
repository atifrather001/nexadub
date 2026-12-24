"""Local file input handling for the desktop app.

Provides utilities for selecting local media files and copying them into
the job workspace.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional


VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv", ".flv", ".m4v", ".3gp",
}
AUDIO_EXTENSIONS = {".wav", ".mp3", ".aac", ".flac", ".ogg", ".m4a", ".wma"}


def is_media_file(path: Path) -> bool:
    """Return True if the file has a recognized video or audio extension."""
    return path.suffix.lower() in VIDEO_EXTENSIONS | AUDIO_EXTENSIONS


def copy_to_workspace(src: Path, job_dir: Path) -> Path:
    """Copy a local media file into the job workspace.

    Returns the path to the copied file.
    """
    job_dir.mkdir(parents=True, exist_ok=True)
    dst = job_dir / f"source{src.suffix.lower()}"
    shutil.copy2(src, dst)
    return dst


def file_size_mb(path: Path) -> float:
    """Return file size in megabytes."""
    return path.stat().st_size / (1024 * 1024)
