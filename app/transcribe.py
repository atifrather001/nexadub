"""Speech-to-text using faster-whisper (local, offline)."""
from __future__ import annotations

import logging
import sys
import wave
from pathlib import Path
from typing import Callable, List, Optional

from app import cuda


def _usable_device(device: str, note: Callable[..., None] = lambda message, code="": None) -> str:
    """Return "cpu" when a Windows PC can't use its graphics card, else ``device``.

    "auto" picks the graphics card whenever there is one, and then fails in the
    middle of the work when NVIDIA's libraries are missing, so look before trying.
    """
    if sys.platform != "win32" or device not in ("auto", "cuda"):
        return device
    card = cuda.graphics_card()
    if card is None:
        note("No NVIDIA graphics card was found: transcribing on the processor.")
        return "cpu"
    if not cuda.available():
        note(f"NVIDIA's CUDA files aren't set up for your {card['name']}: transcribing on the processor.", "gpu_setup")
        return "cpu"
    note(f"Transcribing on your {card['name']}.")
    return device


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
    note: Callable[..., None] = lambda message, code="": None,
) -> tuple[List[dict], dict]:
    """Transcribe audio into timestamped segments.

    ``note`` receives messages for the user's log, and a code when the page can
    offer help ("gpu_setup").

    Returns ``(segments, info)`` where each segment is
    ``{"start": float, "end": float, "text": str}``.
    """
    audio = _load_wav_16k_mono(audio_path)
    device = _usable_device(device, note)
    try:
        return _run(audio, model_size, device, compute, language, progress)
    except Exception as exc:  # noqa: BLE001
        # Out of video memory, a driver that is too old, a broken CUDA install…
        # The processor is slower but always works.
        if device == "cpu":
            raise
        logging.exception("Transcription on %r failed, using the CPU", device)
        note(f"The graphics card couldn't be used ({exc}): transcribing on the processor.")
        return _run(audio, model_size, "cpu", compute, language, progress)


def _run(audio, model_size, device, compute, language, progress) -> tuple[List[dict], dict]:
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device=device, compute_type=compute)
    lang = language or None
    generator, info = model.transcribe(
        audio,
        language=lang,
        vad_filter=True,
        beam_size=5,
        # Otherwise one made-up line, often in music, can repeat and replace real speech.
        condition_on_previous_text=False,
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
