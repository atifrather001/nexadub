"""FastAPI application: static UI, job creation, SSE progress, downloads."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .config import Config
from .jobs import JobManager
from .pipeline import DubbingPipeline
from . import tts as tts_module

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"

app = FastAPI(title="NexaDub")
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

manager = JobManager()
cfg = Config()
cfg.output_dir.mkdir(parents=True, exist_ok=True)

HISTORY_FILE = cfg.output_dir / "history.json"
_JOB_ID_RE = re.compile(r"^[0-9a-f]{12}$")

AUTH_USER = os.environ.get("AUTH_USER", "")
AUTH_PASSWORD = os.environ.get("AUTH_PASSWORD", "")
_AUTH_ENABLED = bool(AUTH_USER and AUTH_PASSWORD)


@app.middleware("http")
async def _basic_auth(request: Request, call_next):
    """Optional HTTP Basic Auth (set AUTH_USER + AUTH_PASSWORD to enable)."""
    if not _AUTH_ENABLED or request.url.path == "/healthz":
        return await call_next(request)
    header = request.headers.get("authorization", "")
    ok = False
    if header.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(header.split(" ", 1)[1]).decode("utf-8")
            user, _, password = decoded.partition(":")
            ok = secrets.compare_digest(user, AUTH_USER) and secrets.compare_digest(
                password, AUTH_PASSWORD
            )
        except Exception:
            ok = False
    if not ok:
        return Response(
            content="Authentication required",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="NexaDub"'},
        )
    return await call_next(request)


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


def _record_history(job_id: str, title: str, url: str, out_path: Path, mode: str = "dub") -> None:
    entries = [e for e in _load_history() if e.get("job_id") != job_id]
    entries.insert(
        0,
        {
            "job_id": job_id,
            "title": title or f"dubbed-{job_id}",
            "url": url,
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


@app.post("/api/dub")
async def start_dub(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Expected a JSON body.")

    url = (data.get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="A video URL is required.")

    job = manager.create()
    pipeline = DubbingPipeline(Config(), job.emit)

    async def _run() -> None:
        try:
            result = await pipeline.run(
                url=url,
                job_id=job.id,
                voice=data.get("voice"),
                model=data.get("model"),
                backend=data.get("backend"),
                source_lang=data.get("source_lang"),
                max_height=data.get("max_height"),
                tts_backend=data.get("tts_backend"),
                api_key=(data.get("openai_api_key") or "").strip() or None,
                base_url=(data.get("openai_base_url") or "").strip() or None,
                llm_model=(data.get("openai_model") or "").strip() or None,
                anthropic_api_key=(data.get("anthropic_api_key") or "").strip() or None,
                anthropic_model=(data.get("anthropic_model") or "").strip() or None,
                mode=data.get("mode") or None,
                subtitle_mode=data.get("subtitle_mode") or None,
                glossary=data.get("glossary"),
                llm_correct=bool(data.get("llm_correct")),
                tts_speedup=bool(data.get("tts_speedup")),
                proxy=(data.get("proxy") or "").strip() or None,
                cookies_file=(data.get("cookies_file") or "").strip() or None,
                cookies_browser=(data.get("cookies_browser") or "").strip() or None,
            )
            out_path = Path(result["output"])
            title = result.get("title") or "video"
            job.result = str(out_path)
            job.title = title
            _record_history(job.id, title, url, out_path, result.get("mode") or "dub")
            job.emit(
                "done",
                message=("Subtitles ready" if result.get("mode") == "subtitles" else "Dubbing complete"),
                output=out_path.name,
                title=title,
                mode=result.get("mode") or "dub",
                subtitle_mode=result.get("subtitle_mode") or "none",
            )
        except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
            job.error = str(exc)
            job.emit("error", message=str(exc), code=getattr(exc, "code", ""), detail=getattr(exc, "detail", ""))

    asyncio.create_task(_run())
    return {"job_id": job.id}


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
                "size": out.stat().st_size,
                "created_at": entry.get("created_at"),
            }
        )
    return {"jobs": rows}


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
            candidate = cfg.output_dir / name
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
    path = cfg.output_dir / job_id / name
    if not path.exists():
        raise HTTPException(status_code=404, detail="Subtitles not available")
    return FileResponse(
        str(path),
        filename=f"{job_id}_{kind}.srt",
        media_type="text/plain; charset=utf-8",
    )


@app.get("/api/voice/preview/{voice}")
async def voice_preview(voice: str) -> FileResponse:
    if voice not in tts_module.EDGE_VOICES:
        raise HTTPException(status_code=404, detail="Unknown voice")
    preview = cfg.output_dir / "_cache" / "voice_previews" / f"{voice}.mp3"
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
