"""Urdu text-to-speech.

Primary backend is ``edge-tts`` (free Microsoft neural voices, excellent Urdu
quality). ``gtts`` is provided as a fallback.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
import shutil
from pathlib import Path
from typing import Callable, Optional

from . import cache as cache_utils
from . import media

EDGE_VOICES = {
    "ur-PK-UzmaNeural": "Uzma — Female (Pakistan)",
    "ur-PK-AsadNeural": "Asad — Male (Pakistan)",
    "ur-IN-GulNeural": "Gul — Female (India)",
    "ur-IN-SalmanNeural": "Salman — Male (India)",
}

# Used when an Urdu voice cannot pronounce a text (e.g. a pure-Latin brand name).
_EDGE_FALLBACK_VOICE = "en-US-AriaNeural"
_SYNTH_ATTEMPTS = 3


# The Urdu voices guess the vowels, and guess these wrong. The spellings on the right were
# checked with the Uzma and Asad voices. Only the voice gets them, not the subtitles.
_MARKED = [  # told apart by their vowel mark, so replaced before the marks are dropped
    (r"اُس(ے|ی)?", r"اوس\1"),  # us: "is"
    (r"رِنگ", "رینگ"),  # ring: "rang"
]
_SAY = [
    (r"متعہ", "موتا"),  # mut'ah: "mata alaihis salam", because عہ is read as an abbreviation
    (r"السلام علیکم", "السلامو علیکم"),  # "assalam"
    (r"وعلیکم السلام", "وعلیکم سلام"),  # "walaikum aslam"
    # Rahmatullah: "rahmat o Allah"
    (r"(و ?)?رحمۃ اللہ(?= (?:و ?برکات|علیہ))|(و ?)رحمت اللہ(?= و ?برکات)|رحمت اللہ(?= علیہ)",
     lambda m: ("و" if m.group(1) or m.group(2) else "") + "رحمتولاہی"),
    (r"(و ?)?رحمۃ اللہ|(و ?)رحمت اللہ(?=[۔،!.]|$)",
     lambda m: ("و" if m.group(1) or m.group(2) else "") + "رحمتو لاہ"),
    (r"ان ?شا ?ء? ?اللہ", "انشااللہ"),  # in sha Allah: "unsha o Allah"
    (r"ما ?شا ?ء? ?اللہ", "ماشااللہ"),
    (r"سبحان اللہ", "سبحاناللہ"),
    (r"علیہ السلام", "علیہ سلام"),  # "alaihi aslam"
    (r"صلی اللہ(?= علیہ)", "صلاللاہو"),  # "sala ola"
    (r"سنت", "صنت"),  # sunnat: "sant"
    (r"(?<=بن )خطاب", "خط طاب"),  # Khattab: "Khitab"
    (r"ابی(?= (?!بن |ابن )\w)", "أبی"),  # Abi Talib: "Ibbi"; Ubayy bin Ka'b is another name
    (r"(?<=غزوہ )احد|(?<=جنگ )احد|(?<=بدر اور )احد", "اوحد"),  # Uhud: "Ahad"
    (r"آل(?= (?:عمران|محمد|رسول|نبی|ابراہیم)\b)", "آلے"),  # Aal-e Imran: "Al-Imran"
    (r"عمرو", "امرو"),  # Amr: "Umro"
]


def _whole_words(rules):
    return [(re.compile(rf"(?<!\w)(?:{pattern})(?![\w\u064b-\u0652])"), spoken) for pattern, spoken in rules]


_MARKED, _SAY = _whole_words(_MARKED), _whole_words(_SAY)


def spoken(text: str) -> str:
    """Spell a line so that the Urdu voices say it right."""
    text = text.replace("ۂ", "ہ").replace("الله", "اللہ").replace("ة", "ۃ")
    for pattern, replacement in _MARKED:
        text = pattern.sub(replacement, text)
    # They stumble over vowel marks: سنّت comes out as "sanut". The zer that links two words
    # is mostly read as "n", so قرآنِ کریم became "karin karim". It is right in these four.
    text = re.sub(r"(?<!\w)(اہل|براہ|زیر|قابل)\u0650(?!\w)", "\\1\0", text)
    text = re.sub(r"[\u064c\u064e-\u0652]", "", text).replace("\0", "\u0650")
    for pattern, replacement in _SAY:
        text = pattern.sub(replacement, text)
    return text


async def synthesize_edge(text: str, out_mp3: Path, voice: str, rate: str, volume: str) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text, voice, rate=rate, volume=volume)
    await communicate.save(str(out_mp3))


async def synthesize_gtts(text: str, out_mp3: Path) -> None:
    from gtts import gTTS

    tts = gTTS(text=text, lang="ur", slow=False)
    await asyncio.to_thread(tts.save, str(out_mp3))


def _voice_key(text: str, cfg) -> str:
    raw = f"{cfg.tts_backend}|{cfg.tts_voice}|{cfg.tts_rate}|{cfg.tts_volume}|{text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def _synthesize_text(text: str, mp3: Path, cfg) -> str:
    """Synthesize ``text`` into ``mp3``, returning the voice that worked.

    Retries the configured voice, then falls back to an English voice for text
    the Urdu voice refuses (edge-tts raises NoAudioReceived for pure-Latin
    strings such as "iShop").
    """
    last_error: Optional[Exception] = None

    if cfg.tts_backend == "gtts":
        for attempt in range(_SYNTH_ATTEMPTS):
            try:
                await synthesize_gtts(text, mp3)
                return "gtts"
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                await asyncio.sleep(1.5 * (attempt + 1))
        raise last_error

    for attempt in range(_SYNTH_ATTEMPTS):
        try:
            await synthesize_edge(text, mp3, cfg.tts_voice, cfg.tts_rate, cfg.tts_volume)
            return cfg.tts_voice
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            await asyncio.sleep(1.5 * (attempt + 1))

    if cfg.tts_voice != _EDGE_FALLBACK_VOICE:
        for attempt in range(2):
            try:
                await synthesize_edge(text, mp3, _EDGE_FALLBACK_VOICE, cfg.tts_rate, cfg.tts_volume)
                return _EDGE_FALLBACK_VOICE
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                await asyncio.sleep(1.5 * (attempt + 1))

    raise last_error if last_error is not None else RuntimeError("TTS failed")


async def synthesize_all(
    segments: list,
    out_dir: Path,
    cfg,
    progress: Optional[Callable[[float, str], None]] = None,
) -> list:
    """Synthesize every translated segment into a uniform WAV file.

    Results are cached in output/_cache/tts/<hash>.wav so a rerun after a
    failure later in the pipeline doesn't redo the network calls.

    Returns a list of human-readable warnings (never raises for one bad
    segment — it falls back to an English voice, then to silence).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(4)
    total = len(segments)
    warnings: list = []

    async def one(i: int, seg: dict) -> None:
        wav = out_dir / f"seg_{i:04d}.wav"
        text = (seg.get("translated") or "").strip()
        if cfg.tts_backend != "gtts" and cfg.tts_voice.startswith("ur-"):
            text = spoken(text)
        if not text:
            dur = max(float(seg["end"]) - float(seg["start"]), 0.2)
            await asyncio.to_thread(media.silence_wav, cfg.ffmpeg, wav, dur)
        else:
            cached_wav = cache_utils.tts_cache_path(cfg.output_dir, _voice_key(text, cfg))
            if cached_wav.exists():
                await asyncio.to_thread(shutil.copyfile, cached_wav, wav)
            else:
                success = False
                async with sem:
                    mp3 = out_dir / f"seg_{i:04d}.mp3"
                    try:
                        voice_used = await _synthesize_text(text, mp3, cfg)
                        if voice_used not in (cfg.tts_voice, "gtts"):
                            warnings.append(
                                f"Segment {i + 1}: the Urdu voice couldn't speak “{text}” — "
                                f"used an English voice for it."
                            )
                        await asyncio.to_thread(media.to_wav, cfg.ffmpeg, mp3, wav)
                        success = True
                    except Exception as exc:  # noqa: BLE001
                        warnings.append(
                            f"Segment {i + 1}: TTS failed ({exc}); inserted silence instead."
                        )
                        dur = max(float(seg["end"]) - float(seg["start"]), 0.5)
                        await asyncio.to_thread(media.silence_wav, cfg.ffmpeg, wav, dur)

                if success:
                    tmp = cached_wav.with_name(f"{cached_wav.stem}.{i}.tmp")
                    await asyncio.to_thread(shutil.copyfile, wav, tmp)
                    await asyncio.to_thread(tmp.replace, cached_wav)

        seg["wav"] = wav
        if progress:
            progress((i + 1) / total, "synthesizing")

    await asyncio.gather(*(one(i, seg) for i, seg in enumerate(segments)))
    return warnings
