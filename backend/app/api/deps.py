"""Request dependencies: the signed-in user, and that user's providers."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.db.session import get_session
from app.providers.manager import ProviderManager
from app.services import keys as keysvc
from app.services.auth import user_for_token

COOKIE = "aimo_session"


async def current_user(request: Request, session: AsyncSession = Depends(get_session)) -> m.User:
    user = await user_for_token(session, request.cookies.get(COOKIE))
    if user is None:
        raise HTTPException(401, "Not signed in")
    return user


async def user_manager(user: m.User = Depends(current_user),
                       session: AsyncSession = Depends(get_session)) -> ProviderManager:
    return await keysvc.build_manager(session, user.id)
