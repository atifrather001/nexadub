"""Download media using yt-dlp.

yt-dlp supports YouTube plus well over a thousand other sites, so the same
code path works for "any platform" that yt-dlp understands.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Callable, Optional, Tuple

import yt_dlp
from yt_dlp import cookies

from app import firefox


class DownloadError(Exception):
    """A failure whose message is shown to the user.

    ``code`` "youtube_signin" makes the page offer the sign-in options.
    ``detail`` is the original error, for the log.
    """

    def __init__(self, message: str, code: str = "", detail: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.detail = detail


def browser_found(browser: str, profile: str = "") -> Optional[bool]:
    """Whether Firefox has a profile here. None for browsers this can't tell.

    Only looks for the file; it isn't opened.
    """
    return firefox.find(profile) is not None if browser == "firefox" else None


def _use_firefox(opts: dict, chosen: str, folder: Path) -> None:
    """Point yt-dlp at a copy of the cookies of the Firefox profile in use."""
    try:
        profile = firefox.find(chosen)
        if profile is None:
            raise FileNotFoundError(firefox.looked(chosen))
        firefox.copy_cookies(profile, folder)
    except Exception as exc:  # noqa: BLE001 - explain() tells them apart
        raise cookies.CookieLoadError(str(exc)) from exc
    opts["cookiesfrombrowser"] = ("firefox", str(folder))


def _signed_in(jar) -> Optional[bool]:
    """Whether the cookies hold a YouTube sign-in. None when there are none to look at."""
    if jar is None:
        return None
    return any(c.name in ("SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID")
               and c.domain.lstrip(".").endswith("youtube.com") for c in jar)


def explain(
    error: BaseException, cookies_file: str | None, cookies_browser: str | None, signed_in: Optional[bool] = None,
) -> DownloadError:
    """Turn a yt-dlp error into plain language.

    ``signed_in`` says whether the cookies that were read hold a YouTube sign-in.
    """
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(error)).removeprefix("ERROR: ").strip()
    low = text.lower()
    browser = (cookies_browser or "").capitalize()

    def signin(message: str) -> DownloadError:
        return DownloadError(message, "youtube_signin", text)

    # yt-dlp wraps the reason it couldn't load cookies: look through the chain.
    chain, cause = [], error
    while cause is not None and cause not in chain:
        chain.append(cause)
        cause = cause.__cause__ or cause.__context__
    if any(isinstance(e, cookies.CookieLoadError) for e in chain):
        if "netscape format" in low:
            return signin("The cookies.txt file can't be read. Export it again in Netscape format.")
        if not cookies_browser:
            return signin("The cookies.txt file can't be read.")
        if any(isinstance(e, PermissionError) for e in chain):
            return signin(
                f"This computer didn't let NexaDub open {browser}'s sign-in data. Close {browser} and try again, "
                "or use a cookies.txt file.")
        if any(isinstance(e, FileNotFoundError) for e in chain):
            return signin(
                f"NexaDub can't find {browser}'s sign-in data. If {browser} is installed, type about:profiles in its "
                "address bar, copy the Root Directory of the profile in use, and paste it under YouTube sign-in.")
        return signin(
            f"NexaDub found {browser} but couldn't read its sign-in data. The log shows the reason. "
            "You can use a cookies.txt file instead.")

    bot = "not a bot" in low
    if bot or "--cookies" in low:
        source = "cookies.txt file" if cookies_file else browser
        if source and signed_in is False and "[youtube" in low:
            return signin(
                f"Your {source} was read, but it isn't signed in to YouTube. Sign in to YouTube there, then try again."
                if cookies_file else
                f"{browser} was found, but it isn't signed in to YouTube. Open {browser}, sign in to YouTube in a "
                "normal window, not a private one, then try again.")
        if bot and source:
            return signin(
                f"YouTube didn't accept the sign-in from your {source}. It may have expired. Sign in to YouTube "
                "again there, then try once more.")
        if bot:
            return signin(
                "YouTube wants you to sign in before it lets this video be downloaded. It does this for some "
                "videos and connections, and it can come and go. Try again later, or let NexaDub use your own "
                "YouTube sign-in.")
        # Age limits, private videos, members only: keep the site's words, drop yt-dlp's command line help.
        reason = re.split(r"\.?\s+(?:Use|Try|Pass)\s+--cookies", text, maxsplit=1)[0]
        reason = re.sub(r"^\[[^\]]+\]\s+(?:\S+:\s+)?", "", reason).rstrip(".")
        if source:
            return signin(f"This video needs an account that is allowed to watch it, and the sign-in from your "
                          f"{source} wasn't enough. The site says: {reason}.")
        return signin(f"This video can only be downloaded with a sign-in. The site says: {reason}.")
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
    firefox_profile: str = "",
) -> Tuple[Path, str]:
    """Download a video (and merge its audio) into ``out_dir``.

    ``cookies_file`` is a Netscape cookies.txt path; ``cookies_browser`` is a
    browser name (chrome, safari, firefox, ...) to read cookies from. Either
    keeps YouTube's "sign in to confirm you're not a bot" check happy.

    ``firefox_profile`` is the profile folder, for when it can't be found.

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

    jar = None
    try:
        # Firefox's cookies are read from a copy, which is deleted right after the download.
        with tempfile.TemporaryDirectory(prefix="nexadub") as tmp:
            if cookies_browser == "firefox":
                _use_firefox(opts, firefox_profile, Path(tmp))
            with yt_dlp.YoutubeDL(opts) as ydl:
                if cookies_file or cookies_browser:
                    jar = ydl.cookiejar  # loads them, so a problem there is reported first
                info = ydl.extract_info(url, download=True)
    except Exception as exc:  # noqa: BLE001 - cookie errors come in many types
        raise explain(exc, cookies_file, cookies_browser, _signed_in(jar)) from exc

    title = (info or {}).get("title") or "video"

    # Locate the merged file. Prefer .mp4, fall back to whatever was written.
    candidates = sorted(out_dir.glob("source.*"), key=lambda p: p.stat().st_size, reverse=True)
    for candidate in candidates:
        if candidate.suffix == ".mp4":
            return candidate, title
    if candidates:
        return candidates[0], title
    raise DownloadError("Download finished but no output file was produced.")
