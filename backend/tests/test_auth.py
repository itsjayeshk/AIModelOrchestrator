"""Accounts, sessions, CSRF, encrypted per-user API keys and per-user data isolation."""
import sqlite3

import httpx
import pytest

from app.core.config import get_settings
from app.db import session as dbs
from app.providers.manager import ProviderManager
from app.services import auth as authsvc
from app.services import keys as keysvc
from tests.fakes import CSRF, PASSWORD, FakeProvider, register, use_fake_providers

SECRET = "AIzaSyFAKEFAKEFAKEFAKEFAKE1234567890abcd"


@pytest.fixture
async def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    for k in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OLLAMA_ENABLED", "false")
    get_settings.cache_clear()
    dbs.reset_engine()
    authsvc.THROTTLE._fails.clear()
    from app.main import create_app
    app = create_app()
    async with app.router.lifespan_context(app):
        yield app, tmp_path
    get_settings.cache_clear()


def new_client(app, **kw):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", headers=CSRF, **kw)


async def test_register_login_logout_cycle(app_env):
    app, _ = app_env
    async with new_client(app) as c:
        assert (await c.get("/api/auth/me")).status_code == 401
        u = await register(c, "Me@Example.com")
        assert u["email"] == "me@example.com" and "password" not in str(u).lower()
        assert (await c.get("/api/auth/me")).json()["email"] == "me@example.com"
        assert (await c.post("/api/auth/logout")).status_code == 204
        assert (await c.get("/api/auth/me")).status_code == 401
        r = await c.post("/api/auth/login", json={"email": "ME@example.com", "password": PASSWORD})
        assert r.status_code == 200
        assert (await c.get("/api/auth/me")).status_code == 200


async def test_register_validation_and_duplicates(app_env):
    app, _ = app_env
    async with new_client(app) as c:
        assert (await c.post("/api/auth/register", json={"email": "nope", "password": PASSWORD})).status_code == 422
        assert (await c.post("/api/auth/register", json={"email": "a@b.co", "password": "short"})).status_code == 422
        await register(c, "dup@example.com")
        r = await c.post("/api/auth/register", json={"email": "DUP@example.com", "password": PASSWORD})
        assert r.status_code == 409


async def test_session_cookie_flags_and_password_hashing(app_env):
    app, tmp = app_env
    async with new_client(app) as c:
        r = await c.post("/api/auth/register", json={"email": "c@example.com", "password": PASSWORD})
        cookie = r.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=lax" in cookie and "aimo_session=" in cookie
        token = c.cookies.get("aimo_session")
    con = sqlite3.connect(tmp / "t.db")
    pw = con.execute("select password_hash from users").fetchone()[0]
    assert pw.startswith("scrypt$") and PASSWORD not in pw
    hashes = [r[0] for r in con.execute("select token_hash from auth_sessions")]
    assert token not in hashes and len(hashes[0]) == 64  # only a hash of the session token is stored


async def test_csrf_header_required_for_unsafe_requests(app_env):
    app, _ = app_env
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/api/auth/register", json={"email": "x@example.com", "password": PASSWORD})
        assert r.status_code == 403
        assert (await c.get("/api/auth/config")).status_code == 200  # safe methods need no header


async def test_login_is_throttled_after_repeated_failures(app_env):
    app, _ = app_env
    async with new_client(app) as c:
        await register(c, "t@example.com")
        await c.post("/api/auth/logout")
        for _ in range(5):
            assert (await c.post("/api/auth/login", json={"email": "t@example.com", "password": "wrong-password!"})).status_code == 401
        r = await c.post("/api/auth/login", json={"email": "t@example.com", "password": PASSWORD})
        assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


async def test_registration_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ALLOW_REGISTRATION", "false")
    get_settings.cache_clear()
    dbs.reset_engine()
    from app.main import create_app
    app = create_app()
    async with app.router.lifespan_context(app), new_client(app) as c:
        assert (await c.get("/api/auth/config")).json()["registration_open"] is False
        assert (await c.post("/api/auth/register", json={"email": "a@b.co", "password": PASSWORD})).status_code == 403
    get_settings.cache_clear()


@pytest.fixture
def valid_key(monkeypatch):
    async def ok(provider, key, settings=None):
        return keysvc.KeyCheck(True, "valid", "Key accepted by the provider")
    monkeypatch.setattr(keysvc, "validate_key", ok)


async def test_key_is_encrypted_at_rest_and_never_returned(app_env, valid_key):
    app, tmp = app_env
    async with new_client(app) as c:
        await register(c)
        r = await c.put("/api/keys/gemini", json={"api_key": SECRET})
        assert r.status_code == 200, r.text
        assert SECRET not in r.text
        rows = (await c.get("/api/keys")).json()
        g = next(x for x in rows if x["provider"] == "gemini")
        assert g["source"] == "user" and g["hint"] == "••••abcd" and SECRET not in str(rows)
        assert next(x for x in rows if x["provider"] == "groq")["source"] == "none"
        assert all(x["key_url"].startswith("https://") for x in rows if x["takes_key"])
    raw = b"".join(p.read_bytes() for p in tmp.rglob("t.db*"))
    assert SECRET.encode() not in raw
    stored = sqlite3.connect(tmp / "t.db").execute("select encrypted_key from user_provider_keys").fetchone()[0]
    assert SECRET not in stored
    keyfile = tmp / "data" / "secret.key"
    assert keyfile.exists() and (keyfile.stat().st_mode & 0o077) == 0  # owner-only permissions


