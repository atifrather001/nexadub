"""Economical translation services that work like OpenAI, each with its own key."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Service:
    name: str
    base_url: str
    model: str
    key: str = ""


# Checked against each service's own documentation on 2026-12-31. The page lists the
# same default models as hints (SERVICES in app.js).
SERVICES = {
    "deepseek": Service("DeepSeek", "https://api.deepseek.com", "deepseek-flash"),
    # Singapore. A key only works in the region it was made in.
    "qwen": Service("Qwen", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "qwen3.8-flash"),
    "gemini": Service("Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.5-flash-lite"),
    "openrouter": Service("OpenRouter", "https://openrouter.ai/api/v1", "deepseek/deepseek-v4.1-flash-1214"),
}
KEYED_BACKENDS = ("openai", "claude", *SERVICES)


def display_name(backend: str) -> str:
    return SERVICES[backend].name if backend in SERVICES else {"openai": "OpenAI"}.get(backend, backend.title())


def _with(service: Service, key: str, base_url: str, model: str) -> Service:
    return Service(service.name, (base_url or service.base_url).rstrip("/"), model or service.model, key or service.key)


def from_env() -> dict[str, Service]:
    """The services with the keys set on this computer, such as DEEPSEEK_API_KEY."""
    def env(name: str, what: str) -> str:
        return os.environ.get(f"{name.upper()}_{what}", "").strip()

    return {
        name: _with(service, env(name, "API_KEY"), env(name, "BASE_URL"), env(name, "MODEL"))
        for name, service in SERVICES.items()
    }


def merge(configured: dict[str, Service], sent) -> dict[str, Service]:
    """Apply what the page sent: {"deepseek": {"key": …, "base_url": …, "model": …}, …}."""
    result = dict(configured)
    for name, values in (sent if isinstance(sent, dict) else {}).items():
        if name not in result or not isinstance(values, dict):
            continue
        key, base_url, model = (str(values.get(k) or "").strip() for k in ("key", "base_url", "model"))
        # A key set on the server is never sent to an address that a visitor typed.
        result[name] = _with(result[name], key, base_url if key else "", model)
    return result


def api_key(cfg, backend: str) -> str:
    if backend in SERVICES:
        return cfg.services[backend].key
    return {"openai": cfg.openai_api_key, "claude": cfg.anthropic_api_key}.get(backend, "")


def first_with_key(cfg) -> str:
    """What Auto uses, or "" when there is no key at all."""
    return next((b for b in KEYED_BACKENDS if api_key(cfg, b)), "")


def missing_key(cfg) -> bool:
    """True when the chosen translation needs an API key that isn't there."""
    return cfg.translation_backend in KEYED_BACKENDS and not api_key(cfg, cfg.translation_backend)
