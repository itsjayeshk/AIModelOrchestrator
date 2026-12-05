"""A user's own provider API keys. Write-only: a key can be set, checked and removed, never read back."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.core.config import get_settings
from app.core.crypto import DecryptionError, get_secret_box
from app.core.timeutil import iso_utc
from app.db import models as m
from app.db.session import get_session
from app.providers.base import ProviderError
from app.services import config_store as cs
from app.services import keys as svc

router = APIRouter(tags=["keys"])


def _server_key(provider: str) -> bool:
    s = get_settings()
    env = {"gemini": s.gemini_api_key, "groq": s.groq_api_key, "openrouter": s.openrouter_api_key}.get(provider)
    return bool(s.server_keys_enabled and env)


@router.get("/keys")
async def list_keys(user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = await svc.key_rows(session, user.id)
    out = []
    for pid, info in svc.PROVIDER_INFO.items():
        row = rows.get(pid)
        takes_key = pid in svc.KEY_PROVIDERS
        if pid == "ollama" and not get_settings().ollama_enabled:
            continue
        out.append({
            "provider": pid, "label": info["label"], "key_url": info["key_url"], "note": info["note"],
            "takes_key": takes_key,
            "source": "user" if row else ("server" if _server_key(pid) else ("shared" if not takes_key else "none")),
            "hint": f"••••{row.key_hint}" if row else None,
            "status": row.status if row else None, "status_detail": row.status_detail if row else None,
            "checked_at": iso_utc(row.checked_at) if row and row.checked_at else None,
        })
    return out


class KeyBody(BaseModel):
    api_key: str = Field(min_length=1, max_length=600)


@router.put("/keys/{provider}")
async def put_key(provider: str, body: KeyBody, user: m.User = Depends(current_user),
                  session: AsyncSession = Depends(get_session)):
    if provider not in svc.KEY_PROVIDERS:
        raise HTTPException(404, "This provider does not take an API key")
    key = svc.clean_key(body.api_key)
    if (problem := svc.key_problem(key)):
        raise HTTPException(422, problem)
    check = await svc.validate_key(provider, key)
    if check.status == "invalid":
        raise HTTPException(422, f"{svc.PROVIDER_INFO[provider]['label']} rejected this key. "
                                 "Check that you copied all of it.")
    if check.status == "unreachable":
        raise HTTPException(502, f"Could not verify the key right now ({check.detail}). Try again in a moment.")
    await svc.save_key(session, user.id, provider, key, check)
    added = await _discover(session, user.id, provider)
    return {"provider": provider, "status": check.status, "hint": f"••••{key[-4:]}", "models_found": added}


async def _discover(session: AsyncSession, user_id: str, provider: str) -> int | None:
    mgr = await svc.build_manager(session, user_id)
    try:
        models = await mgr.get(provider).list_models()
    except ProviderError:
        return None
    await cs.upsert_models(session, user_id, provider, models)
    return len(models)


@router.post("/keys/{provider}/check")
async def check_key(provider: str, user: m.User = Depends(current_user),
                    session: AsyncSession = Depends(get_session)):
    rows = await svc.key_rows(session, user.id)
    row = rows.get(provider)
    if row is None:
        raise HTTPException(404, "No key stored for this provider")
    try:
        key = get_secret_box(get_settings()).decrypt(row.encrypted_key)
    except DecryptionError as e:
        raise HTTPException(409, "The stored key can no longer be decrypted. Add it again.") from e
    check = await svc.validate_key(provider, key)
    await svc.save_key(session, user.id, provider, key, check)
    return {"provider": provider, "status": check.status, "detail": check.detail}


@router.delete("/keys/{provider}", status_code=204)
async def remove_key(provider: str, user: m.User = Depends(current_user),
                     session: AsyncSession = Depends(get_session)):
    if not await svc.delete_key(session, user.id, provider):
        raise HTTPException(404, "No key stored for this provider")
    # The models found through this key stop being offered (they are filtered by which providers the
    # user can use); prices the user set are kept in case the key comes back.
