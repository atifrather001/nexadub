"""Find the Firefox profile to read the YouTube sign-in from.

yt-dlp only looks in the usual Profiles folder. Firefox keeps a list of its
profiles in profiles.ini, and they can be anywhere. yt-dlp also skips
cookies.sqlite-wal, where a sign-in made a moment ago can still be.
"""
from __future__ import annotations

import configparser
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

DB = "cookies.sqlite"


def _homes() -> list[Path]:
    """Folders that hold a profiles.ini."""
    if sys.platform == "win32":
        roaming, local = os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")
        found = [Path(roaming) / "Mozilla" / "Firefox"] if roaming else []
        if local:  # Microsoft Store versions: release, beta, nightly
            found += [p / "LocalCache" / "Roaming" / "Mozilla" / "Firefox"
                      for p in sorted(Path(local, "Packages").glob("Mozilla.*"))]
        return found
    if sys.platform == "darwin":
        return [Path.home() / "Library" / "Application Support" / "Firefox"]
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return [config / "mozilla" / "firefox", Path.home() / ".mozilla" / "firefox",
            Path.home() / ".var/app/org.mozilla.firefox/config/mozilla/firefox",
            Path.home() / ".var/app/org.mozilla.firefox/.mozilla/firefox",
            Path.home() / "snap/firefox/common/.mozilla/firefox"]


def _listed(home: Path) -> list[Path]:
    """The profile folders in a profiles.ini."""
    ini = configparser.RawConfigParser(strict=False)
    try:
        ini.read_string((home / "profiles.ini").read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, configparser.Error):
        return []
    return [home / ini[s]["Path"] if ini[s].get("IsRelative", "1") == "1" else Path(ini[s]["Path"])
            for s in ini.sections() if s.startswith("Profile") and ini[s].get("Path")]


def _profiles(home: Path) -> list[Path]:
    folders = _listed(home)
    for pattern in ("Profiles/*", "*"):
        folders += [p for p in home.glob(pattern) if (p / DB).is_file()]
    return list(dict.fromkeys(folders))


def find(chosen: str = "") -> Path | None:
    """The profile used last, or the one in the folder the user chose."""
    if chosen:
        folder = Path(chosen.strip().strip('"'))
        folders = [folder, *_profiles(folder)]
    else:
        folders = [p for home in _homes() for p in _profiles(home)]
    used = [(max(f.stat().st_mtime for f in (p / DB, p / f"{DB}-wal") if f.is_file()), p)
            for p in folders if (p / DB).is_file()]
    return max(used, key=lambda item: item[0])[1] if used else None


def looked(chosen: str = "") -> str:
    """Where ``find`` looked and what was there, for the log."""
    lines = []
    for home in [Path(chosen.strip().strip('"'))] if chosen else _homes():
        if not home.is_dir():
            lines.append(f"{home}: no such folder")
            continue
        profiles = _profiles(home)
        lines.append(f"{home}: {len(profiles)} profiles" + "".join(
            f"; {p}: {'no ' + DB if p.is_dir() else 'no such folder'}" for p in profiles if not (p / DB).is_file()))
    return "Looked for Firefox in " + " | ".join(lines)


def copy_cookies(profile: Path, folder: Path) -> None:
    """Copy the cookies into ``folder``, with those Firefox hasn't merged yet."""
    shutil.copyfile(profile / DB, folder / DB)
    wal = profile / f"{DB}-wal"
    if wal.is_file():
        shutil.copyfile(wal, folder / wal.name)
    with closing(sqlite3.connect(folder / DB)) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
