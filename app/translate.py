"""Translation into Urdu.

Backends:
  * ``openai``, ``claude`` and the services in services.py — a language model
                  (best quality; needs a key).
  * ``google``  — free Google Translate via the public ``gtx`` endpoint, batched
                  and throttled to stay within rate limits.
"""
from __future__ import annotations

import asyncio
import difflib
import hashlib
import json
import logging
import re
import time
from typing import Callable, List, Optional

import httpx

from . import llm
from .services import KEYED_BACKENDS as LLM_BACKENDS, SERVICES

Progress = Optional[Callable[[float, str], None]]

_REPLY_FORMAT = (
    "Reply with exactly one line per segment: <number>|<the first two or three words of "
    "that segment, copied exactly>|<Urdu text>. Leave out any [N words] mark."
)

TRANSLATE_PROMPT = (
    "You are a professional translator who dubs videos into Urdu. You get numbered "
    "spoken segments from one video, in order. Translate every segment into natural, "
    "conversational Urdu, the way an educated native speaker would say it aloud.\n"
    "Rules:\n"
    "- Be accurate first: say what the speaker says, with the same meaning, tone and "
    "attitude. Add nothing and leave nothing out.\n"
    "- Then make it sound like Urdu, not like a word-for-word translation. Each line is "
    "spoken in the time of the original. Where a segment starts with [N words], there is "
    "time for about N Urdu words at most. Prefer the shorter of two good wordings, but never drop meaning.\n"
    "- Speakers often run one sentence across several segments. Read the neighbouring "
    "segments to understand it, but each Urdu line holds only what its own segment says, "
    "even if that leaves the line unfinished. Never move words to another line.\n"
    "- The segments come from speech recognition and contain misheard words. When a word "
    "makes no sense, work out from the sound and the context what was really said, and "
    "translate that. Never translate the nonsense literally.\n"
    "- Speakers may use a dialect, such as Egyptian Arabic. Translate what it means in "
    "that dialect.\n"
    "- Write names in Urdu script, spelled the same way every time. Keep religious and "
    "technical terms in the form Urdu speakers use, and give well-known quotations, "
    "including Quran and hadith, their accepted meaning.\n"
    "- Speech recognition often garbles Quran verses. Recognise the verse and give the "
    "accepted meaning of the part that is recited in that segment. Never invent a meaning "
    "for garbled words of a verse.\n"
    "- Use only Urdu script. Write a word that stays English the way it sounds.\n"
    "- Keep numbers and dates exact.\n"
    "- No commentary. " + _REPLY_FORMAT
)

REVIEW_PROMPT = (
    "You are a senior editor of Urdu dubbing. For each numbered segment you get the "
    "original words and a draft Urdu translation. Compare the two and return the final "
    "Urdu.\n"
    "- Correct every mistranslation, missing or added meaning, wrong name and wrong number.\n"
    "- The original comes from speech recognition. If the draft translated a misheard "
    "word literally, work out what was really said and fix it.\n"
    "- Each Urdu line must hold only what its own segment says. If the draft put it in a "
    "neighbouring line, move it back.\n"
    "- Quran verses must have their accepted meaning, also where the original is garbled.\n"
    "- Use only Urdu script.\n"
    "- Replace stiff or literal wording with what a native speaker would say aloud, and "
    "keep lines short enough to speak in the same time.\n"
    "- Leave lines that are already right as they are.\n"
    "- No commentary. " + _REPLY_FORMAT
)

BRIEF_PROMPT = (
    "You prepare notes for translators who dub a video into Urdu. They each see only a "
    "part of it, so your notes keep them consistent. From the transcript, which comes "
    "from speech recognition and contains misheard words, write at most 400 words:\n"
    "1. What the video is about, who speaks, and the tone.\n"
    "2. Names and recurring terms, each as: as transcribed => what it really is => Urdu "
    "spelling.\n"
    "3. Other words that were clearly misheard, each as: as transcribed => what was "
    "probably said.\n"
    "Only list what you are confident about. Write only the notes."
)

# Change this when the prompts change, so saved translations are made again.
_PROMPT_VERSION = 3


class ParseError(RuntimeError):
    """The LLM reply could not be mapped back to the input segments."""


_BATCH = 40
_CONTEXT = 12  # segments shown before and after a batch
_PARALLEL = 4
_BRIEF_MAX_CHARS = 300_000
_WORDS_PER_SECOND = 3.7  # measured with the Uzma voice

_GTX_URL = "https://translate.googleapis.com/translate_a/single"
_GTX_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}
_GTX_MAX_CHARS = 1500
_GTX_MAX_ITEMS = 20
_GTX_PAUSE = 0.25


# --------------------------------------------------------------------------- #
# Language model backends
# --------------------------------------------------------------------------- #

def _letters(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]|_", "", text).split()).casefold()


def _out_of_step(copied: dict, sources: List[str]) -> bool:
    """Whether a line starts with the words of a neighbouring segment instead of its own."""
    def match(words: str, source: str) -> float:
        return difflib.SequenceMatcher(None, words, _letters(source)[:len(words)], False).ratio()

    for i, text in copied.items():
        words = _letters(text)
        if len(words) < 4 or match(words, sources[i]) >= 0.6:
            continue
        near = range(max(0, i - 3), min(len(sources), i + 4))
        if any(match(words, sources[j]) >= 0.8 for j in near if j != i):
            return True
    return False


