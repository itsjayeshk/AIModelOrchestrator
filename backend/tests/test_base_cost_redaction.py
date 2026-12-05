import asyncio
from datetime import date

import pytest

from app.core.redaction import redact, redact_mapping
from app.costing.calculator import CostKind, estimate_cost, sum_costs
from app.providers.base import CallStatus, GenerateRequest, Provider, Usage
from app.registry.models import ModelEntry, ModelRegistry, Price, Tier


class SlowProvider(Provider):
    name = "slow"
    def is_configured(self): return True
    async def _generate_once(self, req): await asyncio.sleep(5); return "x", Usage()
    def stream(self, req): raise NotImplementedError
    async def list_models(self): return []
    async def health_check(self): raise NotImplementedError


async def test_timeout_is_reported_and_retry_limited():
    p = SlowProvider(); p.max_retries = 1; p.backoff_base = 0
    r = await p.generate(GenerateRequest("m", "q", timeout_seconds=0.05))
    assert r.status == CallStatus.TIMEOUT and r.retry_count == 1 and r.text is None


def priced(local=False, price=True):
    return ModelEntry("p", "m", "M", Tier.CHEAP, is_local=local,
                      price=Price(0.5, 1.5, "https://example.test/pricing", date(2026, 1, 1)) if price else None)


def test_cost_estimated_with_provenance():
    c = estimate_cost(priced(), Usage(1_000_000, 2_000_000))
    assert c.kind == CostKind.ESTIMATED and c.amount == pytest.approx(3.5)
    assert c.price_source and c.price_verified_on == "2026-01-01"


def test_cost_unavailable_without_price_or_usage():
    assert estimate_cost(priced(price=False), Usage(1, 1)).kind == CostKind.UNAVAILABLE
    assert estimate_cost(priced(), Usage(None, None)).kind == CostKind.UNAVAILABLE
    assert estimate_cost(None, Usage(1, 1)).kind == CostKind.UNAVAILABLE


def test_local_is_no_charge_and_labelled():
    c = estimate_cost(priced(local=True, price=False), Usage(None, None))
    assert c.kind == CostKind.LOCAL_NO_CHARGE and c.amount == 0.0 and "electricity" in c.reason


def test_sum_hides_partial_totals():
    ok = estimate_cost(priced(), Usage(1000, 1000))
    bad = estimate_cost(priced(price=False), Usage(1, 1))
    assert sum_costs([ok, bad]).kind == CostKind.UNAVAILABLE
    assert sum_costs([ok, ok]).amount == pytest.approx(2 * ok.amount)


def test_price_requires_source():
    with pytest.raises(ValueError):
        Price(1, 1, "  ", date.today())


def test_registry_roundtrip(tmp_path):
    reg = ModelRegistry(); reg.upsert(priced())
    reg.save(tmp_path / "m.json")
    loaded = ModelRegistry.load(tmp_path / "m.json")
    assert loaded.get("p", "m").price.source == "https://example.test/pricing"
    assert loaded.by_tier(Tier.CHEAP)


def test_redaction():
    s = "key=AIzaSyABCDEFGHIJKLMNOPQRSTUV and sk-or-v1-abcdef123456 and gsk_abcdefghij123 Bearer abc12345678"
    out = redact(s)
    for secret in ("AIzaSy", "sk-or-v1", "gsk_abc", "abc12345678"):
        assert secret not in out
    assert redact_mapping({"api_key": "x", "n": {"authorization": "y"}}) == \
        {"api_key": "[REDACTED]", "n": {"authorization": "[REDACTED]"}}