async def test_invalid_key_is_rejected_and_not_stored(app_env, monkeypatch):
    app, _ = app_env

    async def bad(provider, key, settings=None):
        return keysvc.KeyCheck(False, "invalid", "rejected")
    monkeypatch.setattr(keysvc, "validate_key", bad)
    async with new_client(app) as c:
        await register(c)
        assert (await c.put("/api/keys/groq", json={"api_key": "gsk_" + "x" * 30})).status_code == 422
        assert (await c.put("/api/keys/groq", json={"api_key": "has space inside"})).status_code == 422
        assert (await c.put("/api/keys/ollama", json={"api_key": "x" * 20})).status_code == 404
        assert all(x["source"] != "user" for x in (await c.get("/api/keys")).json())


async def test_unreachable_provider_gives_502_not_a_false_invalid(app_env, monkeypatch):
    app, _ = app_env

    async def down(provider, key, settings=None):
        return keysvc.KeyCheck(False, "unreachable", "timeout")
    monkeypatch.setattr(keysvc, "validate_key", down)
    async with new_client(app) as c:
        await register(c)
        assert (await c.put("/api/keys/groq", json={"api_key": "gsk_" + "x" * 30})).status_code == 502


async def test_keys_and_data_are_isolated_between_users(app_env, valid_key, monkeypatch):
    app, _ = app_env
    async with new_client(app) as a, new_client(app) as b:
        await register(a, "a@example.com")
        await register(b, "b@example.com")
        assert (await a.put("/api/keys/gemini", json={"api_key": SECRET})).status_code == 200
        # B sees no key and no Gemini availability
        assert next(x for x in (await b.get("/api/keys")).json() if x["provider"] == "gemini")["source"] == "none"
        st = {p["provider"]: p for p in (await b.get("/api/providers")).json()}
        assert st["gemini"]["configured"] is False
        # conversations
        mgr = ProviderManager({"gemini": FakeProvider("gemini", {"g": "hi"})})
        use_fake_providers(app, monkeypatch, mgr, providers=("gemini",))
        r = await a.post("/api/chat/stream", json={"message": "hello", "strategy": "direct",
                                                   "direct_model": {"provider": "gemini", "model_id": "g"}})
        assert r.status_code == 200
        conv_id = next(ln for ln in r.text.splitlines() if "conversation_id" in ln).split('"conversation_id": "')[1].split('"')[0]
        assert len((await a.get("/api/conversations")).json()) == 1
        assert (await b.get("/api/conversations")).json() == []
        assert (await b.get(f"/api/conversations/{conv_id}")).status_code == 404
        assert (await b.delete(f"/api/conversations/{conv_id}")).status_code == 404
        # datasets
        up = await a.post("/api/datasets", json={"name": "t", "format": "jsonl", "content": '{"query":"q","answer":"x"}'})
        sha = up.json()["sha256"]
        assert len((await a.get("/api/datasets")).json()) == 1
        assert (await b.get("/api/datasets")).json() == []
        assert (await b.get(f"/api/datasets/{sha}")).status_code == 404
        # metrics only count own traces
        assert (await b.get("/api/metrics")).json()["total_requests"] == 0


async def test_models_are_filtered_to_the_users_providers(app_env, valid_key):
    app, _ = app_env
    async with new_client(app) as c:
        await register(c)
        assert (await c.get("/api/models")).json() == [] or all(
            m["provider"] == "ollama" for m in (await c.get("/api/models")).json())
        r = await c.put("/api/settings", json={"cheap_models": [{"provider": "groq", "model_id": "q"}],
                                               "strong_model": {"provider": "openrouter", "model_id": "big"}})
        assert r.status_code == 422 and "Add an API key" in r.text


async def test_removing_a_key_removes_access(app_env, valid_key):
    app, _ = app_env
    async with new_client(app) as c:
        await register(c)
        await c.put("/api/keys/gemini", json={"api_key": SECRET})
        assert (await c.delete("/api/keys/gemini")).status_code == 204
        assert (await c.delete("/api/keys/gemini")).status_code == 404
        assert next(x for x in (await c.get("/api/keys")).json() if x["provider"] == "gemini")["source"] == "none"


async def test_change_password_and_delete_account(app_env, valid_key):
    app, tmp = app_env
    async with new_client(app) as c:
        await register(c, "d@example.com")
        await c.put("/api/keys/gemini", json={"api_key": SECRET})
        bad = await c.post("/api/auth/password", json={"current_password": "nope-nope-nope", "new_password": "another long pass"})
        assert bad.status_code in (400, 401, 403)
        ok = await c.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "another long pass"})
        assert ok.status_code == 204
        r = await c.post("/api/auth/delete-account", json={"password": "another long pass"})
        assert r.status_code == 204
        assert (await c.get("/api/auth/me")).status_code == 401
    con = sqlite3.connect(tmp / "t.db")
    for t in ("users", "user_provider_keys", "auth_sessions"):
        assert con.execute(f"select count(*) from {t}").fetchone()[0] == 0


def test_secretbox_roundtrip_and_bad_key(tmp_path):
    from cryptography.fernet import Fernet

    from app.core.crypto import DecryptionError, SecretBox
    box = SecretBox(Fernet.generate_key().decode())
    tok = box.encrypt("hello")
    assert "hello" not in tok and box.decrypt(tok) == "hello"
    with pytest.raises(DecryptionError):
        SecretBox(Fernet.generate_key().decode()).decrypt(tok)


@pytest.mark.parametrize("given,expected", [
    ("postgres://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
    ("postgresql://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
    ("postgresql+asyncpg://u:p@h/db", "postgresql+asyncpg://u:p@h/db"),
    ("sqlite+aiosqlite:///x.db", "sqlite+aiosqlite:///x.db"),
])
def test_database_url_gets_the_async_driver(given, expected):
    from app.core.config import Settings
    assert Settings(database_url=given).database_url == expected
