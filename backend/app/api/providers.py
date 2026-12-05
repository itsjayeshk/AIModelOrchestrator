from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import user_manager
from app.providers.base import ProviderError
from app.providers.manager import ProviderManager

router = APIRouter(tags=["providers"])


@router.get("/providers")
async def provider_status(mgr: ProviderManager = Depends(user_manager)):
    """Setup/health status for each provider, using THIS user's keys. Never returns key material."""
    out = []
    for h in await mgr.health():
        detail = h.detail if h.configured else "No API key added yet"
        out.append({"provider": h.provider, "configured": h.configured, "reachable": h.reachable,
                    "detail": detail})
    return out


@router.get("/providers/{name}/models")
async def provider_models(name: str, mgr: ProviderManager = Depends(user_manager)):
    if name not in mgr.names():
        raise HTTPException(404, "Unknown provider")
    provider = mgr.get(name)
    if not provider.is_configured():
        raise HTTPException(409, f"{name} has no API key yet")
    try:
        models = await provider.list_models()
    except ProviderError as e:
        raise HTTPException(502, e.message) from e
    return [{"provider": m.provider, "model_id": m.model_id, "display_name": m.display_name,
             "context_window": m.context_window, "is_local": m.is_local} for m in models]
