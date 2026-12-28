"""Small on-disk cache so a failed run can resume without redoing work.

The transcript cache is keyed by a hash of the extracted audio, so retrying
the same video skips transcription and (when already done) translation.
TTS audio is cached per voice + text pair as well.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Optional


# Change this when transcription changes, so saved transcripts are made again.
_TRANSCRIPT_VERSION = 2


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cache_root(output_dir: Path) -> Path:
    root = Path(output_dir) / "_cache"
    root.mkdir(parents=True, exist_ok=True)
    return root


def transcript_path(output_dir: Path, audio_key: str) -> Path:
    return cache_root(output_dir) / f"{audio_key}.json"


def load_transcript(
    output_dir: Path, audio_key: str, model: str, source_language: str = ""
) -> Optional[dict]:
    path = transcript_path(output_dir, audio_key)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if data.get("version") != _TRANSCRIPT_VERSION:
        return None
    if data.get("model") != model or not data.get("segments"):
        return None
    # The language the user chose, not the detected one: choosing it changes the transcript.
    if data.get("source_language", "") != (source_language or ""):
        return None
    return data


def save_transcript(
    output_dir: Path,
    audio_key: str,
    model: str,
    info: dict,
    segments: list,
    source_language: str = "",
    translation_key: Optional[str] = None,
) -> Path:
    path = transcript_path(output_dir, audio_key)
    payload = {
        "version": _TRANSCRIPT_VERSION,
        "model": model,
        "language": info.get("language"),
        "duration": info.get("duration"),
        "source_language": source_language or "",
        "translation_key": translation_key,
        "segments": segments,
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return path


def tts_cache_path(output_dir: Path, key: str) -> Path:
    folder = cache_root(output_dir) / "tts"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{key}.wav"
