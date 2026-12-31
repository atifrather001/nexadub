"""Desktop-specific configuration.

Uses platform-appropriate application directories:
- macOS: ~/Library/Application Support/NexaDub
- Windows: %APPDATA%/NexaDub
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from app import services


def _app_dir() -> Path:
    """Return the platform-appropriate application support directory."""
    if sys.platform == "darwin":
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / "Library" / "Application Support"))
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "NexaDub"


@dataclass
class DesktopConfig:
    """Configuration for the desktop app."""

    # --- directories -------------------------------------------------------
    app_dir: Path = field(default_factory=_app_dir)
    output_dir: Path = field(default_factory=lambda: _app_dir() / "output")
    cache_dir: Path = field(default_factory=lambda: _app_dir() / "cache")
    models_dir: Path = field(default_factory=lambda: _app_dir() / "models")

    # --- binaries ----------------------------------------------------------
    ffmpeg: str = field(default_factory=lambda: os.environ.get("FFMPEG_PATH", "ffmpeg"))
    ffprobe: str = field(default_factory=lambda: os.environ.get("FFPROBE_PATH", "ffprobe"))

    # --- download ----------------------------------------------------------
    max_height: int = field(default_factory=lambda: int(os.environ.get("MAX_HEIGHT", "720")))
    max_duration: int = field(default_factory=lambda: int(os.environ.get("MAX_DURATION_SECONDS", "0")))
    proxy: str = field(default_factory=lambda: os.environ.get("PROXY", ""))
    # YouTube cookies: a cookies.txt path, and/or a browser name to read cookies from
    cookies_file: str = field(default_factory=lambda: os.environ.get("COOKIES_FILE", ""))
    cookies_browser: str = field(default_factory=lambda: os.environ.get("COOKIES_BROWSER", ""))

    # --- transcription -----------------------------------------------------
    # "mlx" (Apple Silicon), "faster-whisper" (CPU), or "auto"
    whisper_backend: str = field(
        default_factory=lambda: os.environ.get("WHISPER_BACKEND", "auto")
    )
    # Alias used by app.pipeline (same value as whisper_backend)
    transcribe_backend: str = field(
        default_factory=lambda: os.environ.get("WHISPER_BACKEND", "auto")
    )
    whisper_model: str = field(default_factory=lambda: os.environ.get("WHISPER_MODEL", "large-v3-turbo"))
    whisper_device: str = field(default_factory=lambda: os.environ.get("WHISPER_DEVICE", "auto"))
    whisper_compute: str = field(default_factory=lambda: os.environ.get("WHISPER_COMPUTE", "int8"))
    source_language: str = field(default_factory=lambda: os.environ.get("SOURCE_LANGUAGE", ""))

    # --- translation -------------------------------------------------------
    # "auto" -> the first service with an API key, else Ollama if running, else Google
    translation_backend: str = field(
        default_factory=lambda: os.environ.get("TRANSLATION_BACKEND", "auto")
    )
    openai_api_key: str = field(default_factory=lambda: os.environ.get("OPENAI_API_KEY", ""))
    openai_base_url: str = field(
        default_factory=lambda: os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
    )
    openai_model: str = field(default_factory=lambda: os.environ.get("OPENAI_MODEL", "gpt-6.2-sol"))
    anthropic_api_key: str = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY", ""))
    anthropic_model: str = field(default_factory=lambda: os.environ.get("ANTHROPIC_MODEL", "claude-opus-5-6"))
    # DeepSeek, Qwen, Gemini and OpenRouter: DEEPSEEK_API_KEY, DEEPSEEK_MODEL and so on.
    services: dict = field(default_factory=services.from_env)
    ollama_base_url: str = field(
        default_factory=lambda: os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    )
    ollama_model: str = field(default_factory=lambda: os.environ.get("OLLAMA_MODEL", "qwen2.5:7b"))

    # --- text-to-speech ----------------------------------------------------
    tts_backend: str = field(default_factory=lambda: os.environ.get("TTS_BACKEND", "edge"))
    tts_voice: str = field(default_factory=lambda: os.environ.get("URDU_TTS_VOICE", "ur-PK-UzmaNeural"))
    tts_rate: str = field(default_factory=lambda: os.environ.get("TTS_RATE", "+0%"))
    tts_volume: str = field(default_factory=lambda: os.environ.get("TTS_VOLUME", "+0%"))

    # --- workflow ----------------------------------------------------------
    mode: str = field(default_factory=lambda: os.environ.get("WORKFLOW_MODE", "dub"))
    subtitle_mode: str = field(default_factory=lambda: os.environ.get("SUBTITLE_MODE", "none"))
    glossary: str = field(default_factory=lambda: os.environ.get("GLOSSARY", ""))
    llm_correct: bool = field(
        default_factory=lambda: os.environ.get("LLM_CORRECT", "").lower() in ("1", "true", "yes")
    )
    tts_speedup: bool = field(
        default_factory=lambda: os.environ.get("TTS_SPEEDUP", "").lower() in ("1", "true", "yes")
    )

    def resolved_backend(self) -> str:
        if self.translation_backend == "auto" and (backend := services.first_with_key(self)):
            return backend
        if self.translation_backend == "auto" or self.missing_key():
            return "ollama" if _ollama_available(self.ollama_base_url) else "google"
        return self.translation_backend

    def missing_key(self) -> bool:
        """True when the chosen translation needs an API key that isn't there."""
        return services.missing_key(self)

    def resolved_whisper_backend(self) -> str:
        if self.whisper_backend == "auto":
            try:
                import mlx_whisper  # noqa: F401

                return "mlx"
            except Exception:
                return "faster-whisper"
        return self.whisper_backend


def _ollama_available(base_url: str) -> bool:
    try:
        import httpx

        r = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=2.0)
        return r.status_code == 200
    except Exception:
        return False
