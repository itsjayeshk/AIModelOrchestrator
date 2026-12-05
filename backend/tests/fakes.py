"""Scripted fake providers for deterministic orchestration tests (no network)."""
from __future__ import annotations

from datetime import date

from app.orchestration.types import ModelRef, OrchestrationConfig
from app.providers.base import (
    CallStatus,
    GenerateRequest,
    HealthStatus,
    Provider,
    ProviderError,
    StreamChunk,
    Usage,
)
from app.providers.manager import ProviderManager
from app.registry.models import ModelEntry, ModelRegistry, Price, Tier


class FakeProvider(Provider):
    """answers: {model_id: text | Exception}. Records calls."""

    def __init__(self, name: str, answers: dict, usage=(10, 5)):
        self.name = name
        self.answers = answers
        self.usage = usage
        self.calls: list[str] = []
        self.requests: list[GenerateRequest] = []  # full requests, so tests can inspect prompts and images
        self.backoff_base = 0

    def is_configured(self) -> bool:
        return True

    async def _generate_once(self, req: GenerateRequest):
        self.calls.append(req.model)
        self.requests.append(req)
        a = self.answers[req.model]
        if isinstance(a, Exception):
            raise a
        return a, Usage(*self.usage) if self.usage else Usage()

    async def stream(self, req: GenerateRequest):
        self.calls.append(req.model)
        self.requests.append(req)
        a = self.answers[req.model]
        if isinstance(a, Exception):
            raise a
        for ch in a:
            yield StreamChunk(text=ch)
        yield StreamChunk(usage=Usage(*self.usage), done=True)

    async def list_models(self):
        return []

    async def health_check(self):
        return HealthStatus(self.name, True, True, "fake")


def boom(msg="server error", status=CallStatus.ERROR):
    return ProviderError(status, msg, retryable=False)


def setup(answers_by_provider: dict[str, dict], priced=True):
    providers = {n: FakeProvider(n, a) for n, a in answers_by_provider.items()}
    reg = ModelRegistry()
    for n, a in answers_by_provider.items():
        for mid in a:
            reg.upsert(ModelEntry(n, mid, mid, Tier.CHEAP,
                                  price=Price(1.0, 2.0, "test", date(2026, 1, 1)) if priced else None))
    return ProviderManager(providers), reg, providers


def cfg(cheap: list[tuple[str, str]], strong: tuple[str, str] | None = None, **kw) -> OrchestrationConfig:
    return OrchestrationConfig(
        cheap_models=[ModelRef(provider=p, model_id=m) for p, m in cheap],
        strong_model=ModelRef(provider=strong[0], model_id=strong[1]) if strong else None, **kw)


# ---------- auth helpers shared by API tests ----------
CSRF = {"X-Requested-With": "aimo"}
PASSWORD = "correct horse battery"


async def register(client, email="user@example.com", password=PASSWORD):
    """Create an account; the client keeps the session cookie."""
    r = await client.post("/api/auth/register", json={"email": email, "password": password}, headers=CSRF)
    assert r.status_code == 201, r.text
    return r.json()


def use_fake_providers(app, monkeypatch, mgr, providers=("gemini", "groq", "openrouter")):
    """Serve `mgr` as every user's provider manager and treat `providers` as having keys.
    Auth, cookies, CSRF and per-user scoping all stay real."""
    from app.api import deps
    from app.services import keys as keysvc

    async def _avail(db, user_id):
        return set(providers) | {"ollama"}

    app.dependency_overrides[deps.user_manager] = lambda: mgr
    monkeypatch.setattr(keysvc, "available_providers", _avail)
