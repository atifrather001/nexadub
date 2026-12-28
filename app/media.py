"""FFmpeg/ffprobe helpers for audio extraction, assembly, and muxing."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import List


def run(cmd: List[str]) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = (proc.stderr or "")[-2000:]
        raise RuntimeError(f"ffmpeg command failed:\n{' '.join(map(str, cmd))}\n{tail}")
    return proc


def ffprobe_duration(ffprobe: str, path: Path) -> float:
    proc = subprocess.run(
        [
            ffprobe, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        return float(proc.stdout.strip())
    except ValueError:
        raise RuntimeError(f"Could not determine duration of {path}: {proc.stderr[:500]}")


def extract_audio(ffmpeg: str, video: Path, wav: Path) -> Path:
    """Extract a 16 kHz mono WAV suitable for Whisper."""
    run([ffmpeg, "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(wav)])
    return wav


def to_wav(ffmpeg: str, src: Path, dst: Path) -> Path:
    """Normalize any audio to 44.1 kHz stereo PCM WAV for assembly."""
    run([ffmpeg, "-y", "-i", str(src), "-ar", "44100", "-ac", "2",
         "-c:a", "pcm_s16le", str(dst)])
    return dst


def silence_wav(ffmpeg: str, path: Path, duration: float) -> Path:
    run([
        ffmpeg, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-t", f"{duration:.3f}", "-c:a", "pcm_s16le", str(path),
    ])
    return path


def _escape(path: Path) -> str:
    return str(path.resolve()).replace("'", "'\\''")


def assemble_timed(ffmpeg: str, segments: List[dict], out_wav: Path, video_duration: float) -> Path:
    """Place each dubbed segment at its original start time and mix.

    Keeps narration roughly synchronized with the original pacing. Used when the
    segment count is small enough for a single ffmpeg filter graph.
    """
    n = len(segments)
    if n == 0:
        run([
            ffmpeg, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-t", f"{video_duration:.3f}", "-c:a", "pcm_s16le", str(out_wav),
        ])
        return out_wav

    cmd: List[str] = [ffmpeg, "-y"]
    for seg in segments:
        cmd += ["-i", str(seg["wav"])]

    filters: List[str] = []
    labels: List[str] = []
    for i, seg in enumerate(segments):
        delay = max(0, int(float(seg["start"]) * 1000))
        filters.append(f"[{i}:a]adelay={delay}|{delay}[s{i}]")
        labels.append(f"[s{i}]")

    tail = f",apad,atrim=duration={video_duration:.3f}[out]"
    if n == 1:
        filters.append(f"{labels[0]}{tail}")
    else:
        filters.append("".join(labels) + f"amix=inputs={n}:duration=longest:normalize=0{tail}")

    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "[out]",
        "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
    ]
    run(cmd)
    return out_wav


def assemble_concat(
    ffmpeg: str,
    ffprobe: str,
    segments: List[dict],
    out_wav: Path,
    video_duration: float,
    tmp_dir: Path,
) -> Path:
    """Concatenate dubbed segments and stretch/pad to the video length.

    Fallback for very long videos where a single filter graph would be too large.
    Ordering is preserved; inter-segment silence is not, so sync is approximate.
    """
    list_file = tmp_dir / "concat.txt"
    with open(list_file, "w", encoding="utf-8") as fh:
        for seg in segments:
            fh.write(f"file '{_escape(seg['wav'])}'\n")

    concat_wav = tmp_dir / "concat.wav"
    run([
        ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(concat_wav),
    ])

    concat_dur = ffprobe_duration(ffprobe, concat_wav)
    filters: List[str] = []
    if concat_dur > video_duration:
        tempo = min(concat_dur / video_duration, 1.5)  # never speed up beyond 1.5x
        filters.append(f"atempo={tempo:.4f}")
    filters.append("apad")
    filters.append(f"atrim=duration={video_duration:.3f}")

    run([
        ffmpeg, "-y", "-i", str(concat_wav),
        "-af", ",".join(filters),
        "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav),
    ])
    return out_wav


def mux(ffmpeg: str, video: Path, dubbed_wav: Path, out_path: Path) -> Path:
    """Replace the original audio track with the dubbed one, copying video."""
    run([
        ffmpeg, "-y",
        "-i", str(video), "-i", str(dubbed_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-shortest", str(out_path),
    ])
    return out_path


def wav_duration(path: Path) -> float:
    """Duration of a PCM WAV via the standard library (no subprocess)."""
    import wave

    with wave.open(str(path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate())


# How dubbed clips are fitted to the original timing.
_EASY_SPEED = 1.2  # still sounds natural
_TOP_SPEED = 1.5
_MAX_LATE = 1.5  # seconds a line may start late before it is sped up more


def trim_silence(wav: Path) -> None:
    """Cut the silence around a voice clip, in place. Edge voices add about a second
    to every clip, which would otherwise count as speech that has to be fitted."""
    import wave

    import numpy as np

    with wave.open(str(wav), "rb") as wf:
        params = wf.getparams()
        if params.sampwidth != 2:
            return
        data = np.frombuffer(wf.readframes(params.nframes), dtype=np.int16)
    data = data.reshape(-1, params.nchannels)
    loud = np.flatnonzero(np.abs(data.astype(np.int32)).max(axis=1) > 150)
    if not len(loud):
        return
    start = max(0, loud[0] - int(0.03 * params.framerate))
    end = min(len(data), loud[-1] + int(0.1 * params.framerate))
    with wave.open(str(wav), "wb") as wf:
        wf.setparams(params)
        wf.writeframes(data[start:end].tobytes())


def _plan(starts: List[float], durations: List[float], end: float) -> List[tuple]:
    """Where to put each clip and how much to speed it up: (start, speed).

    Clips never overlap. One that is too long is sped up a little and may run into the
    next line's time, which then starts late; the delay is made up in the next pauses.
    """
    plan = []
    free = 0.0
    for i, (start, dur) in enumerate(zip(starts, durations)):
        at = max(start, free)
        room = max(0.1, (starts[i + 1] if i + 1 < len(starts) else end) - at)
        speed = max(1.0, dur / room)
        if speed > _EASY_SPEED:
            speed = min(_TOP_SPEED, max(_EASY_SPEED, dur / (room + _MAX_LATE)))
        free = at + dur / speed
        plan.append((at, speed))
    return plan


def fit_segments_to_timeline(ffmpeg: str, segments: List[dict], video_duration: float) -> int:
    """Fit the voice clips to the original timing without letting them overlap.

    Sets ``at``, the time each clip starts. Returns how many clips were sped up.
    """
    ordered = sorted((s for s in segments if s.get("wav")), key=lambda s: float(s["start"]))
    plan = _plan(
        [float(s["start"]) for s in ordered],
        [wav_duration(Path(s["wav"])) for s in ordered],
        video_duration,
    )
    adjusted = 0
    for seg, (at, speed) in zip(ordered, plan):
        seg["at"] = at
        if speed <= 1.01:
            continue
        wav = Path(seg["wav"])
        out = wav.with_name(wav.stem + "_fit.wav")
        run([
            ffmpeg, "-y", "-i", str(wav),
            "-filter:a", f"atempo={speed:.4f}",
            "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out),
        ])
        seg["wav"] = out
        adjusted += 1
    return adjusted


def assemble_timeline(segments: List[dict], out_wav: Path, video_duration: float) -> Path:
    """Place every dubbed clip at its original start time on a full-length track.

    Unlike the ffmpeg filter-graph approach this works for any number of
    segments (a 100-minute video can have 3,000+), and unlike concatenation it
    preserves the original timeline. Overlapping clips are mixed additively.
    """
    import wave

    import numpy as np

    sr = 44100
    total = int(round(video_duration * sr))
    if total <= 0:
        raise RuntimeError("Invalid video duration")

    track = np.zeros((total, 2), dtype=np.int32)
    for seg in sorted(segments, key=lambda s: float(s["start"])):
        wav = seg.get("wav")
        if not wav:
            continue
        try:
            with wave.open(str(wav), "rb") as wf:
                if (
                    wf.getnchannels() != 2
                    or wf.getframerate() != sr
                    or wf.getsampwidth() != 2
                ):
                    continue
                data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
        except Exception:
            continue
        data = data.reshape(-1, 2)
        start = max(0.0, float(seg.get("at", seg["start"])))
        pos = int(round(start * sr))
        if pos >= total:
            continue
        n = min(len(data), total - pos)
        track[pos : pos + n] += data[:n].astype(np.int32)

    pcm = np.clip(track, -32768, 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        step = sr * 60
        for i in range(0, total, step):
            wf.writeframes(pcm[i : i + step].tobytes())
    return out_wav
