import httpx
import respx
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.fakes import CSRF


def client(monkeypatch, tmp_path):
    for k in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    get_settings.cache_clear()
    from app.db import session as dbs
    dbs.reset_engine()
    from app.main import create_app
    c = TestClient(create_app(), headers=CSRF)
    c.__enter__()
    r = c.post("/api/auth/register", json={"email": "a@example.com", "password": "correct horse battery"})
    assert r.status_code == 201, r.text
    return c


@respx.mock
def test_provider_status_shows_setup_state(monkeypatch, tmp_path):
    respx.get("http://localhost:11434/api/tags").mock(side_effect=httpx.ConnectError("x"))
    data = {p["provider"]: p for p in client(monkeypatch, tmp_path).get("/api/providers").json()}
    assert data["gemini"]["configured"] is False and "No API key added yet" in data["gemini"]["detail"]
    assert data["ollama"]["reachable"] is False


def test_unconfigured_models_endpoint_409(monkeypatch, tmp_path):
    c = client(monkeypatch, tmp_path)
    assert c.get("/api/providers/groq/models").status_code == 409
    assert c.get("/api/providers/nope/models").status_code == 404


def test_requires_sign_in(monkeypatch, tmp_path):
    c = client(monkeypatch, tmp_path)
    c.cookies.clear()
    assert c.get("/api/providers").status_code == 401
    assert c.get("/api/conversations").status_code == 401
