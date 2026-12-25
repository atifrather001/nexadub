"""Download media using yt-dlp.

yt-dlp supports YouTube plus well over a thousand other sites, so the same
code path works for "any platform" that yt-dlp understands.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional, Tuple

import yt_dlp


class DownloadError(Exception):
    pass


def download_video(
    url: str,
    out_dir: Path,
    max_height: int,
    max_duration: int,
    progress: Optional[Callable[[float, str], None]] = None,
    proxy: Optional[str] = None,
    cookies_file: Optional[str] = None,
    cookies_browser: Optional[str] = None,
) -> Tuple[Path, str]:
    """Download a video (and merge its audio) into ``out_dir``.

    ``cookies_file`` is a Netscape cookies.txt path; ``cookies_browser`` is a
    browser name (chrome, safari, firefox, ...) to read cookies from. Either
    keeps YouTube's "sign in to confirm you're not a bot" check happy.

    Returns ``(path, title)``.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / "source.%(ext)s")

    def hook(d):
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            downloaded = d.get("downloaded_bytes") or 0
            if total and progress:
                progress(min(downloaded / total, 1.0), "downloading")
        elif status == "finished" and progress:
            progress(1.0, "downloading")

    # Prefer H.264 (avc1) video: the desktop app's WKWebView player cannot
    # decode AV1, which YouTube sometimes serves by default.
    format_sel = (
        f"bestvideo[height<={max_height}][vcodec^=avc1]+bestaudio[ext=m4a]/"
        f"bestvideo[height<={max_height}][vcodec^=avc1]+bestaudio/"
        f"bestvideo[height<={max_height}]+bestaudio/"
        f"best[height<={max_height}]/best"
    )

    opts = {
        "format": format_sel,
        "merge_output_format": "mp4",
        "outtmpl": template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": True,
        "progress_hooks": [hook],
        "socket_timeout": 30,
        "retries": 3,
    }

    if proxy:
        opts["proxy"] = proxy
    if cookies_file:
        opts["cookiefile"] = cookies_file
    if cookies_browser:
        opts["cookiesfrombrowser"] = (cookies_browser,)

    if max_duration > 0:
        def match_filter(info_dict):
            dur = info_dict.get("duration")
            if dur and dur > max_duration:
                return f"video duration {dur}s exceeds the {max_duration}s limit"
            return None

        opts["match_filter"] = match_filter

    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)

    title = (info or {}).get("title") or "video"

    # Locate the merged file. Prefer .mp4, fall back to whatever was written.
    candidates = sorted(out_dir.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
    for candidate in candidates:
        if candidate.suffix == ".mp4":
            return candidate, title
    if candidates:
        return candidates[0], title
    raise DownloadError("Download finished but no output file was produced.")
