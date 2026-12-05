"""Accounts: register, sign in/out, change password, delete account."""
from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import COOKIE, current_user
from app.core.config import get_settings
from app.core.timeutil import iso_utc
from app.db import models as m
from app.db.session import get_session
from app.experiments.datasets import user_data_dir
from app.services import auth as svc

router = APIRouter(tags=["auth"])


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


def _public(u: m.User) -> dict:
    return {"id": u.id, "email": u.email, "created_at": iso_utc(u.created_at)}


def _set_cookie(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(COOKIE, token, max_age=s.session_days * 86400, httponly=True,
                    secure=s.cookie_secure, samesite=s.cookie_samesite, path="/")


@router.get("/auth/config")
async def auth_config():
    return {"registration_open": get_settings().allow_registration}


@router.post("/auth/register", status_code=201)
async def register(body: Credentials, response: Response, session: AsyncSession = Depends(get_session)):
    if not get_settings().allow_registration:
        raise HTTPException(403, "Registration is closed on this server")
    email = svc.normalize_email(body.email)
    if not svc.EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address")
    if (problem := svc.password_problem(body.password)):
        raise HTTPException(422, problem)
    if (await session.execute(select(m.User.id).where(m.User.email == email))).first():
        raise HTTPException(409, "An account with this email already exists")
    user = m.User(email=email, password_hash=await svc.hash_password(body.password))
    session.add(user)
    await session.commit()
    token, _ = await svc.create_session(session, user.id, get_settings().session_days)
    _set_cookie(response, token)
    return _public(user)


@router.post("/auth/login")
async def login(body: Credentials, request: Request, response: Response,
                session: AsyncSession = Depends(get_session)):
    email = svc.normalize_email(body.email)
    key = f"{request.client.host if request.client else 'unknown'}|{email}"
    wait = svc.THROTTLE.retry_after(key)
    if wait:
        raise HTTPException(429, "Too many failed sign-in attempts. Try again later.",
                            headers={"Retry-After": str(wait)})
    user = (await session.execute(select(m.User).where(m.User.email == email))).scalar_one_or_none()
    ok = await svc.verify_password(body.password, user.password_hash) if user else \
        (await svc.burn_verify(body.password) or False)
    if not user or not ok:
        svc.THROTTLE.fail(key)
        raise HTTPException(401, "Invalid email or password")
    svc.THROTTLE.clear(key)
    token, _ = await svc.create_session(session, user.id, get_settings().session_days)
    _set_cookie(response, token)
    return _public(user)


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    await svc.end_session(session, request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")


@router.get("/auth/me")
async def me(user: m.User = Depends(current_user)):
    return _public(user)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


@router.post("/auth/password", status_code=204)
async def change_password(body: PasswordChange, request: Request, user: m.User = Depends(current_user),
                          session: AsyncSession = Depends(get_session)):
    if not await svc.verify_password(body.current_password, user.password_hash):
        raise HTTPException(403, "Current password is incorrect")
    if (problem := svc.password_problem(body.new_password)):
        raise HTTPException(422, problem)
    user.password_hash = await svc.hash_password(body.new_password)
    await session.commit()
    await svc.end_all_sessions(session, user.id, except_token=request.cookies.get(COOKIE))


class DeleteAccount(BaseModel):
    password: str = Field(max_length=200)


@router.post("/auth/delete-account", status_code=204)
async def delete_account(body: DeleteAccount, response: Response, user: m.User = Depends(current_user),
                         session: AsyncSession = Depends(get_session)):
    """Removes the account and everything it owns (chats, keys, settings, experiments, datasets)."""
    if not await svc.verify_password(body.password, user.password_hash):
        raise HTTPException(403, "Password is incorrect")
    uid = user.id
    await session.execute(delete(m.User).where(m.User.id == uid))  # DB-level cascade
    await session.commit()
    shutil.rmtree(user_data_dir(uid), ignore_errors=True)
    response.delete_cookie(COOKIE, path="/")
