"""Replayable response cache used by experiments, so runs (and strategy comparisons) can be
reproduced exactly from recorded model outputs, independent of provider nondeterminism."""
from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.exc import IntegrityError

from app.core.logging import get_logger
from app.db import models as m
from app.db.session import session_scope
from app.providers.base import (
    CallStatus,
    GenerateRequest,
    HealthStatus,
    Provider,
    ProviderModel,
    ProviderResult,
    StreamChunk,
    Usage,
)
from app.providers.manager import ProviderManager

log = get_logger("cache")


@dataclass
class CachedResponse:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: float | None


class ResponseStore(Protocol):
    async def get(self, key: str) -> CachedResponse | None: ...
    async def put(self, key: str, provider: str, model: str, value: CachedResponse) -> None: ...


class MemoryResponseStore:
    def __init__(self):
        self.data: dict[str, CachedResponse] = {}

    async def get(self, key):
        return self.data.get(key)

    async def put(self, key, provider, model, value):
        self.data.setdefault(key, value)


class DBResponseStore:
    """Cached responses are scoped to one user: the stored key mixes in the user id, so one account can
    never be served another account's cached model output."""

    def __init__(self, user_id: str):
        self._lock = asyncio.Lock()
        self._user = user_id

    def _k(self, key: str) -> str:
        return hashlib.sha256(f"{self._user}:{key}".encode()).hexdigest()

    async def get(self, key):
        key = self._k(key)
        async with session_scope() as s:
            row = await s.get(m.ResponseCache, key)
            if row is None:
                return None
            return CachedResponse(row.text, row.input_tokens, row.output_tokens, row.latency_ms)

    async def put(self, key, provider, model, value):
        """First writer wins. A concurrent writer of the same key is not an error."""
        key = self._k(key)
        async with self._lock, session_scope() as s:
            if await s.get(m.ResponseCache, key) is not None:
                return
            s.add(m.ResponseCache(key=key, provider_id=provider, model_id=model, text=value.text,
                                  input_tokens=value.input_tokens, output_tokens=value.output_tokens,
                                  latency_ms=value.latency_ms))
            try:
                await s.commit()
            except IntegrityError:
                await s.rollback()  # another store instance wrote it between our check and commit


def cache_key(provider: str, req: GenerateRequest) -> str:
    parts = [provider, req.model, req.system, req.prompt, req.temperature, req.max_output_tokens]
    if req.images:  # only when present, so keys of text-only requests are unchanged
        parts.append([hashlib.sha256(i.data.encode()).hexdigest() for i in req.images])
    payload = json.dumps(parts, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


class CachingProvider(Provider):
    """Serves a cached response when one exists (even if the provider is no longer configured)."""

    def __init__(self, inner: Provider, store: ResponseStore):
        self.inner, self.store, self.name = inner, store, inner.name

    def is_configured(self) -> bool:
        return self.inner.is_configured()

    async def generate(self, req: GenerateRequest) -> ProviderResult:
        key = cache_key(self.name, req)
        try:
            hit = await self.store.get(key)
        except Exception as e:  # noqa: BLE001 - the cache is an optimisation, never a failure source
            log.warning("cache_read_failed", error_type=type(e).__name__)
            hit = None
        if hit is not None:
            return ProviderResult(self.name, req.model, CallStatus.SUCCESS, hit.text,
                                  Usage(hit.input_tokens, hit.output_tokens), hit.latency_ms, 0, None,
                                  cached=True)
        res = await self.inner.generate(req)
        if res.ok and res.text is not None:
            try:
                await self.store.put(key, self.name, req.model,
                                     CachedResponse(res.text, res.usage.input_tokens,
                                                    res.usage.output_tokens, res.latency_ms))
            except Exception as e:  # noqa: BLE001
                log.warning("cache_write_failed", error_type=type(e).__name__)
        return res

    async def _generate_once(self, req):  # pragma: no cover - generate() is overridden
        raise NotImplementedError

    def stream(self, req: GenerateRequest):
        return self.inner.stream(req)

    async def list_models(self) -> list[ProviderModel]:
        return await self.inner.list_models()

    async def health_check(self) -> HealthStatus:
        return await self.inner.health_check()


class CachingProviderManager(ProviderManager):
    def __init__(self, inner: ProviderManager, store: ResponseStore):
        self._inner, self._store = inner, store
        self._providers = {}

    def get(self, name: str) -> Provider:
        return CachingProvider(self._inner.get(name), self._store)

    def names(self) -> list[str]:
        return self._inner.names()


__all__ = ["CachedResponse", "CachingProviderManager", "DBResponseStore", "MemoryResponseStore",
           "ResponseStore", "StreamChunk", "cache_key"]
