"""API integration tests: real FastAPI app + SQLite + scripted fake providers (no network)."""
import json
from datetime import date

import httpx
import pytest

from app.core.config import get_settings
from app.db import session as dbs
from app.providers.manager import ProviderManager
from tests.fakes import CSRF, FakeProvider, boom, register, use_fake_providers


def parse_sse(text: str):
    events = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        ev = lines[0].removeprefix("event: ")
        events.append((ev, json.loads(lines[1].removeprefix("data: "))))
    return events


@pytest.fixture
async def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "1000")
    for k in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    get_settings.cache_clear()
    dbs.reset_engine()
    from app.main import create_app
    app = create_app()
    answers = {
        "gemini": {"g1": "Paris", "g2": "Paris"},
        "groq": {"q1": "Lyon", "q2": "Paris"},
        "openrouter": {"big": "Paris", "bad": boom("down")},
    }
    providers = {n: FakeProvider(n, a) for n, a in answers.items()}
    mgr = ProviderManager(providers)
    use_fake_providers(app, monkeypatch, mgr)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t", headers=CSRF) as c:
            await register(c)
            c.providers = providers
            yield c
    get_settings.cache_clear()


async def chat(c, **body):
    r = await c.post("/api/chat/stream", json=body)
    assert r.status_code == 200, r.text
    return parse_sse(r.text)


async def put_settings(c, **kw):
    base = {"cheap_models": [{"provider": "gemini", "model_id": "g1"}, {"provider": "groq", "model_id": "q1"}],
            "strong_model": {"provider": "openrouter", "model_id": "big"}}
    base.update(kw)
    r = await c.put("/api/settings", json=base)
    assert r.status_code == 200, r.text


async def test_direct_streams_deltas_and_persists(env):
    ev = await chat(env, message="Capital of France?", strategy="direct",
                    direct_model={"provider": "gemini", "model_id": "g1"})
    kinds = [e for e, _ in ev]
    assert kinds[0] == "meta" and kinds[-1] == "final" and "delta" in kinds and "trace" in kinds
    assert "".join(d["text"] for e, d in ev if e == "delta") == "Paris"
    final = ev[-1][1]
    ex = final["message"]["execution"]
    assert ex["strategy"] == "direct" and ex["model_call_count"] == 1 and ex["escalated"] is False
    assert ex["tokens"] == {"input": 10, "output": 5, "complete": True}
    assert ex["cost"]["kind"] == "unavailable"  # no price configured -> not invented
    conv = (await env.get(f"/api/conversations/{final['conversation_id']}")).json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert conv["messages"][1]["execution"]["trace_id"] == ex["trace_id"]
    assert (await env.get(f"/api/traces/{ex['trace_id']}")).json()["calls"][0]["model"] == "g1"


async def test_unanimous_escalation_end_to_end(env):
    await put_settings(env)
    ev = await chat(env, message="Capital of France?", strategy="unanimous_deo")
    ex = ev[-1][1]["message"]["execution"]
    assert ev[-1][0] == "final" and ex["escalated"] and ex["agreement"]["agreed"] is False
    assert ex["model_call_count"] == 3 and set(ex["providers"]) == {"gemini", "groq", "openrouter"}
    assert ev[-1][1]["message"]["content"] == "Paris" and ex["final_source"] == "openrouter:big"
    kinds = [e["kind"] for e in ex["events"]]
    assert kinds.index("agreement_evaluated") < kinds.index("escalation_started")
    assert not any(e == "delta" for e, _ in ev)  # orchestrated strategies don't fake token streaming
    assert ex["latency_ms"] is not None


async def test_price_makes_cost_estimated_and_labelled(env):
    await put_settings(env)
    await env.post("/api/models/refresh")  # fake providers list nothing; price endpoint upserts
    for prov, mid in (("gemini", "g1"), ("groq", "q1"), ("openrouter", "big")):
        r = await env.put(f"/api/models/{prov}/{mid}/price", json={"price": {
            "input_per_mtok": 1.0, "output_per_mtok": 2.0, "source": "https://example.test/p",
            "verified_on": date(2026, 1, 1).isoformat()}})
        assert r.status_code == 200
    ex = (await chat(env, message="q", strategy="unanimous_deo"))[-1][1]["message"]["execution"]
    assert ex["cost"]["kind"] == "estimated"
    assert ex["cost"]["amount"] == pytest.approx(3 * (10 + 10) / 1e6)
    assert ex["calls"][0]["cost"]["kind"] == "estimated"