def _parse_llm(text: str, sources: List[str]) -> List[str]:
    """Match "<number>|<first words>|<Urdu>" lines to the segments. Every number has to be
    there with its own words: otherwise lines would be spoken at the wrong time."""
    count = len(sources)
    mapping: dict[int, str] = {}
    copied: dict[int, str] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+)\s*[|.\-:)]\s*(.*)$", line)
        if not m or not 1 <= int(m.group(1)) <= count or int(m.group(1)) in mapping:
            continue
        n = int(m.group(1))
        first, bar, rest = m.group(2).partition("|")
        if bar:
            copied[n - 1] = first
        mapping[n] = (rest if bar else first).strip()
    missing = [i for i in range(1, count + 1) if i not in mapping]
    if missing:
        raise ParseError(f"The translation left out {len(missing)} of {count} segments.")
    if _out_of_step(copied, sources):
        raise ParseError("The translation put lines in the wrong place.")
    return [mapping[i] for i in range(1, count + 1)]


def _about(cfg, title: str, language: str) -> str:
    """What every request gets to know about the video."""
    parts = []
    if title:
        parts.append(f"Video title: {title}")
    if language and language != "unknown":
        parts.append(f"Spoken language (ISO code): {language}")
    glossary = (getattr(cfg, "glossary", "") or "").strip()
    if glossary:
        parts.append(
            "Glossary. Always use these Urdu wordings (source term = Urdu wording):\n" + glossary
        )
    return "\n\n".join(parts)


async def _brief(texts: List[str], about: str, cfg, backend: str, usage: llm.Usage) -> str:
    """Notes about the whole video, or "" when one batch already shows all of it."""
    transcript = "\n".join(texts)
    if len(texts) <= _BATCH or len(transcript) > _BRIEF_MAX_CHARS:
        return ""
    try:
        return await llm.complete(BRIEF_PROMPT, f"{about}\n\nTranscript:\n{transcript}", cfg, backend, usage)
    except Exception:  # noqa: BLE001
        # The notes only help. A real problem, such as a wrong key, shows up in the translation.
        logging.exception("Could not prepare notes for the translation")
        return ""


async def _in_batches(
    texts: List[str], system: str, about: str, cfg, backend: str, usage: llm.Usage,
    progress: Progress, label: str, drafts: Optional[List[str]] = None,
    seconds: Optional[List[float]] = None,
) -> List[str]:
    total = len(texts)
    done = 0
    limit = asyncio.Semaphore(_PARALLEL)

    def room(i: int) -> str:
        return f"[{max(2, round(seconds[i] * _WORDS_PER_SECOND))} words] " if seconds else ""

    async def run(start: int, end: int) -> List[str]:
        parts = [about] if about else []
        before = texts[max(0, start - _CONTEXT):start]
        after = texts[end:end + _CONTEXT]
        if before:
            parts.append("Said just before (context only, don't translate):\n" + "\n".join(before))
        if after:
            parts.append("Said just after (context only, don't translate):\n" + "\n".join(after))
        if drafts is None:
            lines = [f"{n}. {room(start + n - 1)}{t}" for n, t in enumerate(texts[start:end], 1)]
            parts.append("Translate these segments:\n" + "\n".join(lines))
        else:
            pairs = zip(texts[start:end], drafts[start:end])
            lines = [f"{n}. Original: {t}\n   Draft: {d}" for n, (t, d) in enumerate(pairs, 1)]
            parts.append("Review these segments:\n" + "\n".join(lines))
        try:
            async with limit:
                reply = await llm.complete(system, "\n\n".join(parts), cfg, backend, usage)
            return _parse_llm(reply, texts[start:end])
        except (ParseError, llm.ReplyTooLong):
            # The model merged or skipped lines: split and retry until it fits.
            if end - start <= 1:
                # Better one silent or unreviewed line than no dub at all.
                logging.warning("No usable reply for segment %d", start + 1)
                return [drafts[start] if drafts else ""]
            mid = (start + end) // 2
            return await run(start, mid) + await run(mid, end)

    async def batch(start: int) -> List[str]:
        nonlocal done
        end = min(start + _BATCH, total)
        out = await run(start, end)
        done += end - start
        if progress:
            progress(done / total, label)
        return out

    tasks = [asyncio.create_task(batch(start)) for start in range(0, total, _BATCH)]
    try:
        results = await asyncio.gather(*tasks)
    except BaseException:
        # Stop the other batches too: they cost money.
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
    return [line for part in results for line in part]


