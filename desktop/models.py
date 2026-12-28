"""Local model management for desktop: MLX Whisper (Apple Silicon) and Ollama."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional


_MLX_REPOS = {
    "tiny": "mlx-community/whisper-tiny",
    "base": "mlx-community/whisper-base-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
}


def _speech_parts(audio_path: Path) -> list[tuple[float, float]]:
    """Where somebody speaks, in seconds. faster-whisper does this by itself."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    from app.transcribe import _load_wav_16k_mono

    audio = _load_wav_16k_mono(audio_path)
    parts = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=2000))
    return [(part["start"] / 16000, part["end"] / 16000) for part in parts]


def _in_speech(start: float, end: float, speech: list[tuple[float, float]]) -> float:
    """Move a start time out of a pause, so that the dub doesn't speak too early."""
    for part_start, part_end in speech:
        if start < part_end - 0.2:  # a line can't start as the speech ends
            return part_start if start < part_start < end else start
    return start


def transcribe_mlx(
    audio_path: Path,
    model_name: str,
    language: str | None,
    progress: Optional[Callable[[float, str], None]] = None,
) -> tuple[list[dict], dict]:
    """Transcribe audio using MLX Whisper (Apple Silicon optimized).

    ``model_name`` can be a short size (tiny/small/...) or a full Hugging Face
    repo id. Returns ``(segments, info)`` where each segment is
    ``{"start": float, "end": float, "text": str}``.
    """
    import mlx_whisper

    repo = _MLX_REPOS.get(model_name, model_name)
    speech = _speech_parts(audio_path)
    result = mlx_whisper.transcribe(
        str(audio_path),
        path_or_hf_repo=repo,
        language=language or None,
        verbose=False,
        # Whisper makes up or repeats lines in music and silence, and then skips the
        # speech after them. Only listen to the speech, and don't let one wrong line
        # lead to the next.
        clip_timestamps=[t for part in speech for t in part] or "0",
        condition_on_previous_text=False,
    )

    segments: list[dict] = []
    for seg in result.get("segments", []):
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        start, end = float(seg.get("start", 0)), float(seg.get("end", 0))
        segments.append({"start": _in_speech(start, end, speech), "end": end, "text": text})
        if progress and result.get("duration"):
            progress(min(float(seg.get("end", 0)) / float(result["duration"]), 1.0), "transcribing")

    duration = result.get("duration") or (segments[-1]["end"] if segments else 0.0)
    return segments, {
        "language": result.get("language") or "unknown",
        "duration": float(duration),
    }


def transcribe_faster_whisper(
    audio_path: Path,
    model_name: str,
    device: str,
    compute: str,
    language: str | None,
    progress: Optional[Callable[[float, str], None]] = None,
) -> tuple[list[dict], dict]:
    """Transcribe audio using faster-whisper (CPU fallback).

    Delegates to the existing app.transcribe module but exposes a clean
    interface for the desktop app.
    """
    from app.transcribe import transcribe as _transcribe

    return _transcribe(
        audio_path, model_name, device, compute, language, progress
    )


def list_ollama_models(base_url: str) -> list[str]:
    """Return a list of model names available from a local Ollama instance."""
    import httpx

    try:
        r = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=5.0)
        r.raise_for_status()
        data = r.json()
        return [m.get("name", "") for m in data.get("models", [])]
    except Exception:
        return []


def ollama_translate(
    texts: list[str],
    base_url: str,
    model: str,
    glossary: str = "",
    progress: Optional[Callable[[float, str], None]] = None,
) -> list[str]:
    """Translate texts to Urdu using a local Ollama model.

    Returns a list of Urdu translations, one per input text.
    """
    import httpx

    system_prompt = (
        "You are an expert dubbing translator. Translate each numbered spoken segment "
        "into natural, fluent, spoken Urdu suitable for a voice-over. Preserve meaning, "
        "tone, emphasis, proper names, and numbers. Do not add commentary or notes. "
        "Reply with exactly one line per segment in the format: <number>|<urdu text>."
    )
    if glossary:
        system_prompt += (
            "\n\nUse this glossary consistently (source term => Urdu spelling):\n" + glossary
        )

    results: list[str] = []
    total = len(texts)

    with httpx.Client(timeout=httpx.Timeout(300.0)) as client:
        for i, text in enumerate(texts):
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Translate this segment:\n{i + 1}. {text}"},
                ],
                "temperature": 0.3,
                "stream": False,
            }
            try:
                resp = client.post(f"{base_url.rstrip('/')}/api/chat", json=payload)
                resp.raise_for_status()
                data = resp.json()
                content = data.get("message", {}).get("content", "")
                # Parse "1|urdu text" format
                for line in content.splitlines():
                    line = line.strip()
                    if line and "|" in line:
                        _, urdu = line.split("|", 1)
                        results.append(urdu.strip())
                        break
                else:
                    results.append(content.strip())
            except Exception as exc:  # noqa: BLE001
                results.append(text)  # Fall back to source text
            if progress:
                progress((i + 1) / total, "translating")

    return results
