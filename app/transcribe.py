"""Speech-to-text using faster-whisper (local, offline)."""
from __future__ import annotations

import wave
from pathlib import Path
from typing import Callable, List, Optional


def _load_wav_16k_mono(audio_path: Path):
    """Load our 16 kHz mono s16 WAV as a float32 numpy array.

    We pass a numpy array to faster-whisper instead of a file path. That skips
    faster-whisper's ``decode_audio`` helper, which is incompatible with
    PyAV 19 (it passes the removed ``metadata_errors`` keyword to ``av.open``).
    faster-whisper accepts float32 mono audio at its 16 kHz sampling rate,
    which is exactly what our ffmpeg extraction step produces.
    """
    import numpy as np

    with wave.open(str(audio_path), "rb") as fh:
        channels = fh.getnchannels()
        rate = fh.getframerate()
        width = fh.getsampwidth()
        raw = fh.readframes(fh.getnframes())

    if channels != 1 or rate != 16000 or width != 2:
        raise ValueError(
            f"Expected a 16 kHz mono 16-bit WAV, got "
            f"{rate} Hz / {channels} channel(s) / {width * 8}-bit"
        )

    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(
    audio_path: Path,
    model_size: str,
    device: str,
    compute: str,
    language: str,
    progress: Optional[Callable[[float, str], None]] = None,
) -> tuple[List[dict], dict]:
    """Transcribe audio into timestamped segments.

    Returns ``(segments, info)`` where each segment is
    ``{"start": float, "end": float, "text": str}``.
    """
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device=device, compute_type=compute)
    audio = _load_wav_16k_mono(audio_path)
    lang = language or None
    generator, info = model.transcribe(
        audio,
        language=lang,
        vad_filter=True,
        beam_size=5,
    )
    duration = float(info.duration or 0.0)

    segments: List[dict] = []
    for seg in generator:
        text = seg.text.strip()
        if not text:
            continue
        segments.append(
            {"start": float(seg.start), "end": float(seg.end), "text": text}
        )
        if progress and duration > 0:
            progress(min(float(seg.end) / duration, 1.0), "transcribing")

    return segments, {"language": info.language, "duration": duration}
