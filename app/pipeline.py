"""Orchestrates the full dubbing pipeline (PyVideoTrans-style feature set)."""
from __future__ import annotations

import asyncio
import shutil
from dataclasses import replace
from pathlib import Path

from . import cache, download, llm, media, services as keyed, subtitles, transcribe, translate, tts
from .config import Config


def _room(segments: list) -> list:
    """Seconds there are to speak each line: up to a second more than the original took,
    if the next line doesn't start before that."""
    ends = [float(s["end"]) + 1 for s in segments]
    nexts = [float(s["start"]) for s in segments[1:]] + ends[-1:]
    return [max(0.5, min(e, n) - float(s["start"])) for s, e, n in zip(segments, ends, nexts)]


class DubbingPipeline:
    def __init__(self, cfg: Config, emit):
        self.cfg = cfg
        self.emit = emit  # thread-safe emitter (Job.emit)

    async def run(
        self,
        url: str,
        job_id: str,
        voice: str | None = None,
        model: str | None = None,
        backend: str | None = None,
        source_lang: str | None = None,
        max_height: int | None = None,
        tts_backend: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        llm_model: str | None = None,
        anthropic_api_key: str | None = None,
        anthropic_model: str | None = None,
        services: dict | None = None,
        mode: str | None = None,
        subtitle_mode: str | None = None,
        glossary: str | None = None,
        llm_correct: bool | None = None,
        tts_speedup: bool | None = None,
        proxy: str | None = None,
        transcribe_backend: str | None = None,
        ollama_base_url: str | None = None,
        ollama_model: str | None = None,
        local_video: str | None = None,
        cookies_file: str | None = None,
        cookies_browser: str | None = None,
    ) -> dict:
        cfg = replace(
            self.cfg,
            tts_voice=voice or self.cfg.tts_voice,
            whisper_model=model or self.cfg.whisper_model,
            translation_backend=backend or self.cfg.translation_backend,
            source_language=(source_lang or self.cfg.source_language),
            tts_backend=tts_backend or self.cfg.tts_backend,
            max_height=int(max_height) if max_height else self.cfg.max_height,
            openai_api_key=api_key or self.cfg.openai_api_key,
            openai_base_url=base_url or self.cfg.openai_base_url,
            openai_model=llm_model or self.cfg.openai_model,
            anthropic_api_key=anthropic_api_key or self.cfg.anthropic_api_key,
            anthropic_model=anthropic_model or self.cfg.anthropic_model,
            services=services or self.cfg.services,
            mode=(mode or self.cfg.mode),
            subtitle_mode=(subtitle_mode or self.cfg.subtitle_mode),
            glossary=(glossary if glossary is not None else self.cfg.glossary),
            llm_correct=(self.cfg.llm_correct if llm_correct is None else bool(llm_correct)),
            tts_speedup=(self.cfg.tts_speedup if tts_speedup is None else bool(tts_speedup)),
            proxy=(proxy if proxy is not None else self.cfg.proxy),
            transcribe_backend=(transcribe_backend or self.cfg.transcribe_backend),
            ollama_base_url=(ollama_base_url or self.cfg.ollama_base_url),
            ollama_model=(ollama_model or self.cfg.ollama_model),
            cookies_file=(cookies_file if cookies_file is not None else self.cfg.cookies_file),
            cookies_browser=(cookies_browser if cookies_browser is not None else self.cfg.cookies_browser),
        )
        cfg.output_dir.mkdir(parents=True, exist_ok=True)
        job_dir = cfg.output_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        # 1. Download (or use a local file) ---------------------------------
        if local_video:
            video_path = Path(local_video)
            title = video_path.stem
            self.emit("stage", stage="download", status="done", message="Using local file")
        else:
            self.emit("stage", stage="download", status="active", message="Downloading video…")
            video_path, title = await asyncio.to_thread(
                download.download_video,
                url,
                job_dir,
                cfg.max_height,
                cfg.max_duration,
                lambda p, m: self.emit("progress", stage="download", percent=p, message=m),
                cfg.proxy or None,
                cookies_file=cfg.cookies_file or None,
                cookies_browser=cfg.cookies_browser or None,
            )
            self.emit("stage", stage="download", status="done", message="Downloaded")

        # 2. Extract audio ---------------------------------------------------
        self.emit("stage", stage="extract", status="active", message="Extracting audio…")
        wav = job_dir / "original.wav"
        await asyncio.to_thread(media.extract_audio, cfg.ffmpeg, video_path, wav)
        video_duration = await asyncio.to_thread(media.ffprobe_duration, cfg.ffprobe, video_path)
        self.emit("stage", stage="extract", status="done", message="Audio extracted")

        # 3. Transcribe (with an on-disk cache keyed by audio content) ------
        self.emit("stage", stage="transcribe", status="active", message="Transcribing speech…")
        audio_key = await asyncio.to_thread(cache.file_sha256, wav)
        cached = cache.load_transcript(
            cfg.output_dir, audio_key, cfg.whisper_model, cfg.source_language)

        if cached is not None and cached.get("segments"):
            segments = cached["segments"]
            info = {
                "language": cached.get("language"),
                "duration": cached.get("duration") or video_duration,
            }
            self.emit(
                "info",
                message=f"Reusing cached transcript ({len(segments)} segments, {info.get('language') or '?'})",
            )
        else:
            backend = cfg.transcribe_backend or "auto"
            if backend == "auto":
                try:
                    import mlx_whisper  # noqa: F401

                    backend = "mlx"
                except Exception:
                    backend = "faster-whisper"
            if backend == "mlx":
                try:
                    import mlx_whisper  # noqa: F401
                except Exception:
                    self.emit(
                        "info",
                        message="MLX Whisper isn't available on this machine — falling back to faster-whisper.",
                    )
                    backend = "faster-whisper"

            if backend == "mlx":
                from desktop.models import transcribe_mlx

                segments, info = await asyncio.to_thread(
                    transcribe_mlx,
                    wav,
                    cfg.whisper_model,
                    cfg.source_language,
                    lambda p, m: self.emit("progress", stage="transcribe", percent=p, message=m),
                )
            else:
                segments, info = await asyncio.to_thread(
                    transcribe.transcribe,
                    wav,
                    cfg.whisper_model,
                    cfg.whisper_device,
                    cfg.whisper_compute,
                    cfg.source_language,
                    lambda p, m: self.emit("progress", stage="transcribe", percent=p, message=m),
                    lambda m, code="": self.emit("info", message=m, code=code),
                )
            if not segments:
                raise RuntimeError("No speech was detected in the video.")
            self.emit("info", message=f"Detected language: {info.get('language') or 'unknown'}")
            await asyncio.to_thread(
                cache.save_transcript,
                cfg.output_dir, audio_key, cfg.whisper_model, info, segments, cfg.source_language,
            )

        self.emit("stage", stage="transcribe", status="done", message=f"Transcribed {len(segments)} segments")

        # 4. Translate (reuse the saved translation when the settings match) --
        resolved_backend = await asyncio.to_thread(cfg.resolved_backend)
        uses_llm = resolved_backend in translate.LLM_BACKENDS
        if cfg.missing_key():
            name = keyed.display_name(cfg.translation_backend)
            self.emit("info", message=f"There is no {name} API key, so {keyed.display_name(resolved_backend)} translates instead.")
        if cfg.llm_correct and not uses_llm:
            self.emit("info", message="LLM proofread needs a translation service with an API key — skipped.")

        settings = translate.settings_key(cfg, resolved_backend, title)
        cached_translation = (
            cached is not None
            and cached.get("translation_key") == settings
            and all("translated" in s for s in segments)
        )

        if cached_translation:
            self.emit("info", message="Reusing cached Urdu translation")
            self.emit("stage", stage="translate", status="done", message="Translation complete (cached)")
        else:
            translator = {
                "openai": cfg.openai_model, "claude": cfg.anthropic_model,
                "ollama": f"Ollama {cfg.ollama_model}", "google": "Google (free)",
                **{b: f"{s.name} ({s.model})" for b, s in cfg.services.items()},
            }[resolved_backend]
            self.emit("stage", stage="translate", status="active", message="Translating to Urdu…")
            self.emit("info", message=f"Translating with {translator}")
            texts = [s["text"] for s in segments]

            # Choose translation backend
            if resolved_backend == "ollama":
                from desktop.models import ollama_translate

                translated = await asyncio.to_thread(
                    ollama_translate,
                    texts, cfg.ollama_base_url, cfg.ollama_model, cfg.glossary,
                    lambda p, m: self.emit("progress", stage="translate", percent=p, message=m),
                )
            elif uses_llm:
                usage = llm.Usage()
                translated = await translate.translate_llm(
                    texts, cfg, resolved_backend,
                    lambda p, m: self.emit("progress", stage="translate", percent=p, message=m),
                    title=title, language=info.get("language") or "", usage=usage,
                    seconds=_room(segments),
                )
                self.emit("info", message=f"Used {usage.input:,} input and {usage.output:,} output tokens")
            else:
                translated = await asyncio.to_thread(
                    translate.translate_google,
                    texts, lambda p, m: self.emit("progress", stage="translate", percent=p, message=m),
                )

            for seg, urdu in zip(segments, translated):
                seg["translated"] = urdu

            await asyncio.to_thread(
                cache.save_transcript,
                cfg.output_dir, audio_key, cfg.whisper_model, info, segments,
                cfg.source_language, settings,
            )
            self.emit("stage", stage="translate", status="done", message="Translation complete")

        # 5. Subtitles (always written as SRT files) -------------------------
        srt_target = job_dir / "subtitles.srt"
        srt_bilingual = job_dir / "subtitles_bilingual.srt"
        srt_source = job_dir / "subtitles_source.srt"
        await asyncio.to_thread(subtitles.write_srt, segments, srt_target)
        await asyncio.to_thread(subtitles.write_srt, segments, srt_bilingual, bilingual=True)
        source_segments = [
            {"start": s["start"], "end": s["end"], "translated": s.get("text", "")}
            for s in segments
        ]
        await asyncio.to_thread(subtitles.write_srt, source_segments, srt_source)
        self.emit("info", message="Subtitles written: subtitles.srt, subtitles_bilingual.srt, subtitles_source.srt")

        result = {
            "title": title,
            "srt": str(srt_target),
            "srt_bilingual": str(srt_bilingual),
            "srt_source": str(srt_source),
            "mode": cfg.mode,
            "subtitle_mode": cfg.subtitle_mode,
        }

        # Subtitles-only workflow: stop after the SRT is written.
        if cfg.mode == "subtitles":
            out_srt = cfg.output_dir / f"{job_id}_subtitles.srt"
            await asyncio.to_thread(shutil.copyfile, srt_target, out_srt)
            for skipped in ("tts", "assemble", "mux"):
                self.emit("stage", stage=skipped, status="done", message="Skipped (subtitles-only)")
            self.emit("info", message="Subtitles-only workflow: voice and video merge were skipped.")
            result["output"] = out_srt
            return result

        # 6. Text-to-speech ---------------------------------------------------
        self.emit("stage", stage="tts", status="active", message="Generating Urdu voice…")
        warnings = await tts.synthesize_all(
            segments, job_dir, cfg,
            lambda p, m: self.emit("progress", stage="tts", percent=p, message=m),
        )
        for warning in warnings:
            self.emit("info", message=warning)
        self.emit("stage", stage="tts", status="done", message="Voice generated")

        # 6b. Alignment: fit the clips to the original timing -----------------
        valid = [s for s in segments if s.get("wav")]
        for seg in valid:
            if seg.get("translated"):
                await asyncio.to_thread(media.trim_silence, seg["wav"])
        if cfg.tts_speedup:
            self.emit("info", message="TTS speedup: fitting long clips to their timeline slots…")
            adjusted = await asyncio.to_thread(
                media.fit_segments_to_timeline, cfg.ffmpeg, valid, video_duration
            )
            self.emit("info", message=f"Sped up {adjusted} of {len(valid)} clips to fit the timeline.")

        # 7. Assemble the dubbed track (timeline-accurate for any length) ----
        self.emit("stage", stage="assemble", status="active", message="Assembling dubbed track…")
        dubbed_wav = job_dir / "dubbed.wav"
        await asyncio.to_thread(media.assemble_timeline, valid, dubbed_wav, video_duration)
        self.emit("stage", stage="assemble", status="done", message="Track assembled")

        # 8. Mux / burn / soft-subtitle embed ---------------------------------
        smode = (cfg.subtitle_mode or "none").lower()
        srt_to_embed = srt_bilingual if "bilingual" in smode else srt_target
        out_path = cfg.output_dir / f"{job_id}_dubbed.mp4"

        if smode in ("hard", "hard_bilingual"):
            self.emit("stage", stage="mux", status="active", message="Burning subtitles into the video…")
            burned = job_dir / "burned.mp4"
            await asyncio.to_thread(
                subtitles.burn_video,
                video_path, srt_to_embed, burned,
                duration=video_duration,
                progress=lambda p, m: self.emit("progress", stage="mux", percent=p, message=m),
            )
            await asyncio.to_thread(media.mux, cfg.ffmpeg, burned, dubbed_wav, out_path)
        elif smode in ("soft", "soft_bilingual"):
            self.emit("stage", stage="mux", status="active", message="Adding soft subtitle track…")
            await asyncio.to_thread(
                subtitles.mux_soft_subtitles,
                cfg.ffmpeg, video_path, dubbed_wav, srt_to_embed, out_path,
            )
        else:
            self.emit("stage", stage="mux", status="active", message="Merging audio and video…")
            await asyncio.to_thread(media.mux, cfg.ffmpeg, video_path, dubbed_wav, out_path)

        self.emit("stage", stage="mux", status="done", message="Done")
        result["output"] = out_path
        return result
