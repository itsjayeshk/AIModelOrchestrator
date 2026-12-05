import httpx
import respx

from app.providers.base import CallStatus, GenerateRequest
from app.providers.ollama import OllamaProvider
from app.providers.openrouter import OpenRouterProvider

OR = "https://openrouter.ai/api/v1"
OL = "http://localhost:11434"


def req(model="m"):
    return GenerateRequest(model=model, prompt="hi")


@respx.mock
async def test_openrouter_generate_reports_usage():
    respx.post(f"{OR}/chat/completions").mock(return_value=httpx.Response(200, json={
        "choices": [{"message": {"content": "hello"}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 7}}))
    r = await OpenRouterProvider("k").generate(req())
    assert r.ok and r.text == "hello"
    assert (r.usage.input_tokens, r.usage.output_tokens, r.usage.total_tokens) == (5, 7, 12)
    assert r.latency_ms is not None


@respx.mock
async def test_openrouter_missing_usage_is_none_not_zero():
    respx.post(f"{OR}/chat/completions").mock(return_value=httpx.Response(200, json={
        "choices": [{"message": {"content": "x"}}]}))
    r = await OpenRouterProvider("k").generate(req())
    assert r.usage.input_tokens is None and r.usage.total_tokens is None


async def test_openrouter_missing_key_not_configured():
    r = await OpenRouterProvider(None).generate(req())
    assert r.status == CallStatus.NOT_CONFIGURED and r.text is None


@respx.mock
async def test_openrouter_retries_then_succeeds():
    route = respx.post(f"{OR}/chat/completions").mock(side_effect=[
        httpx.Response(429), httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})])
    p = OpenRouterProvider("k")
    p.backoff_base = 0
    r = await p.generate(req())
    assert r.ok and r.retry_count == 1 and route.call_count == 2


@respx.mock
async def test_openrouter_auth_error_not_retried_and_safe_message():
    route = respx.post(f"{OR}/chat/completions").mock(
        return_value=httpx.Response(401, text="bad key sk-or-SECRETSECRET123"))
    r = await OpenRouterProvider("k").generate(req())
    assert r.status == CallStatus.ERROR and route.call_count == 1
    assert "SECRET" not in (r.error or "")


@respx.mock
async def test_openrouter_stream_collects_text_and_usage():
    body = (
        'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"lo"}}]}\n\n'
        'data: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":2}}\n\n'
        "data: [DONE]\n\n")
    respx.post(f"{OR}/chat/completions").mock(return_value=httpx.Response(200, text=body))
    chunks = [c async for c in OpenRouterProvider("k").stream(req())]
    assert "".join(c.text for c in chunks) == "Hello"
    assert chunks[-1].done and chunks[-1].usage.total_tokens == 5


@respx.mock
async def test_openrouter_list_models():
    respx.get(f"{OR}/models").mock(return_value=httpx.Response(200, json={
        "data": [{"id": "a/b", "name": "AB", "context_length": 8000}]}))
    ms = await OpenRouterProvider("k").list_models()
    assert ms[0].model_id == "a/b" and ms[0].context_window == 8000


@respx.mock
async def test_ollama_generate_usage_from_eval_counts():
    respx.post(f"{OL}/api/generate").mock(return_value=httpx.Response(200, json={
        "response": "yo", "prompt_eval_count": 4, "eval_count": 6, "done": True}))
    r = await OllamaProvider(OL).generate(req())
    assert r.ok and r.usage.total_tokens == 10


@respx.mock
async def test_ollama_unavailable_is_clear():
    respx.post(f"{OL}/api/generate").mock(side_effect=httpx.ConnectError("refused"))
    r = await OllamaProvider(OL).generate(req())
    assert r.status == CallStatus.UNAVAILABLE and "ollama serve" in r.error


@respx.mock
async def test_ollama_health_when_down():
    respx.get(f"{OL}/api/tags").mock(side_effect=httpx.ConnectError("refused"))
    h = await OllamaProvider(OL).health_check()
    assert h.reachable is False and "not reachable" in h.detail


@respx.mock
async def test_ollama_lists_local_models():
    respx.get(f"{OL}/api/tags").mock(return_value=httpx.Response(200, json={
        "models": [{"name": "llama3.2:3b"}]}))
    ms = await OllamaProvider(OL).list_models()
    assert ms[0].is_local and ms[0].model_id == "llama3.2:3b"


@respx.mock
async def test_ollama_model_not_installed():
    respx.post(f"{OL}/api/generate").mock(return_value=httpx.Response(404, json={"error": "nope"}))
    r = await OllamaProvider(OL).generate(req("ghost"))
    assert r.status == CallStatus.ERROR and "not installed" in r.error


@respx.mock
async def test_ollama_stream():
    lines = ('{"response":"a","done":false}\n{"response":"b","done":false}\n'
             '{"response":"","done":true,"prompt_eval_count":1,"eval_count":2}\n')
    respx.post(f"{OL}/api/generate").mock(return_value=httpx.Response(200, text=lines))
    chunks = [c async for c in OllamaProvider(OL).stream(req())]
    assert "".join(c.text for c in chunks) == "ab" and chunks[-1].usage.total_tokens == 3