async def test_price_requires_source(env):
    r = await env.put("/api/models/gemini/g1/price", json={"price": {
        "input_per_mtok": 1, "output_per_mtok": 1, "source": "", "verified_on": "2026-01-01"}})
    assert r.status_code == 422


async def test_provider_failure_is_visible_in_execution_details(env):
    await put_settings(env, strong_model={"provider": "openrouter", "model_id": "bad"})
    ex = (await chat(env, message="q", strategy="unanimous_deo"))[-1][1]["message"]["execution"]
    assert ex["escalated"] and any("Strong model failed" in w for w in ex["warnings"])
    bad = [c for c in ex["calls"] if c["status"] != "success"]
    assert bad and bad[0]["error"] and bad[0]["input_tokens"] is None


async def test_configuration_errors_are_clear(env):
    await put_settings(env, cheap_models=[{"provider": "gemini", "model_id": "g1"}])
    ev = await chat(env, message="q", strategy="unanimous_deo")
    assert ev[-1][0] == "error" and "at least 2" in ev[-1][1]["message"]
    r = await env.post("/api/chat/stream", json={"message": "q", "strategy": "nope"})
    assert r.status_code == 422
    r = await env.post("/api/chat/stream", json={"message": ""})
    assert r.status_code == 422


async def test_total_failure_stored_as_error_message(env):
    ev = await chat(env, message="q", strategy="direct", direct_model={"provider": "openrouter", "model_id": "bad"})
    msg = ev[-1][1]["message"]
    assert msg["is_error"] and "Request failed" in msg["content"] and msg["execution"]["error"]


async def test_followup_includes_history_in_prompt(env):
    first = await chat(env, message="Remember: blue", strategy="direct",
                       direct_model={"provider": "gemini", "model_id": "g1"})
    cid = first[0][1]["conversation_id"]
    seen = []
    orig = env.providers["gemini"]._generate_once
    async def spy(req):
        seen.append(req.prompt)
        return await orig(req)
    env.providers["gemini"]._generate_once = spy
    env.providers["gemini"].stream = None  # force non-stream path irrelevant; direct streams, so spy via stream
    # direct uses stream(); patch it to capture the prompt instead
    async def stream_spy(req):
        seen.append(req.prompt)
        from app.providers.base import StreamChunk, Usage
        yield StreamChunk(text="ok")
        yield StreamChunk(usage=Usage(1, 1), done=True)
    env.providers["gemini"].stream = stream_spy
    await chat(env, message="What colour?", conversation_id=cid, strategy="direct",
               direct_model={"provider": "gemini", "model_id": "g1"})
    assert "Remember: blue" in seen[-1] and "What colour?" in seen[-1]


async def test_regenerate_truncation_and_rename_delete_search(env):
    ev = await chat(env, message="hello unique-token", strategy="direct",
                    direct_model={"provider": "gemini", "model_id": "g1"})
    cid = ev[0][1]["conversation_id"]
    umsg = ev[0][1]["user_message_id"]
    assert (await env.get("/api/conversations", params={"q": "unique-token"})).json()[0]["id"] == cid
    assert (await env.get("/api/conversations", params={"q": "zzzz-none"})).json() == []
    assert (await env.patch(f"/api/conversations/{cid}", json={"title": "T"})).json()["title"] == "T"
    assert (await env.delete(f"/api/conversations/{cid}/messages/from/{umsg}")).status_code == 204
    assert (await env.get(f"/api/conversations/{cid}")).json()["messages"] == []
    assert (await env.delete(f"/api/conversations/{cid}")).status_code == 204
    assert (await env.get(f"/api/conversations/{cid}")).status_code == 404


async def test_metrics_come_from_stored_records(env):
    await put_settings(env)
    m0 = (await env.get("/api/metrics")).json()
    assert m0["total_requests"] == 0 and m0["escalation_rate"] is None and m0["agreement_rate"] is None
    await chat(env, message="a", strategy="unanimous_deo")                      # escalates
    await chat(env, message="b", strategy="direct", direct_model={"provider": "gemini", "model_id": "g1"})
    m1 = (await env.get("/api/metrics")).json()
    assert m1["total_requests"] == 2 and m1["total_model_calls"] == 4
    assert m1["escalation_rate"] == 0.5 and m1["agreement_rate"] == 0.0 and m1["agreement_judged_requests"] == 1
    assert m1["provider_error_rate"] == 0.0
    assert {p["provider"] for p in m1["by_provider"]} == {"gemini", "groq", "openrouter"}


