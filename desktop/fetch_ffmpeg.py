"""Download the ffmpeg/ffprobe programs that ship inside the installers.

Files go to vendor/<platform>/ and are pinned by SHA-256. Run by the build
scripts; needs only the standard library.
"""
from __future__ import annotations

import gzip
import hashlib
import ssl
import sys
import urllib.request
from pathlib import Path

BASE = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/"
FILES = {
    "darwin": {
        "ffmpeg": ("ffmpeg-darwin-arm64", "a90e3db6a3fd35f6074b013f948b1aa45b31c6375489d39e572bea3f18336584"),
        "ffprobe": ("ffprobe-darwin-arm64", "bb2db6f5d8cef919da12fbf592119a987202a8c060a886f3cab091f9cab90b64"),
    },
    "win32": {
        "ffmpeg.exe": ("ffmpeg-win32-x64", "04e1307997530f9cf2fe35cba2ca7e8875ca91da02f89d6c7243df819c94ad00"),
        "ffprobe.exe": ("ffprobe-win32-x64", "3a7e2dc003dc2cd1472827e4c7c4f056ae1ae0ae7c5bbc580c99b49827351ba4"),
    },
}


def _context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "vendor" / sys.platform
    out.mkdir(parents=True, exist_ok=True)
    for name, (remote, digest) in FILES[sys.platform].items():
        dest = out / name
        if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == digest:
            continue
        with urllib.request.urlopen(BASE + remote + ".gz", context=_context(), timeout=120) as res:
            data = gzip.decompress(res.read())
        if hashlib.sha256(data).hexdigest() != digest:
            raise SystemExit(f"{remote}: checksum mismatch")
        dest.write_bytes(data)
        dest.chmod(0o755)
        print(f"fetched {dest}")


if __name__ == "__main__":
    main()
