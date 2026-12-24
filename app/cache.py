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


def load_transcript(output_dir: Path, audio_key: str, model: str) -> Optional[dict]:
    path = transcript_path(output_dir, audio_key)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if data.get("model") != model or not data.get("segments"):
        return None
    return data


def save_transcript(
    output_dir: Path,
    audio_key: str,
    model: str,
    info: dict,
    segments: list,
    translation_backend: Optional[str] = None,
    llm_correct: bool = False,
) -> Path:
    path = transcript_path(output_dir, audio_key)
    payload = {
        "model": model,
        "language": info.get("language"),
        "duration": info.get("duration"),
        "translation_backend": translation_backend,
        "llm_correct": llm_correct,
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
