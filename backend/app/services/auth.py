"""Passwords, sessions and login throttling."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**14, 8, 1
MIN_PASSWORD = 10
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _scrypt(password: str, salt: bytes, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32,
                          maxmem=64 * 1024 * 1024)


def hash_password_sync(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt)
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${b(salt)}${b(digest)}"


def verify_password_sync(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        expected = base64.b64decode(digest)
        got = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected)


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(hash_password_sync, password)


async def verify_password(password: str, stored: str) -> bool:
    return await asyncio.to_thread(verify_password_sync, password, stored)


_DUMMY = hash_password_sync("dummy-password-for-timing")


async def burn_verify(password: str) -> None:
    """Spend the same time as a real check so an unknown email is not detectable by timing."""
    await verify_password(password, _DUMMY)


def password_problem(password: str) -> str | None:
    if len(password) < MIN_PASSWORD:
        return f"Password must be at least {MIN_PASSWORD} characters"
    if len(password) > 200:
        return "Password is too long"
    return None


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_session(db: AsyncSession, user_id: str, days: int) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=days)
    db.add(m.AuthSession(token_hash=_hash_token(token), user_id=user_id, expires_at=expires))
    await db.execute(delete(m.AuthSession).where(m.AuthSession.expires_at < datetime.now(UTC)))
    await db.commit()
    return token, expires


async def user_for_token(db: AsyncSession, token: str | None) -> m.User | None:
    if not token:
        return None
    row = (await db.execute(
        select(m.AuthSession, m.User).join(m.User, m.User.id == m.AuthSession.user_id)
        .where(m.AuthSession.token_hash == _hash_token(token)))).first()
    if row is None:
        return None
    sess, user = row
    exp = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=UTC)
    if exp < datetime.now(UTC):
        await db.delete(sess)
        await db.commit()
        return None
    return user


async def end_session(db: AsyncSession, token: str | None) -> None:
    if token:
        await db.execute(delete(m.AuthSession).where(m.AuthSession.token_hash == _hash_token(token)))
        await db.commit()


async def end_all_sessions(db: AsyncSession, user_id: str, except_token: str | None = None) -> None:
    q = delete(m.AuthSession).where(m.AuthSession.user_id == user_id)
    if except_token:
        q = q.where(m.AuthSession.token_hash != _hash_token(except_token))
    await db.execute(q)
    await db.commit()


class LoginThrottle:
    """5 failed attempts per (client, email) in 15 minutes -> locked until the oldest ages out.
    In-process: single-instance only, like the API rate limiter."""

    def __init__(self, max_failures=5, window=900):
        self.max_failures, self.window = max_failures, window
        self._fails: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key):
        q, now = self._fails[key], time.monotonic()
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def retry_after(self, key: str) -> int:
        q = self._prune(key)
        if len(q) < self.max_failures:
            return 0
        return max(1, int(self.window - (time.monotonic() - q[0])))

    def fail(self, key: str) -> None:
        self._prune(key).append(time.monotonic())

    def clear(self, key: str) -> None:
        self._fails.pop(key, None)


THROTTLE = LoginThrottle()
