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
class AppMetadata:
    """Application metadata for NexaDub."""
    name: str = "NexaDub"
    version: str = "2.0.0"
    description: str = "Dub any video into Urdu"
    copyright: str = "© 2024 NexaDub. All rights reserved."
    author: str = "NexaDub"
    website: str = "https://nexa-dub.com"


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
    whisper_model: str = field(default_factory=lambda: os.environ.get("WHISPER_MODEL", "small"))
    whisper_device: str = field(default_factory=lambda: os.environ.get("WHISPER_DEVICE", "auto"))
    whisper_compute: str = field(default_factory=lambda: os.environ.get("WHISPER_COMPUTE", "int8"))
    source_language: str = field(default_factory=lambda: os.environ.get("SOURCE_LANGUAGE", ""))

    # --- translation -------------------------------------------------------
    # "auto" -> Ollama if running, else OpenAI if key set, else Google
    translation_backend: str = field(
        default_factory=lambda: os.environ.get("TRANSLATION_BACKEND", "auto")
    )
    openai_api_key: str = field(default_factory=lambda: os.environ.get("OPENAI_API_KEY", ""))
    openai_base_url: str = field(
        default_factory=lambda: os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
    )
    openai_model: str = field(default_factory=lambda: os.environ.get("OPENAI_MODEL", "gpt-4o-mini"))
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
        if self.translation_backend == "auto":
            # Check Ollama first (local, free), then OpenAI key, then Google
            try:
                import httpx

                r = httpx.get(f"{self.ollama_base_url.rstrip('/')}/api/tags", timeout=2.0)
                if r.status_code == 200:
                    return "ollama"
            except Exception:
                pass
            if self.openai_api_key:
                return "openai"
            return "google"
        if self.translation_backend == "openai" and not self.openai_api_key:
            return "ollama" if _ollama_available(self.ollama_base_url) else "google"
        return self.translation_backend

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
