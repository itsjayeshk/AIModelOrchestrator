"""Strategies, model registry and settings endpoints."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user, user_manager
from app.db import models as m
from app.db.session import get_session
from app.orchestration.strategies import all_strategies
from app.providers.base import ProviderError
from app.providers.capabilities import image_support
from app.providers.manager import ProviderManager
from app.services import config_store as cs
from app.services import keys as keysvc

router = APIRouter(tags=["config"])


@router.get("/strategies")
async def strategies():
    return [{"id": s.id, "name": s.display_name, "description": s.description} for s in all_strategies()]


@router.get("/routing/categories")
async def routing_categories():
    from app.orchestration.router import CATEGORIES
    return [{"id": k, "name": v[0], "description": v[1]} for k, v in CATEGORIES.items()]


@router.get("/models")
async def list_registry(user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """Only models reachable with this user's own providers/keys are listed."""
    reg = await cs.load_registry(session, user.id, await keysvc.available_providers(session, user.id))
    return [{
        "provider": e.provider, "model_id": e.model_id, "display_name": e.display_name,
        "tier": e.tier.value, "is_local": e.is_local, "context_window": e.context_window,
        "images": image_support(e.provider, e.model_id),
        "price": None if e.price is None else {
            "input_per_mtok": e.price.input_per_mtok, "output_per_mtok": e.price.output_per_mtok,
            "currency": e.price.currency, "source": e.price.source,
            "verified_on": e.price.verified_on.isoformat()},
    } for e in sorted(reg.all(), key=lambda e: (e.provider, e.model_id))]


@router.post("/models/refresh")
async def refresh_models(user: m.User = Depends(current_user), mgr: ProviderManager = Depends(user_manager),
                         session: AsyncSession = Depends(get_session)):
    """Discover models from every provider this user has a key for. Failures are reported per provider."""
    report = {}
    for name in mgr.names():
        p = mgr.get(name)
        if not p.is_configured():
            report[name] = {"status": "not_configured", "added": 0}
            continue
        try:
            report[name] = {"status": "ok", "added": await cs.upsert_models(session, user.id, name, await p.list_models())}
        except ProviderError as e:
            report[name] = {"status": "error", "message": e.message, "added": 0}
    return report


class PriceBody(BaseModel):
    price: cs.PriceInput | None


@router.put("/models/{provider}/{model_id:path}/price")
async def put_price(provider: str, model_id: str, body: PriceBody, user: m.User = Depends(current_user),
                    mgr: ProviderManager = Depends(user_manager), session: AsyncSession = Depends(get_session)):
    if provider not in mgr.names():
        raise HTTPException(404, "Unknown provider")
    await cs.set_model_price(session, user.id, provider, model_id, body.price)
    return {"ok": True}


@router.get("/settings")
async def get_settings_route(user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return (await cs.get_user_settings(session, user.id)).model_dump(mode="json")


@router.put("/settings")
async def put_settings(body: cs.UserSettings, user: m.User = Depends(current_user),
                       mgr: ProviderManager = Depends(user_manager), session: AsyncSession = Depends(get_session)):
    names = set(mgr.names())
    from app.orchestration.router import CATEGORIES
    unknown_cats = sorted(set(body.routing_rules) - set(CATEGORIES))
    if unknown_cats:
        raise HTTPException(422, f"Unknown routing categories: {', '.join(unknown_cats)}")
    refs = list(body.cheap_models) + [r for r in (body.strong_model, body.direct_model) if r] \
        + list(body.routing_rules.values())
    bad = sorted({r.provider for r in refs} - names)
    if bad:
        raise HTTPException(422, f"Unknown provider(s): {', '.join(bad)}")
    usable = await keysvc.available_providers(session, user.id)
    nokey = sorted({r.provider for r in refs} - usable)
    if nokey:
        raise HTTPException(422, f"Add an API key for {', '.join(nokey)} before using its models")
    from app.orchestration.strategies import get_strategy
    from app.orchestration.strategies.base import ConfigurationError
    try:
        get_strategy(body.default_strategy)
    except ConfigurationError as e:
        raise HTTPException(422, str(e)) from e
    return (await cs.save_user_settings(session, user.id, body)).model_dump(mode="json")


@router.get("/tier-health")
async def tier_health(user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """Heuristic warnings about the saved cheap/strong tiers (same developer, too few models, ...)."""
    from app.services.tier_health import tier_warnings
    st = await cs.get_user_settings(session, user.id)
    return {"warnings": tier_warnings(st.cheap_models, st.strong_model)}


@router.get("/audit")
async def audit_stats(user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    """Label-free audit counts per agreement pattern, as used by Audit-gated DEO."""
    st = await cs.get_user_settings(session, user.id)
    table = await cs.load_audit_table(session, user.id)
    rows = []
    for k, e in sorted(table.items()):
        rate = e.disagreement
        trusted = e.n >= st.audit_min_n and rate is not None and rate <= st.audit_max_disagreement
        rows.append({"pattern": k, "n": e.n, "differed": e.differed, "disagreement": rate, "trusted": trusted})
    return {"min_n": st.audit_min_n, "max_disagreement": st.audit_max_disagreement, "patterns": rows}