async def translate_llm(
    texts: List[str], cfg, backend: str, progress: Progress = None,
    title: str = "", language: str = "", usage: Optional[llm.Usage] = None,
    seconds: Optional[List[float]] = None,
) -> List[str]:
    """Translate with a language model, then check it against the original if asked to.
    ``seconds`` is the time there is to speak each line."""
    usage = usage if usage is not None else llm.Usage()
    texts = [" ".join(t.split()) for t in texts]
    about = _about(cfg, title, language)
    notes = await _brief(texts, about, cfg, backend, usage)
    if notes:
        about += "\n\nNotes about the whole video:\n" + notes
    urdu = await _in_batches(texts, TRANSLATE_PROMPT, about, cfg, backend, usage, progress, "translating",
                             seconds=seconds)
    if getattr(cfg, "llm_correct", False):
        urdu = await _in_batches(
            texts, REVIEW_PROMPT, about, cfg, backend, usage, progress, "proofreading", drafts=urdu)
    if not any(urdu):
        raise RuntimeError("The translation came back empty. Try another model.")
    return urdu


# --------------------------------------------------------------------------- #
# Free Google backend (gtx endpoint, batched)
# --------------------------------------------------------------------------- #

def _gtx_call(client: httpx.Client, text: str):
    """One request to Google's gtx endpoint -> parsed JSON."""
    resp = client.post(
        _GTX_URL,
        params={"client": "gtx", "sl": "auto", "tl": "ur", "dt": "t"},
        data={"q": text},
        headers=_GTX_HEADERS,
        timeout=60,
    )
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list) or not data or not isinstance(data[0], list):
        raise RuntimeError(f"Unexpected Google response: {resp.text[:200]}")
    return data


def _gtx_join(data) -> str:
    pieces = [chunk[0] for chunk in data[0] if chunk and chunk[0]]
    return "".join(pieces).strip()


def _gtx_translate_one(client: httpx.Client, text: str) -> str:
    return _gtx_join(_gtx_call(client, text))


def _gtx_translate_batch(client: httpx.Client, texts: List[str]) -> List[str]:
    """Translate a batch of one-line segments in a single request.

    Segments are joined with newlines; Google normally preserves the line
    breaks. If the number of lines doesn't match, fall back to single calls.
    """
    joined = "\n".join(texts)
    translated = _gtx_join(_gtx_call(client, joined))
    parts = translated.split("\n")
    if len(parts) == len(texts):
        return [p.strip() for p in parts]
    if len(texts) == 1:
        return [translated.strip()]
    return [_gtx_translate_one(client, t) for t in texts]


def _gtx_retry(fn, attempts: int = 5):
    for attempt in range(attempts):
        try:
            return fn()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if attempt == attempts - 1:
                if status == 429:
                    raise RuntimeError(
                        "Google Translate is rate-limiting this connection (HTTP 429). "
                        "Wait a few minutes and try again, or switch Translation to "
                        "a service with an API key (better quality)."
                    ) from exc
                raise
            if status == 429:
                time.sleep(min(10 * (2 ** attempt), 60))
            else:
                time.sleep(min(2 ** attempt, 20))
        except Exception:
            if attempt == attempts - 1:
                raise
            time.sleep(min(2 ** attempt, 20))


def _gtx_client() -> httpx.Client:
    """HTTP/2 client for gtx.

    Google rate-limits HTTP/1.1 requests to this endpoint from some IPs
    (returns a 429 "Sorry" page); the same requests over HTTP/2 succeed.
    """
    try:
        return httpx.Client(http2=True)
    except Exception:
        return httpx.Client()


def translate_google(
    texts: List[str], progress: Optional[Callable[[float, str], None]] = None
) -> List[str]:
    """Translate segments to Urdu via Google's gtx endpoint (sync; run in a thread)."""
    clean = [" ".join((t or "").split()) for t in texts]
    results: List[str] = [""] * len(clean)
    pending = [(i, t) for i, t in enumerate(clean) if t]
    total = len(pending)
    if total == 0:
        return results

    done = 0
    pos = 0
    with _gtx_client() as client:
        while pos < len(pending):
            batch = []
            chars = 0
            while pos < len(pending) and len(batch) < _GTX_MAX_ITEMS:
                i, t = pending[pos]
                if batch and chars + len(t) > _GTX_MAX_CHARS:
                    break
                batch.append((i, t))
                chars += len(t)
                pos += 1

            batch_texts = [t for _, t in batch]
            translated = _gtx_retry(lambda: _gtx_translate_batch(client, batch_texts))
            for (i, _), out in zip(batch, translated):
                results[i] = out
            done += len(batch)
            if progress:
                progress(done / total, "translating")
            time.sleep(_GTX_PAUSE)

    return results


def settings_key(cfg, backend: str, title: str = "") -> str:
    """Changes whenever a setting that affects the translation does, so that a saved
    translation is only reused for the same settings."""
    parts: list = [backend]
    if backend == "openai":
        parts += [cfg.openai_base_url.rstrip("/"), cfg.openai_model]
    elif backend == "claude":
        parts += [cfg.anthropic_model]
    elif backend in SERVICES:
        parts += [cfg.services[backend].base_url, cfg.services[backend].model]
    elif backend == "ollama":
        parts += [cfg.ollama_base_url.rstrip("/"), cfg.ollama_model]
    if backend in LLM_BACKENDS:
        parts += [_PROMPT_VERSION, bool(cfg.llm_correct), title]
    if backend != "google":
        parts.append((cfg.glossary or "").strip())
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()
