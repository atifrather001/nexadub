"""Translation into Urdu.

Two backends:
  * ``openai``  — any OpenAI-compatible chat endpoint (best quality; needs a key).
  * ``google``  — free Google Translate via the public ``gtx`` endpoint, batched
                  and throttled to stay within rate limits.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Callable, List, Optional

import httpx

SYSTEM_PROMPT = (
    "You are a professional dubbing translator. You will receive numbered spoken "
    "segments from one continuous video transcript, in order. Translate every "
    "segment into natural, conversational Urdu that a native Urdu speaker would "
    "actually say in a voice-over.\n"
    "Rules:\n"
    "- Translate meaning and intent, not word for word; keep lines short and speakable.\n"
    "- Use context from neighbouring segments to resolve ambiguous words.\n"
    "- The transcript comes from speech recognition and may contain errors; translate "
    "the likely intended meaning rather than nonsense.\n"
    "- Transliterate proper names into Urdu script and keep them consistent.\n"
    "- Preserve numbers, dates and terminology accurately.\n"
    "- No commentary. Reply with exactly one line per segment as: <number>|<urdu text>."
)


class ParseError(RuntimeError):
    """The LLM reply could not be mapped back to the input segments."""

_OPENAI_BATCH = 40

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
# OpenAI-compatible backend
# --------------------------------------------------------------------------- #

def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _parse_llm(text: str, count: int) -> List[str]:
    text = _strip_fences(text)

    # 1) Strict JSON array.
    try:
        arr = json.loads(text)
        if isinstance(arr, list) and len(arr) >= count:
            return [str(x).strip() for x in arr[:count]]
    except Exception:
        pass

    # 2) "index|text" or "index. text" lines.
    mapping: dict[int, str] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+)\s*[|.\-:)]\s*(.+)$", line.strip())
        if m:
            mapping[int(m.group(1))] = m.group(2).strip()
    if len(mapping) >= count:
        return [mapping[i] for i in range(1, count + 1)]

    # 3) Plain lines, numbering stripped.
    lines = [
        re.sub(r"^\s*\d+\s*[|.\-:)]\s*", "", line).strip()
        for line in text.splitlines()
        if line.strip()
    ]
    if len(lines) >= count:
        return lines[:count]

    raise ParseError(
        f"Translation output could not be parsed ({len(lines)} lines for {count} segments)."
    )


def _glossary_block(cfg) -> str:
    glossary = (getattr(cfg, "glossary", "") or "").strip()
    if not glossary:
        return ""
    return "\n\nUse this glossary consistently (source term => Urdu spelling):\n" + glossary


PROOFREAD_PROMPT = (
    "You are a meticulous Urdu dubbing editor. The lines below are a first-pass "
    "Urdu translation of spoken segments from a video. Rewrite each line so that "
    "it sounds like natural, idiomatic, speech-ready Urdu: fix grammar and word "
    "choice, smooth out literal phrasing, and keep it concise enough to speak. "
    "Keep the meaning, facts, names and numbers unchanged. Do not add commentary. "
    "Reply with exactly one line per segment as: <number>|<urdu text>."
)


async def _openai_chunk(texts: List[str], cfg, system: Optional[str] = None) -> List[str]:
    numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(texts))
    payload = {
        "model": cfg.openai_model,
        "messages": [
            {"role": "system", "content": system or (SYSTEM_PROMPT + _glossary_block(cfg))},
            {"role": "user", "content": f"Translate these segments:\n{numbered}"},
        ],
        "temperature": 0.3,
    }
    headers = {
        "Authorization": f"Bearer {cfg.openai_api_key}",
        "Content-Type": "application/json",
    }
    url = cfg.openai_base_url.rstrip("/") + "/chat/completions"
    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0)) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(f"Translation API returned {resp.status_code}: {resp.text[:500]}")
        data = resp.json()
    content = data["choices"][0]["message"]["content"]
    return _parse_llm(content, len(texts))


async def _openai_batched(
    texts: List[str],
    cfg,
    system: Optional[str] = None,
    progress: Optional[Callable[[float, str], None]] = None,
    label: str = "translating",
) -> List[str]:
    out: List[str] = []
    total = len(texts)

    async def do_chunk(chunk: List[str]) -> List[str]:
        try:
            return await _openai_chunk(chunk, cfg, system)
        except ParseError:
            # The model merged/skipped lines: split and retry until it fits.
            if len(chunk) <= 1:
                raise
            mid = len(chunk) // 2
            return await do_chunk(chunk[:mid]) + await do_chunk(chunk[mid:])

    for start in range(0, total, _OPENAI_BATCH):
        chunk = texts[start : start + _OPENAI_BATCH]
        out += await do_chunk(chunk)
        if progress:
            progress(min((start + len(chunk)) / total, 1.0), label)
    return out


async def translate_openai(
    texts: List[str], cfg, progress: Optional[Callable[[float, str], None]] = None
) -> List[str]:
    return await _openai_batched(texts, cfg, None, progress, "translating")


async def proofread_openai(
    texts: List[str], cfg, progress: Optional[Callable[[float, str], None]] = None
) -> List[str]:
    return await _openai_batched(texts, cfg, PROOFREAD_PROMPT, progress, "proofreading")


async def proofread(
    texts: List[str], cfg, progress: Optional[Callable[[float, str], None]] = None
) -> List[str]:
    """Optional LLM proofread pass (no-op unless an OpenAI-compatible key is set)."""
    if (
        getattr(cfg, "llm_correct", False)
        and cfg.resolved_backend() == "openai"
        and cfg.openai_api_key
    ):
        return await proofread_openai(texts, cfg, progress)
    return texts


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
                        "Wait a few minutes and try again, or switch Translation to the "
                        "OpenAI-compatible backend (better quality, no rate limit)."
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


# --------------------------------------------------------------------------- #
# Dispatcher
# --------------------------------------------------------------------------- #

async def translate(
    texts: List[str], cfg, progress: Optional[Callable[[float, str], None]] = None
) -> List[str]:
    backend = cfg.resolved_backend()
    if backend == "openai" and cfg.openai_api_key:
        return await translate_openai(texts, cfg, progress)
    return await asyncio.to_thread(translate_google, texts, progress)
