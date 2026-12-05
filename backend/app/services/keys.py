"""Per-user provider API keys: validation, encrypted storage, and building a user's providers."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.crypto import DecryptionError, get_secret_box
from app.core.logging import get_logger
from app.db import models as m
from app.providers.manager import ProviderManager

log = get_logger("keys")

# Where a person gets a key. Plain links shown in the UI; verify they are still current when shipping.
PROVIDER_INFO = {
    "gemini": {"label": "Google Gemini", "key_url": "https://aistudio.google.com/apikey",
               "note": "Create a key in Google AI Studio."},
    "groq": {"label": "Groq", "key_url": "https://console.groq.com/keys",
             "note": "Create a key in the Groq console."},
    "openrouter": {"label": "OpenRouter", "key_url": "https://openrouter.ai/keys",
                   "note": "Create a key at OpenRouter. Paid models need credits; some models are free."},
    "openai": {"label": "OpenAI", "key_url": "https://platform.openai.com/api-keys",
               "note": "Create a secret key on the OpenAI platform. API use is billed separately from ChatGPT."},
    "anthropic": {"label": "Anthropic (Claude)", "key_url": "https://console.anthropic.com/settings/keys",
                  "note": "Create a key in the Anthropic console. API use needs credits."},
    "mistral": {"label": "Mistral", "key_url": "https://console.mistral.ai/api-keys",
                "note": "Create a key in the Mistral console."},
    "deepseek": {"label": "DeepSeek", "key_url": "https://platform.deepseek.com/api_keys",
                 "note": "Create a key on the DeepSeek platform. Text only (no images)."},
    "xai": {"label": "xAI (Grok)", "key_url": "https://console.x.ai",
            "note": "Create a key in the xAI console."},
    "together": {"label": "Together AI", "key_url": "https://api.together.xyz/settings/api-keys",
                 "note": "Create a key in Together settings. Hosts many open models."},
    "ollama": {"label": "Ollama (local)", "key_url": "https://ollama.com/download",
               "note": "No key. Install Ollama on the server's computer and run `ollama serve`."},
}
KEY_PROVIDERS = ("gemini", "groq", "openrouter", "openai", "anthropic", "mistral", "deepseek", "xai", "together")  # providers that take a user-supplied key
_BAD_KEY = re.compile(r"\b(401|403)\b|api key not valid|invalid api key|unauthori[sz]ed|invalid_api_key|"
                      r"incorrect api key|permission denied|authentication", re.IGNORECASE)


@dataclass
class KeyCheck:
    ok: bool
    status: str  # valid | invalid | unreachable
    detail: str


def clean_key(raw: str) -> str:
    return raw.strip().strip('"').strip("'")


def key_problem(key: str) -> str | None:
    if not (8 <= len(key) <= 512):
        return "That does not look like an API key (wrong length)"
    if re.search(r"\s", key):
        return "An API key has no spaces or line breaks"
    return None


async def validate_key(provider_id: str, key: str, settings: Settings | None = None) -> KeyCheck:
    """Ask the provider itself. Nothing is stored here."""
    s = settings or get_settings()
    mgr = ProviderManager.for_keys(s, {provider_id: key})
    health = await mgr.get(provider_id).health_check()
    if health.reachable:
        return KeyCheck(True, "valid", "Key accepted by the provider")
    if _BAD_KEY.search(health.detail or ""):
        return KeyCheck(False, "invalid", "The provider rejected this key")
    return KeyCheck(False, "unreachable", health.detail or "Could not reach the provider")


async def save_key(db: AsyncSession, user_id: str, provider_id: str, key: str, check: KeyCheck) -> None:
    box = get_secret_box(get_settings())
    row = (await db.execute(select(m.UserProviderKey).where(
        m.UserProviderKey.user_id == user_id, m.UserProviderKey.provider_id == provider_id))).scalar_one_or_none()
    enc = box.encrypt(key)
    if row is None:
        row = m.UserProviderKey(user_id=user_id, provider_id=provider_id, encrypted_key=enc,
                                key_hint=key[-4:])
        db.add(row)
    else:
        row.encrypted_key, row.key_hint = enc, key[-4:]
    row.status, row.status_detail, row.checked_at = check.status, check.detail, datetime.now(UTC)
    await db.commit()


async def delete_key(db: AsyncSession, user_id: str, provider_id: str) -> bool:
    res = await db.execute(delete(m.UserProviderKey).where(
        m.UserProviderKey.user_id == user_id, m.UserProviderKey.provider_id == provider_id))
    await db.commit()
    return bool(res.rowcount)


async def key_rows(db: AsyncSession, user_id: str) -> dict[str, m.UserProviderKey]:
    rows = (await db.execute(select(m.UserProviderKey).where(m.UserProviderKey.user_id == user_id))).scalars()
    return {r.provider_id: r for r in rows}


async def decrypted_keys(db: AsyncSession, user_id: str) -> dict[str, str]:
    box = get_secret_box(get_settings())
    out: dict[str, str] = {}
    for pid, row in (await key_rows(db, user_id)).items():
        try:
            out[pid] = box.decrypt(row.encrypted_key)
        except DecryptionError:
            log.error("stored_key_undecryptable", provider=pid)  # never log the value
    return out


async def build_manager(db: AsyncSession, user_id: str) -> ProviderManager:
    return ProviderManager.for_keys(get_settings(), await decrypted_keys(db, user_id))


async def available_providers(db: AsyncSession, user_id: str) -> set[str]:
    """Providers this user can actually use: a stored key, a server key (if enabled), or shared Ollama."""
    s = get_settings()
    have = set(await key_rows(db, user_id))
    if s.server_keys_enabled:
        for name, env in (("gemini", s.gemini_api_key), ("groq", s.groq_api_key),
                          ("openrouter", s.openrouter_api_key)):
            if env:
                have.add(name)
    if s.ollama_enabled:
        have.add("ollama")
    return have
