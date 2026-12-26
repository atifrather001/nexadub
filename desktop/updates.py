"""Check for updates, working the same way as in NexaShot and NexaReel.

One click looks up the newest GitHub release, downloads the installer for this
computer into Downloads, checks it against the SHA-256 GitHub publishes for it,
and opens it. The user finishes the install. The network is only used after a
click.
"""
from __future__ import annotations

import hashlib
import logging
import re
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

import httpx

STALL_SECONDS = 60.0  # give up when nothing arrives for this long


class UpdateError(Exception):
    """A failure whose message is shown to the user."""


class _Cancelled(Exception):
    pass


def parse_version(value: object) -> Optional[tuple[int, ...]]:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(value or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(candidate: str, current: str) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return bool(a and b and a > b)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Updater:
    def __init__(
        self,
        *,
        app_name: str,
        version: str,
        repo_url: str,
        installer_name: Callable[[str, str], Optional[str]],
        open_path: Callable[[Path], None],
        platform: str = sys.platform,
        downloads_dir: Optional[Path] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.app = app_name
        self.version = version
        self.repo_url = repo_url
        self.platform = platform
        self._installer_name = installer_name
        self._open_path = open_path
        self._downloads = downloads_dir or Path.home() / "Downloads"
        self._transport = transport
        self._cancel = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._state = self._describe("idle")

    # --- what the button and the line under it say -------------------------
    def _describe(self, status: str, **p) -> dict:
        base = {"status": status, "current": self.version, "text": "",
                "button": "Check for Updates", "action": "run"}
        if status == "checking":
            base.update(text="Checking for updates…", button="Cancel", action="cancel")
        elif status == "current":
            base.update(text=f"{self.app} {self.version} is the newest version.")
        elif status == "downloading":
            got, total = round(p["received"] / 1e6), round(p["total"] / 1e6)
            base.update(
                text=f"Downloading {self.app} {p['version']}: {got} of {total} MB",
                button="Cancel", action="cancel",
                received=p["received"], total=p["total"],
            )
        elif status == "ready":
            if not p["opened"]:
                how = f"It's in your Downloads folder. Quit {self.app}, then open it from there."
            elif self.platform == "darwin":
                how = f"Quit {self.app}, then drag the new one into Applications and choose Replace."
            else:
                how = f"Quit {self.app}, then follow the installer."
            base.update(
                text=f"{self.app} {p['version']} is downloaded. {how} Let any dub in progress finish first.",
                button=f"Quit {self.app}", action="quit",
            )
        elif status == "error":
            base.update(text=p["error"], button="Try Again")
        return base

    def state(self) -> dict:
        return dict(self._state)

    def cancel(self) -> None:
        self._cancel.set()

    def start(self) -> dict:
        """Start a check in the background unless one is already running."""
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._cancel.clear()
                self._state = self._describe("checking")
                self._thread = threading.Thread(target=self.run, daemon=True)
                self._thread.start()
        return self.state()

    def run(self) -> dict:
        try:
            self._state = self._run()
        except _Cancelled:
            self._state = self._describe("idle")
        except UpdateError as exc:
            self._state = self._describe("error", error=str(exc))
        except httpx.HTTPError:
            self._state = self._describe(
                "error", error="Couldn't reach GitHub. Check your internet connection and try again.")
        except PermissionError:
            self._state = self._describe(
                "error", error=f"{self.app} can't save to your Downloads folder.")
        except Exception:  # noqa: BLE001
            logging.exception("Update failed")
            self._state = self._describe("error", error="The update didn't work. Try again later.")
        return self.state()

    # --- the work ----------------------------------------------------------
    def _check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise _Cancelled

    def _run(self) -> dict:
        with httpx.Client(follow_redirects=True, timeout=STALL_SECONDS, transport=self._transport) as client:
            release = self._latest_release(client)
            self._check_cancelled()
            parsed = parse_version(release.get("tag_name"))
            if not parsed:
                raise UpdateError("GitHub's answer couldn't be read. Try again later.")
            version = ".".join(map(str, parsed))
            if not is_newer(version, self.version):
                return self._describe("current")
            name = self._installer_name(version, self.platform)
            asset = next((a for a in release.get("assets") or []
                          if a.get("name") == name and a.get("state") != "starter"), None)
            if not asset:
                raise UpdateError(
                    f"{self.app} {version} is out, but its installer for this computer "
                    "isn't available yet. Try again later.")
            path = self._download(client, asset, version)
        self._check_cancelled()
        try:
            self._open_path(path)
            opened = True
        except Exception:  # noqa: BLE001
            opened = False
        return self._describe("ready", version=version, opened=opened)

    def _latest_release(self, client: httpx.Client) -> dict:
        api = self.repo_url.replace("https://github.com/", "https://api.github.com/repos/")
        res = client.get(f"{api}/releases/latest", headers={"Accept": "application/vnd.github+json"})
        if res.status_code in (403, 429):
            raise UpdateError("GitHub is limiting requests from your network. Try again in an hour.")
        if res.status_code != 200:
            raise UpdateError(f"GitHub couldn't be checked (error {res.status_code}). Try again later.")
        try:
            data = res.json()
        except ValueError:
            data = None
        return data if isinstance(data, dict) else {}

    def _download(self, client: httpx.Client, asset: dict, version: str) -> Path:
        m = re.fullmatch(r"sha256:([0-9a-f]{64})", str(asset.get("digest") or "").lower())
        url = str(asset.get("browser_download_url") or "")
        if not m or not url.startswith(f"{self.repo_url}/releases/download/"):
            raise UpdateError(f"The {version} installer couldn't be verified, so it wasn't downloaded.")
        digest = m.group(1)

        # Already downloaded earlier? Use it. A different file with that name is left alone.
        base = self._downloads / asset["name"]
        path, i = base, 2
        while path.exists():
            if path.is_file() and _sha256(path) == digest:
                return path
            path = base.with_name(f"{base.stem} ({i}){base.suffix}")
            i += 1

        self._downloads.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".download")
        total = int(asset.get("size") or 0)
        received = 0
        self._state = self._describe("downloading", version=version, received=0, total=total)
        try:
            h = hashlib.sha256()
            with client.stream("GET", url) as res, open(part, "wb") as out:
                if res.status_code != 200:
                    raise UpdateError(f"The download failed (error {res.status_code}). Try again later.")
                for chunk in res.iter_bytes(1 << 18):
                    self._check_cancelled()
                    out.write(chunk)
                    h.update(chunk)
                    received += len(chunk)
                    self._state = self._describe(
                        "downloading", version=version, received=received, total=total)
            if h.hexdigest() != digest:
                raise UpdateError("The download was damaged, so it was deleted. Try again.")
            part.replace(path)
        finally:
            part.unlink(missing_ok=True)
        return path
