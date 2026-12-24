"""Urdu subtitle generation and embedding — PyVideoTrans-style features.

* Build/write SRT: target-only or bilingual (Urdu + source).
* Embed a soft subtitle track (MP4 ``mov_text``) via ffmpeg.
* Burn hard subtitles with libass (via PyAV's bundled FFmpeg), using the
  bundled Noto Nastaliq Urdu font so RTL Urdu is shaped correctly.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Callable, Optional

from . import media

_FONT_DIR = Path(__file__).resolve().parent / "fonts"
_FONT_NAME = "Noto Nastaliq Urdu"


def srt_timestamp(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    total_ms = int(round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _wrap_line(text: str, max_chars: int = 46) -> str:
    words = text.split()
    if not words:
        return ""
    lines: list[str] = []
    cur = ""
    for word in words:
        if cur and len(cur) + 1 + len(word) > max_chars:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines)


def build_srt(segments: list, *, bilingual: bool = False, source_top: bool = False) -> str:
    """Return an SRT document built from the segments (Urdu ``translated``)."""
    ordered = sorted(
        [s for s in segments if (s.get("translated") or s.get("text") or "").strip()],
        key=lambda s: float(s.get("start", 0)),
    )
    blocks: list[str] = []
    count = len(ordered)
    for i, seg in enumerate(ordered):
        start = max(0.0, float(seg.get("start", 0)))
        end = float(seg.get("end", start + 1.0))
        if i + 1 < count:
            nxt = float(ordered[i + 1].get("start", end))
            if nxt > start and end > nxt:
                end = nxt
        if end <= start:
            end = start + 0.5

        target = (seg.get("translated") or seg.get("text") or "").strip()
        if bilingual:
            source = (seg.get("text") or "").strip()
            lines = [target] + ([source] if source else [])
            if source_top:
                lines.reverse()
            body = "\n".join(_wrap_line(line) for line in lines if line)
        else:
            body = _wrap_line(target)

        blocks.append(f"{i + 1}\n{srt_timestamp(start)} --> {srt_timestamp(end)}\n{body}\n")
    return "\n".join(blocks)


def write_srt(segments: list, path: Path, **kwargs) -> Path:
    path = Path(path)
    path.write_text(build_srt(segments, **kwargs), encoding="utf-8")
    return path


def _filter_escape(value: str) -> str:
    for ch in ("\\", ":", "'", ",", "[", "]", ";"):
        value = value.replace(ch, "\\" + ch)
    return value


def _subtitle_filter_args(srt_path: Path, font_size: int) -> str:
    style = (
        f"FontName={_FONT_NAME},FontSize={font_size},"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "Outline=2,Shadow=0,Alignment=2,MarginV=24"
    )
    args = f"filename={_filter_escape(str(srt_path))}:force_style='{style}'"
    if _FONT_DIR.is_dir() and any(_FONT_DIR.iterdir()):
        args += f":fontsdir={_filter_escape(str(_FONT_DIR))}"
    return args


def burn_video(
    video_path: Path,
    srt_path: Path,
    out_path: Path,
    *,
    font_size: int = 30,
    duration: Optional[float] = None,
    progress: Optional[Callable[[float, str], None]] = None,
) -> Path:
    """Burn ``srt_path`` into the video with libass, returning a video-only MP4.

    Uses PyAV's bundled FFmpeg because the system ffmpeg build has no libass.
    """
    import av

    container = av.open(str(video_path))
    stream = container.streams.video[0]
    try:
        width = stream.codec_context.width
        height = stream.codec_context.height
    except Exception:
        width = stream.width
        height = stream.height

    fps_frac = stream.average_rate or getattr(stream, "guessed_rate", None) or Fraction(25, 1)
    fps = float(fps_frac)

    graph = av.filter.Graph()
    source = graph.add_buffer(template=stream)
    sub = graph.add("subtitles", _subtitle_filter_args(srt_path, font_size))
    sink = graph.add("buffersink")
    graph.link_nodes(source, sub, sink)
    graph.configure()

    out = av.open(str(out_path), "w")
    enc = out.add_stream("libx264", rate=fps_frac)
    enc.width = width
    enc.height = height
    enc.pix_fmt = "yuv420p"
    enc.options = {"crf": "20", "preset": "veryfast"}

    frame_tb = 1 / fps_frac
    blocking = av.error.BlockingIOError
    eof = getattr(av.error, "EOFError", blocking)

    def encode(frame) -> None:
        frame.pts = int(round(float(frame.time) * fps))
        frame.time_base = frame_tb
        for packet in enc.encode(frame):
            out.mux(packet)

    frames = 0
    total = float(duration or 0.0)
    for frame in container.decode(stream):
        graph.push(frame)
        while True:
            try:
                filtered = graph.pull()
            except blocking:
                break
            encode(filtered)
            frames += 1
        if progress and total > 0 and frames % 30 == 0:
            progress(min(float(frame.time) / total, 0.99), "burning subtitles")

    graph.push(None)
    while True:
        try:
            filtered = graph.pull()
        except (blocking, eof):
            break
        except Exception:
            break
        encode(filtered)

    for packet in enc.encode():
        out.mux(packet)

    out.close()
    container.close()
    return Path(out_path)


def mux_soft_subtitles(
    ffmpeg: str,
    video_path: Path,
    audio_wav: Path,
    srt_path: Path,
    out_path: Path,
    *,
    language: str = "urd",
    title: str = "Urdu",
) -> Path:
    """Mux the dubbed audio + a toggle-able soft subtitle track (mov_text)."""
    media.run([
        ffmpeg, "-y",
        "-i", str(video_path), "-i", str(audio_wav), "-i", str(srt_path),
        "-map", "0:v:0", "-map", "1:a:0", "-map", "2:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-c:s", "mov_text",
        "-metadata:s:s:0", f"language={language}",
        "-metadata:s:s:0", f"title={title}",
        "-shortest", str(out_path),
    ])
    return Path(out_path)
