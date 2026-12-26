"""Speech-to-text using faster-whisper (local, offline)."""
from __future__ import annotations

import ctypes
import logging
import sys
import wave
from pathlib import Path
from typing import Callable, List, Optional

# What faster-whisper needs from NVIDIA CUDA 12 / cuDNN 9. A graphics card and
# its driver are not enough: these come with a separate download.
_CUDA_DLLS = ("cublas64_12.dll", "cudnn_ops64_9.dll")


def _usable_device(device: str) -> str:
    """Return "cpu" when a Windows PC lacks the NVIDIA libraries, else ``device``.

    "auto" picks the graphics card whenever there is one, and then fails in the
    middle of the work ("Library cublas64_12.dll is not found"). A missing cuDNN
    can even end the whole program, so look before trying.
    """
    if sys.platform != "win32" or device not in ("auto", "cuda"):
        return device
    try:
        for name in _CUDA_DLLS:
            ctypes.WinDLL(name, winmode=0)
    except OSError:
        return "cpu"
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
    note: Callable[[str], None] = lambda message: None,
) -> tuple[List[dict], dict]:
    """Transcribe audio into timestamped segments.

    ``note`` receives messages for the user's log.

    Returns ``(segments, info)`` where each segment is
    ``{"start": float, "end": float, "text": str}``.
    """
    audio = _load_wav_16k_mono(audio_path)
    wanted, device = device, _usable_device(device)
    if device != wanted:
        note("NVIDIA CUDA 12 libraries not found: transcribing on the processor.")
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
