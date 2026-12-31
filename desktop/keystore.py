"""The API keys for translation, kept in Windows Credential Manager or the Mac Keychain."""
from __future__ import annotations

import logging
import os
import sys

from app.services import SERVICES
from desktop.version import APP_NAME

STORE_NAME = {"darwin": "Mac Keychain", "win32": "Windows Credential Manager"}.get(sys.platform, "")
# "openai" keeps the name 2.1.3 gave it, so saved keys are still found.
_ACCOUNTS = {"openai": "OpenAI API key", "claude": "Claude API key",
             **{name: f"{service.name} API key" for name, service in SERVICES.items()}}


def _service() -> str:
    # Tests use their own name, so they never touch a real key.
    return os.environ.get("NEXADUB_KEY_SERVICE", APP_NAME)


def _backend():
    # Named directly: keyring's own search doesn't work inside a PyInstaller app.
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring

        return Keyring()
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        return WinVaultKeyring()
    raise RuntimeError("No password store on this system")


def _failed(action: str) -> str:
    logging.exception("Key store: could not %s", action)
    return f"NexaDub couldn't {action} the key in the {STORE_NAME or 'password store'}."


def save(key: str, provider: str = "openai") -> str:
    """Store the key. Returns an error message, or "" when it is really there."""
    try:
        backend = _backend()
        backend.set_password(_service(), _ACCOUNTS[provider], key)
        if backend.get_password(_service(), _ACCOUNTS[provider]) == key:
            return ""
        return f"The {STORE_NAME} didn't keep the key."
    except Exception:  # noqa: BLE001
        return _failed("save")


def load(provider: str = "openai") -> tuple[str, str]:
    """Return ``(key, error)``; both are "" when no key is stored."""
    try:
        return _backend().get_password(_service(), _ACCOUNTS[provider]) or "", ""
    except Exception:  # noqa: BLE001
        return "", _failed("read")


def delete(provider: str = "openai") -> str:
    """Remove the key. Returns an error message, or ""."""
    try:
        backend = _backend()
        if backend.get_password(_service(), _ACCOUNTS[provider]) is not None:
            backend.delete_password(_service(), _ACCOUNTS[provider])
        return ""
    except Exception:  # noqa: BLE001
        return _failed("remove")
