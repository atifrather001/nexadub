"""Download media using yt-dlp.

yt-dlp supports YouTube plus well over a thousand other sites, so the same
code path works for "any platform" that yt-dlp understands.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable, Optional, Tuple

import yt_dlp


class DownloadError(Exception):
    """A failure whose message is shown to the user.

    ``code`` "youtube_signin" makes the page offer the sign-in options.
    """

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


def explain(error: Exception, cookies_file: str | None, cookies_browser: str | None) -> DownloadError:
    """Turn a yt-dlp error into plain language."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(error)).removeprefix("ERROR: ").strip()
    low = text.lower()
    browser = (cookies_browser or "").capitalize()
    if "not a bot" in low:
        if cookies_file or cookies_browser:
            source = "cookies.txt file" if cookies_file else f"{browser} sign-in"
            return DownloadError(
                f"YouTube didn't accept your {source}. It may have expired or belong to a browser "
                "that isn't signed in to YouTube. Sign in again there, then try once more.", "youtube_signin")
        return DownloadError(
            "YouTube wants you to sign in before it lets this video be downloaded. It does this for some "
            "videos and connections, and it can come and go. Try again later, or let NexaDub use your own "
            "YouTube sign-in.", "youtube_signin")
    if "netscape format" in low:
        return DownloadError(
            "The cookies.txt file can't be read. Export it again in Netscape format.", "youtube_signin")
    if cookies_browser and ("cookie" in low or "dpapi" in low):
        return DownloadError(
            f"NexaDub couldn't read the YouTube sign-in from {browser}. Check that {browser} is installed and "
            "signed in to YouTube, or use a cookies.txt file.", "youtube_signin")
    return DownloadError(f"The video couldn't be downloaded. {text}")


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

    if os.environ.get("NEXADUB_DENO"):  # the one inside the desktop app
        opts["js_runtimes"] = {"deno": {"path": os.environ["NEXADUB_DENO"]}}
    if proxy:
        opts["proxy"] = proxy
    if cookies_file:
        if not Path(cookies_file).is_file():
            raise DownloadError(f"The cookies.txt file isn't there: {cookies_file}", "youtube_signin")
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

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:  # noqa: BLE001 - cookie errors come in many types
        raise explain(exc, cookies_file, cookies_browser) from exc

    title = (info or {}).get("title") or "video"

    # Locate the merged file. Prefer .mp4, fall back to whatever was written.
    candidates = sorted(out_dir.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
    for candidate in candidates:
        if candidate.suffix == ".mp4":
            return candidate, title
    if candidates:
        return candidates[0], title
    raise DownloadError("Download finished but no output file was produced.")
