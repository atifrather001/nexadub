"""FastAPI application for the NexaDub desktop app.

Reuses the core pipeline modules from ``app/`` but adds desktop-specific
features: local file input, MLX Whisper transcription (Apple Silicon),
Ollama local LLM translation, and no authentication.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from desktop import config as desktop_config
from desktop import fileio, models
from desktop.version import APP_NAME, APP_VERSION, COPYRIGHT, REPO_URL, TAGLINE
from app import cache, download as downloader, media, subtitles, tts
from app.jobs import JobManager
from app.pipeline import DubbingPipeline

def _get_base_dir() -> Path:
    """Return the project root directory.

    Works both in development (source tree) and in a PyInstaller bundle
    (where data files may live under _MEIPASS or the bundle's Resources dir).
    """
    # PyInstaller bundles data files under sys._MEIPASS
    if getattr(sys, "frozen", False):
        meipass = Path(sys._MEIPASS)
        # Check several possible locations for bundled static files
        candidates = [
            meipass / "app" / "static",  # PyInstaller datas location
            Path(sys.executable).resolve().parent.parent / "Resources" / "app" / "static",
        ]
        for cand in candidates:
            if cand.exists():
                return cand.parent.parent  # Return the base dir containing app/static
        # Fall back to _MEIPASS itself
        return meipass
    # Development: parent of desktop/ is the project root
    return Path(__file__).resolve().parent.parent


BASE = _get_base_dir()
STATIC = BASE / "app" / "static"

app = FastAPI(title=f"{APP_NAME} Desktop")


@app.middleware("http")
async def _local_only(request: Request, call_next):
    """Refuse requests that a web page open in a browser sends to this server."""
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    if host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost", "testserver") or (
        origin is not None and origin != f"http://{host}"
    ):
        return Response("Forbidden", status_code=403)
    response = await call_next(request)
    # The address stays the same after an update, so the page must not be cached.
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


manager = JobManager()
dcfg = desktop_config.DesktopConfig()
dcfg.output_dir.mkdir(parents=True, exist_ok=True)
dcfg.cache_dir.mkdir(parents=True, exist_ok=True)
dcfg.models_dir.mkdir(parents=True, exist_ok=True)

# Mount static files for CSS, JS, images, etc.
if STATIC.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

HISTORY_FILE = dcfg.output_dir / "history.json"
_JOB_ID_RE = re.compile(r"^[0-9a-f]{12}$")


def _load_history() -> list:
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_history(entries: list) -> None:
    tmp = HISTORY_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(HISTORY_FILE)


def _record_history(job_id: str, title: str, source: str, out_path: Path, mode: str = "dub") -> None:
    entries = [e for e in _load_history() if e.get("job_id") != job_id]
    entries.insert(
        0,
        {
            "job_id": job_id,
            "title": title or f"dubbed-{job_id}",
            "source": source,
            "output": str(out_path),
            "mode": mode,
            "size": out_path.stat().st_size if out_path.exists() else 0,
            "created_at": time.time(),
        },
    )
    _save_history(entries[:50])


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


@app.get("/api/app/info")
async def app_info() -> dict:
    """Return app metadata for the About screen."""
    import platform

    system = {"Darwin": "macOS"}.get(platform.system(), platform.system())
    release = platform.mac_ver()[0] or platform.release()
    return {
        "name": APP_NAME,
        "version": APP_VERSION,
        "tagline": TAGLINE,
        "copyright": COPYRIGHT,
        "repo": REPO_URL,
        "details": f"{APP_NAME} {APP_VERSION}\nPython {platform.python_version()}\n"
                   f"{system} {release} ({platform.machine()})",
    }


@app.get("/api/system/info")
async def system_info() -> dict:
    """Return system capabilities for the desktop UI."""
    import platform

    mlx_available = False
    try:
        import mlx_whisper  # noqa: F401

        mlx_available = True
    except Exception:
        pass

    ollama_available = False
    ollama_models: list[str] = []
    try:
        ollama_models = models.list_ollama_models(dcfg.ollama_base_url)
        ollama_available = len(ollama_models) > 0
    except Exception:
        pass

    return {
        "platform": platform.system(),
        "arch": platform.machine(),
        "mlx_available": mlx_available,
        "ollama_available": ollama_available,
        "ollama_models": ollama_models,
        "app_dir": str(dcfg.app_dir),
        "output_dir": str(dcfg.output_dir),
    }


@app.get("/api/signin/{browser}")
def signin_browser(browser: str) -> dict:
    """Whether a browser's sign-in data is on this computer. Nothing in it is read."""
    return {"found": downloader.browser_found(browser)}


@app.get("/api/jobs")
async def list_jobs() -> dict:
    rows = []
    for entry in _load_history():
        out = Path(entry.get("output", ""))
        if not out.exists():
            continue
        rows.append(
            {
                "job_id": entry.get("job_id"),
                "title": entry.get("title") or "Dubbed video",
                "mode": entry.get("mode") or "dub",
                "source": entry.get("source", ""),
                "size": out.stat().st_size,
                "created_at": entry.get("created_at"),
            }
        )
    return {"jobs": rows}


@app.get("/api/job/{job_id}")
async def job_status(job_id: str) -> dict:
    job = manager.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job")
    return {
        "id": job.id,
        "status": job.status,
        "title": job.title,
        "error": job.error,
        "result": job.result,
    }


@app.get("/api/stream/{job_id}")
async def stream(job_id: str, request: Request) -> StreamingResponse:
    job = manager.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Unknown job")

    async def gen():
        queue = job.subscribe()
        try:
            for event in list(job.events):
                yield f"data: {json.dumps(event)}\n\n"
            if job.status in ("done", "error"):
                return
            while True:
                event = await queue.get()
                yield f"data: {json.dumps(event)}\n\n"
                if event["type"] in ("done", "error"):
                    return
        finally:
            job.unsubscribe(queue)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/download/{job_id}")
async def download(job_id: str) -> FileResponse:
    if not _JOB_ID_RE.match(job_id):
        raise HTTPException(status_code=400, detail="Invalid job id")

    path = None
    job = manager.get(job_id)
    if job is not None and job.result:
        candidate = Path(job.result)
        if candidate.exists():
            path = candidate
    if path is None:
        for name in (f"{job_id}_dubbed.mp4", f"{job_id}_subtitles.srt"):
            candidate = dcfg.output_dir / name
            if candidate.exists():
                path = candidate
                break

    if path is None:
        raise HTTPException(status_code=404, detail="Result not ready")

    if path.suffix.lower() == ".srt":
        return FileResponse(
            str(path),
            filename=f"subtitles_{job_id}.srt",
            media_type="text/plain; charset=utf-8",
        )
    return FileResponse(
        str(path),
        filename=f"dubbed_{job_id}.mp4",
        media_type="video/mp4",
    )


_SRT_FILES = {
    "target": "subtitles.srt",
    "bilingual": "subtitles_bilingual.srt",
    "source": "subtitles_source.srt",
}


@app.get("/api/subtitles/{job_id}")
async def subtitles_download(job_id: str, kind: str = "target") -> FileResponse:
    if not _JOB_ID_RE.match(job_id):
        raise HTTPException(status_code=400, detail="Invalid job id")
    name = _SRT_FILES.get(kind)
    if not name:
        raise HTTPException(status_code=400, detail="kind must be target, bilingual or source")
    path = dcfg.output_dir / job_id / name
    if not path.exists():
        raise HTTPException(status_code=404, detail="Subtitles not available")
    return FileResponse(
        str(path),
        filename=f"{job_id}_{kind}.srt",
        media_type="text/plain; charset=utf-8",
    )


@app.get("/api/voice/preview/{voice}")
async def voice_preview(voice: str) -> FileResponse:
    from app import tts as tts_module

    if voice not in tts_module.EDGE_VOICES:
        raise HTTPException(status_code=404, detail="Unknown voice")
    preview = dcfg.cache_dir / "voice_previews" / f"{voice}.mp3"
    if not preview.exists():
        preview.parent.mkdir(parents=True, exist_ok=True)
        try:
            await tts_module.synthesize_edge(
                "السلام علیکم! یہ اردو آواز کا ایک مختصر نمونہ ہے۔",
                preview, voice, "+0%", "+0%",
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"Voice preview failed: {exc}")
    return FileResponse(str(preview), media_type="audio/mpeg", filename=f"{voice}.mp3")


def _percent(value: object, default: str) -> str:
    """Return a signed percentage such as "+10%", the only form edge-tts accepts."""
    m = re.fullmatch(r"([+-]?)(\d{1,3})\s*%?", str(value or "").strip())
    return f"{m.group(1) or '+'}{m.group(2)}%" if m else default


@app.post("/api/dub")
async def start_dub(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Expected a JSON body.")

    url = (data.get("url") or "").strip()
    local_file = (data.get("local_file") or "").strip()

    if not url and not local_file:
        raise HTTPException(status_code=400, detail="A video URL or local file is required.")

    job = manager.create()

    async def _run() -> None:
        try:
            video_path = None
            title = None

            # If a local file was provided, copy it into the job workspace.
            if local_file:
                src = Path(local_file)
                if not src.exists():
                    raise RuntimeError(f"Local file not found: {src}")
                if not fileio.is_media_file(src):
                    raise RuntimeError(f"Not a supported media file: {src.name}")
                job_dir = dcfg.output_dir / job.id
                video_path = await asyncio.to_thread(fileio.copy_to_workspace, src, job_dir)
                title = src.stem
            else:
                job_dir = dcfg.output_dir / job.id
                job_dir.mkdir(parents=True, exist_ok=True)

            # Build a desktop-specific config from the request + desktop config.
            cfg = desktop_config.DesktopConfig()
            cfg = cfg.__class__(
                **{
                    **dcfg.__dict__,
                    "tts_voice": data.get("voice") or dcfg.tts_voice,
                    "whisper_model": data.get("model") or dcfg.whisper_model,
                    "translation_backend": data.get("backend") or dcfg.translation_backend,
                    "source_language": data.get("source_lang") or dcfg.source_language,
                    "max_height": int(data.get("max_height") or dcfg.max_height),
                    "tts_backend": data.get("tts_backend") or dcfg.tts_backend,
                    "tts_rate": _percent(data.get("tts_rate"), dcfg.tts_rate),
                    "tts_volume": _percent(data.get("tts_volume"), dcfg.tts_volume),
                    "openai_api_key": (data.get("openai_api_key") or "").strip() or dcfg.openai_api_key,
                    "openai_base_url": (data.get("openai_base_url") or "").strip() or dcfg.openai_base_url,
                    "openai_model": (data.get("openai_model") or "").strip() or dcfg.openai_model,
                    "anthropic_api_key": (data.get("anthropic_api_key") or "").strip() or dcfg.anthropic_api_key,
                    "anthropic_model": (data.get("anthropic_model") or "").strip() or dcfg.anthropic_model,
                    "mode": data.get("mode") or dcfg.mode,
                    "subtitle_mode": data.get("subtitle_mode") or dcfg.subtitle_mode,
                    "glossary": data.get("glossary") or dcfg.glossary,
                    "llm_correct": bool(data.get("llm_correct", dcfg.llm_correct)),
                    "tts_speedup": bool(data.get("tts_speedup", dcfg.tts_speedup)),
                    "proxy": data.get("proxy") or dcfg.proxy,
                    "transcribe_backend": data.get("transcribe_backend") or dcfg.transcribe_backend,
                    "ollama_base_url": data.get("ollama_base_url") or dcfg.ollama_base_url,
                    "ollama_model": data.get("ollama_model") or dcfg.ollama_model,
                    "cookies_file": (data.get("cookies_file") or "").strip() or dcfg.cookies_file,
                    "cookies_browser": data.get("cookies_browser") or dcfg.cookies_browser,
                }
            )

            pipeline = DubbingPipeline(cfg, job.emit)

            result = await pipeline.run(
                url=url or "",
                job_id=job.id,
                voice=cfg.tts_voice,
                model=cfg.whisper_model,
                backend=cfg.translation_backend,
                source_lang=cfg.source_language,
                max_height=cfg.max_height,
                tts_backend=cfg.tts_backend,
                api_key=cfg.openai_api_key or None,
                base_url=cfg.openai_base_url or None,
                llm_model=cfg.openai_model,
                anthropic_api_key=cfg.anthropic_api_key or None,
                anthropic_model=cfg.anthropic_model,
                mode=cfg.mode,
                subtitle_mode=cfg.subtitle_mode,
                glossary=cfg.glossary,
                llm_correct=cfg.llm_correct,
                tts_speedup=cfg.tts_speedup,
                proxy=cfg.proxy or None,
                transcribe_backend=cfg.transcribe_backend,
                ollama_base_url=cfg.ollama_base_url,
                ollama_model=cfg.ollama_model,
                local_video=str(video_path) if local_file else None,
                cookies_file=cfg.cookies_file or None,
                cookies_browser=cfg.cookies_browser or None,
            )
            out_path = Path(result["output"])
            result_title = result.get("title")
            title = title if (local_file and title) else (result_title or title or "video")
            job.result = str(out_path)
            job.title = title
            _record_history(job.id, title, local_file or url or "", out_path, result.get("mode") or "dub")
            job.emit(
                "done",
                message=(
                    "Subtitles ready"
                    if result.get("mode") == "subtitles"
                    else "Dubbing complete"
                ),
                output=out_path.name,
                title=title,
                mode=result.get("mode") or "dub",
                subtitle_mode=result.get("subtitle_mode") or "none",
            )
        except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
            import traceback

            job.error = f"{exc}\n{traceback.format_exc()}"
            job.emit("error", message=str(exc), code=getattr(exc, "code", ""), detail=getattr(exc, "detail", ""))

    asyncio.create_task(_run())
    return {"job_id": job.id}


@app.get("/api/file/select")
async def file_select() -> dict:
    """Desktop-only endpoint: pywebview handles file selection on the JS side.
    This endpoint is kept for API consistency but the actual file dialog
    is triggered via pywebview's exposed `select_file()` function.
    """
    return {"supported": True}


# MLX Whisper transcription is handled inside the pipeline via a custom
# transcribe module. We expose a status endpoint for the UI to check which
# backend will be used.
@app.get("/api/transcribe/backends")
async def transcribe_backends() -> dict:
    backends = ["faster-whisper"]
    try:
        import mlx_whisper  # noqa: F401

        backends.insert(0, "mlx")
    except Exception:
        pass
    return {"backends": backends, "default": "mlx" if "mlx" in backends else "faster-whisper"}
