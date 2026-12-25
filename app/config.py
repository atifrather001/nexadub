"""Runtime configuration.

Everything here can be overridden with environment variables so the app can be
configured without editing code (e.g. set OPENAI_API_KEY for higher-quality
translation).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass
class Config:
    # --- binaries ---------------------------------------------------------
    ffmpeg: str = field(default_factory=lambda: os.environ.get("FFMPEG_PATH", "ffmpeg"))
    ffprobe: str = field(default_factory=lambda: os.environ.get("FFPROBE_PATH", "ffprobe"))

    # --- download ---------------------------------------------------------
    # Cap the vertical resolution of the downloaded video stream.
    max_height: int = field(default_factory=lambda: _int("MAX_HEIGHT", 720))
    # 0 means unlimited. Use this to refuse very long videos.
    max_duration: int = field(default_factory=lambda: _int("MAX_DURATION_SECONDS", 0))

    # --- transcription ----------------------------------------------------
    whisper_model: str = field(default_factory=lambda: os.environ.get("WHISPER_MODEL", "small"))
    whisper_device: str = field(default_factory=lambda: os.environ.get("WHISPER_DEVICE", "auto"))
    whisper_compute: str = field(default_factory=lambda: os.environ.get("WHISPER_COMPUTE", "int8"))
    # ISO-639-1 code (e.g. "en", "hi", "ur") or "" for auto-detection.
    source_language: str = field(default_factory=lambda: os.environ.get("SOURCE_LANGUAGE", ""))

    # --- translation ------------------------------------------------------
    # "auto" -> use OpenAI when an API key is present, otherwise Google.
    translation_backend: str = field(default_factory=lambda: os.environ.get("TRANSLATION_BACKEND", "auto"))
    openai_api_key: str = field(default_factory=lambda: os.environ.get("OPENAI_API_KEY", ""))
    openai_base_url: str = field(
        default_factory=lambda: os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
    )
    openai_model: str = field(default_factory=lambda: os.environ.get("OPENAI_MODEL", "gpt-4o-mini"))

    # --- text-to-speech ---------------------------------------------------
    # "edge" (recommended, high-quality neural Urdu voices) or "gtts".
    tts_backend: str = field(default_factory=lambda: os.environ.get("TTS_BACKEND", "edge"))
    tts_voice: str = field(default_factory=lambda: os.environ.get("URDU_TTS_VOICE", "ur-PK-UzmaNeural"))
    tts_rate: str = field(default_factory=lambda: os.environ.get("TTS_RATE", "+0%"))
    tts_volume: str = field(default_factory=lambda: os.environ.get("TTS_VOLUME", "+0%"))

    # --- workflow (PyVideoTrans-style options) ----------------------------
    # "dub" = full dubbing; "subtitles" = transcribe + translate -> SRT only.
    mode: str = field(default_factory=lambda: os.environ.get("WORKFLOW_MODE", "dub"))
    # none | hard | soft | hard_bilingual | soft_bilingual
    subtitle_mode: str = field(default_factory=lambda: os.environ.get("SUBTITLE_MODE", "none"))
    # "source term => Urdu spelling" lines, passed to the LLM translation prompt.
    glossary: str = field(default_factory=lambda: os.environ.get("GLOSSARY", ""))
    # Extra LLM pass that proofreads the Urdu translation (OpenAI backend only).
    llm_correct: bool = field(
        default_factory=lambda: os.environ.get("LLM_CORRECT", "").lower() in ("1", "true", "yes")
    )
    # Speed up TTS clips that spill past the next segment's start (atempo).
    tts_speedup: bool = field(
        default_factory=lambda: os.environ.get("TTS_SPEEDUP", "").lower() in ("1", "true", "yes")
    )
    # Optional proxy for yt-dlp downloads (e.g. http://host:port).
    proxy: str = field(default_factory=lambda: os.environ.get("PROXY", ""))
    # YouTube cookies: a cookies.txt path, and/or a browser name to read cookies from
    cookies_file: str = field(default_factory=lambda: os.environ.get("COOKIES_FILE", ""))
    cookies_browser: str = field(default_factory=lambda: os.environ.get("COOKIES_BROWSER", ""))

    # --- desktop-only options (ignored on OMV server) ---------------------
    # "mlx" (Apple Silicon) / "faster-whisper" / "auto"
    transcribe_backend: str = field(
        default_factory=lambda: os.environ.get("WHISPER_BACKEND", "auto")
    )
    ollama_base_url: str = field(
        default_factory=lambda: os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    )
    ollama_model: str = field(default_factory=lambda: os.environ.get("OLLAMA_MODEL", "qwen2.5:7b"))

    # --- output -----------------------------------------------------------
    output_dir: Path = field(default_factory=lambda: Path(os.environ.get("OUTPUT_DIR", "output")))

    def resolved_backend(self) -> str:
        if self.translation_backend == "auto":
            return "openai" if self.openai_api_key else "google"
        if self.translation_backend == "openai" and not self.openai_api_key:
            # Selecting the OpenAI option without a key must not crash on an
            # empty "Bearer " header — fall back to the free Google backend.
            return "google"
        return self.translation_backend

    def resolved_whisper_backend(self) -> str:
        if self.transcribe_backend == "auto":
            try:
                import mlx_whisper  # noqa: F401
                return "mlx"
            except Exception:
                return "faster-whisper"
        return self.transcribe_backend
