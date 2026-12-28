"""One request to the language model that translates: OpenAI-compatible or Claude."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

import httpx

_TIMEOUT = 600.0  # reasoning models can think for minutes about a full batch
_ATTEMPTS = 4
_CLAUDE_MAX_TOKENS = 32000

# Models that take `fallbacks`: when their safety filter declines a request by
# mistake, the API lets another Claude model answer it.
_CLAUDE_FALLBACKS = ("claude-opus-5", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-fable-5")


class ReplyTooLong(RuntimeError):
    """The model stopped before it had finished the reply."""


@dataclass
class Usage:
    input: int = 0
    output: int = 0


async def complete(system: str, user: str, cfg, backend: str, usage: Usage) -> str:
    """Return the model's reply. ``usage`` adds up the tokens, which are what costs money."""
    if backend == "claude":
        return await _claude(system, user, cfg, usage)
    return await _openai(system, user, cfg, usage)


async def _openai(system: str, user: str, cfg, usage: Usage) -> str:
    payload = {
        "model": cfg.openai_model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    base = cfg.openai_base_url.rstrip("/")
    if httpx.URL(base).host not in ("api.openai.com", "api.anthropic.com"):
        # Local and other models translate more steadily this way. The current
        # OpenAI and Claude models refuse requests that set it.
        payload["temperature"] = 0.3
    headers = {"Authorization": f"Bearer {cfg.openai_api_key}"}

    async with httpx.AsyncClient(timeout=httpx.Timeout(_TIMEOUT, connect=20.0)) as client:
        for attempt in range(_ATTEMPTS):
            last = attempt == _ATTEMPTS - 1
            try:
                resp = await client.post(f"{base}/chat/completions", headers=headers, json=payload)
            except httpx.TransportError as exc:
                if last:
                    raise RuntimeError(f"Couldn't reach the translation service at {base}: {exc!r}") from exc
                await asyncio.sleep(2 ** attempt)
                continue
            if resp.status_code == 400 and "temperature" in payload and "temperature" in resp.text:
                del payload["temperature"]
                continue
            # "insufficient_quota" is a 429 too, but waiting doesn't help there.
            retry = resp.status_code == 429 and "insufficient_quota" not in resp.text
            if (retry or resp.status_code >= 500) and not last:
                await asyncio.sleep(_retry_after(resp, 2 ** (attempt + 1)))
                continue
            break
    if resp.status_code != 200:
        raise RuntimeError(f"Translation API returned {resp.status_code}: {resp.text[:500]}")
    data = resp.json()
    used = data.get("usage") or {}
    usage.input += used.get("prompt_tokens") or 0
    usage.output += used.get("completion_tokens") or 0
    choice = data["choices"][0]
    if choice.get("finish_reason") == "length":
        raise ReplyTooLong("The translation was cut off.")
    text = choice["message"].get("content")
    if not text:
        raise RuntimeError(f"{cfg.openai_model} didn't translate: {choice['message'].get('refusal') or 'empty reply'}")
    return text


def _retry_after(resp: httpx.Response, default: float) -> float:
    try:
        return min(float(resp.headers["retry-after"]), 60.0)
    except (KeyError, ValueError):
        return default


async def _claude(system: str, user: str, cfg, usage: Usage) -> str:
    import anthropic

    model = cfg.anthropic_model
    options = {}
    if model.startswith(_CLAUDE_FALLBACKS):
        options = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    try:
        # The SDK retries by itself when Claude is busy.
        async with anthropic.AsyncAnthropic(
            api_key=cfg.anthropic_api_key, timeout=_TIMEOUT, max_retries=_ATTEMPTS - 1
        ) as client:
            async with client.beta.messages.stream(
                model=model,
                max_tokens=_CLAUDE_MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": user}],
                **options,
            ) as stream:
                reply = await stream.get_final_message()
    except anthropic.AuthenticationError as exc:
        raise RuntimeError("Claude didn't accept the API key. Check it in Claude translation settings.") from exc
    except anthropic.NotFoundError as exc:
        raise RuntimeError(f"Claude has no model called {model}. Check it in Claude translation settings.") from exc
    except anthropic.RateLimitError as exc:
        raise RuntimeError("Claude is limiting this key's requests. Wait a few minutes and try again.") from exc
    except anthropic.APIStatusError as exc:
        raise RuntimeError(f"Claude returned {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise RuntimeError(f"Couldn't reach Claude: {exc}") from exc
    usage.input += reply.usage.input_tokens
    usage.output += reply.usage.output_tokens
    if reply.stop_reason == "refusal":
        raise RuntimeError(f"{model} declined to translate part of this video. Try another model.")
    if reply.stop_reason == "max_tokens":
        raise ReplyTooLong("The translation was cut off.")
    return "".join(block.text for block in reply.content if block.type == "text")
