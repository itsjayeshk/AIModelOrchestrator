"""Real-provider checks. Opt-in: they make live calls and may incur provider charges.

    AIMO_RUN_INTEGRATION=1 AIMO_IT_GEMINI_MODEL=<id> pytest -m integration -v

A provider is tested only if its credentials (or, for Ollama, a reachable server) are present.
Model ids are never guessed: set AIMO_IT_<PROVIDER>_MODEL (Ollama falls back to its first installed model).
"""
from __future__ import annotations

import os

import pytest

from app.core.config import get_settings
from app.providers.base import CallStatus, GenerateRequest
from app.providers.manager import ProviderManager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("AIMO_RUN_INTEGRATION") != "1",
                       reason="set AIMO_RUN_INTEGRATION=1 to run live-provider tests"),
]

PROVIDERS = ["gemini", "openrouter", "groq", "ollama"]


@pytest.fixture(scope="module")
def manager() -> ProviderManager:
    return ProviderManager.from_settings(get_settings())  # env keys only; set the *_API_KEY vars to test


async def _ready(manager: ProviderManager, name: str):
    health = await manager.get(name).health_check()
    if not health.configured:
        pytest.skip(f"{name} not configured: {health.detail}")
    if health.reachable is False:
        pytest.fail(f"{name} is configured but not reachable: {health.detail}")
    return health


@pytest.mark.parametrize("name", PROVIDERS)
async def test_health_and_model_listing(manager, name):
    await _ready(manager, name)
    models = await manager.get(name).list_models()
    assert models, f"{name} reported no models"
    assert all(m.provider == name and m.model_id for m in models)


@pytest.mark.parametrize("name", PROVIDERS)
async def test_generate_returns_text_and_latency(manager, name):
    await _ready(manager, name)
    provider = manager.get(name)
    model = os.environ.get(f"AIMO_IT_{name.upper()}_MODEL")
    if not model and name == "ollama":
        installed = await provider.list_models()
        model = installed[0].model_id if installed else None
    if not model:
        pytest.skip(f"set AIMO_IT_{name.upper()}_MODEL to test generation")
    res = await provider.generate(GenerateRequest(
        model=model, prompt="Reply with the single word: ok", temperature=0, max_output_tokens=16))
    assert res.status == CallStatus.SUCCESS, res.error
    assert res.text and res.text.strip()
    assert res.latency_ms is not None and res.latency_ms > 0
    # Token usage may legitimately be missing; it must then be None, never a made-up number.
    for v in (res.usage.input_tokens, res.usage.output_tokens):
        assert v is None or v >= 0


async def test_invalid_key_is_reported_not_leaked(manager):
    """A bad credential must surface as a failed call whose message does not echo the key."""
    from app.providers.openrouter import OpenRouterProvider
    s = get_settings()
    bad = OpenRouterProvider("sk-or-INVALID-KEY-FOR-TEST", s.openrouter_base_url)
    bad.max_retries = 0
    res = await bad.generate(GenerateRequest(model="x/y", prompt="hi", max_output_tokens=4))
    assert res.status != CallStatus.SUCCESS
    assert "INVALID-KEY-FOR-TEST" not in (res.error or "")