async def test_settings_validation(env):
    r = await env.put("/api/settings", json={"cheap_models": [{"provider": "nope", "model_id": "x"}]})
    assert r.status_code == 422
    r = await env.put("/api/settings", json={"default_strategy": "nope"})
    assert r.status_code == 422


async def test_rate_limit_returns_429(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/r.db")
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    get_settings.cache_clear()
    dbs.reset_engine()
    from app.main import create_app
    app = create_app()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            codes = [(await c.get("/api/strategies")).status_code for _ in range(5)]
    assert codes[:3] == [200] * 3 and codes[3] == 429
    get_settings.cache_clear()


async def test_no_secrets_in_responses(env, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTESTTESTTESTTESTTESTTEST")
    get_settings.cache_clear()
    body = (await env.get("/api/settings")).text + (await env.get("/api/models")).text
    assert "AIza" not in body


async def test_timestamps_are_explicit_utc(env):
    ev = await chat(env, message="hi", strategy="direct", direct_model={"provider": "gemini", "model_id": "g1"})
    cid = ev[-1][1]["conversation_id"]
    conv = (await env.get(f"/api/conversations/{cid}")).json()
    stamps = [conv["created_at"], conv["updated_at"], *[m["created_at"] for m in conv["messages"]],
              *[e["at"] for e in conv["messages"][1]["execution"]["events"]], ev[-1][1]["message"]["created_at"]]
    assert all(s.endswith("+00:00") for s in stamps), stamps


async def test_auto_router_via_api_records_routing_and_ignores_history(env):
    await put_settings(env, routing_rules={"code": {"provider": "groq", "model_id": "q2"}})
    ev = await chat(env, message="What is the capital of France?", strategy="auto_router")
    final = ev[-1][1]
    ex = final["message"]["execution"]
    assert ex["strategy"] == "auto_router" and ex["model_call_count"] == 1
    assert ex["final_source"] == "gemini:g1" and ex["escalated"] is False
    routing = next(e for e in ex["events"] if e["kind"] == "routing_decision")
    assert routing["detail"]["category"] == "factual" and routing["detail"]["signals"]
    assert "delta" not in [e for e, _ in ev]  # router does not stream tokens
    # second turn: history is part of the prompt, but the decision uses only the new message
    ev2 = await chat(env, message="Write a python function", conversation_id=final["conversation_id"],
                     strategy="auto_router")
    ex2 = ev2[-1][1]["message"]["execution"]
    assert ex2["final_source"] == "groq:q2"


async def test_settings_reject_bad_routing_rules(env):
    r = await env.put("/api/settings", json={"routing_rules": {"nonsense": {"provider": "gemini", "model_id": "g1"}}})
    assert r.status_code == 422 and "nonsense" in r.text
    r = await env.put("/api/settings", json={"routing_rules": {"code": {"provider": "nope", "model_id": "x"}}})
    assert r.status_code == 422
    cats = (await env.get("/api/routing/categories")).json()
    assert {c["id"] for c in cats} >= {"code", "math", "general"}


async def test_auto_router_without_models_is_a_clear_422_or_error_event(env):
    r = await env.post("/api/chat/stream", json={"message": "hi", "strategy": "auto_router"})
    assert r.status_code in (200, 422)
    assert "needs at least one" in r.text


async def test_max_output_tokens_default_and_forwarded(env):
    s = (await env.get("/api/settings")).json()
    assert s["max_output_tokens"] == 2048
    r = await env.put("/api/settings", json={"max_output_tokens": 300})
    assert r.status_code == 200 and r.json()["max_output_tokens"] == 300
    assert (await env.put("/api/settings", json={"max_output_tokens": 0})).status_code == 422


async def test_audit_gated_persists_observations_and_reports_them(env):
    await put_settings(env, default_strategy="audit_gated_deo",
                       cheap_models=[{"provider": "gemini", "model_id": "g1"}, {"provider": "groq", "model_id": "q2"}])
    ev = await chat(env, message="Capital of France?", strategy="audit_gated_deo")
    ex = ev[-1][1]["message"]["execution"]
    assert ex["strategy"] == "audit_gated_deo" and ex["escalated"] is True   # cold start: nothing trusted yet
    stats = (await env.get("/api/audit")).json()
    assert stats["patterns"] and stats["patterns"][0]["n"] == 1 and stats["patterns"][0]["trusted"] is False
    again = (await env.get("/api/tier-health")).json()["warnings"]
    assert any(w["code"] == "agree_but_wrong" for w in again)
