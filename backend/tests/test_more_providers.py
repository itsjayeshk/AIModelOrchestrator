"""OpenAI-compatible providers, Anthropic, and image payloads. All HTTP is mocked: none of these has been
called live."""
import json

import httpx
import pytest
import respx

from app.core.config import get_settings
from app.providers.anthropic import AnthropicProvider
from app.providers.base import CallStatus, GenerateRequest, ImageInput
from app.providers.manager import ProviderManager
from app.providers.openai_compat import SPECS, OpenAICompatProvider

IMG = ImageInput("image/png", "QUJD")


def body_of(route) -> dict:
    return json.loads(route.calls.last.request.content)


@pytest.mark.parametrize("name", list(SPECS))
@respx.mock
async def test_compat_generate_headers_and_usage(name):
    spec = SPECS[name]
    route = respx.post(f"{spec.base_url}/chat/completions").mock(return_value=httpx.Response(200, json={
        "choices": [{"message": {"content": "hi"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 4}}))
    r = await OpenAICompatProvider(spec, "key-123456").generate(GenerateRequest(model="m", prompt="p", max_output_tokens=50))
    assert r.ok and r.text == "hi" and (r.usage.input_tokens, r.usage.output_tokens) == (3, 4)
    assert route.calls.last.request.headers["authorization"] == "Bearer key-123456"
    assert spec.max_tokens_field in body_of(route)


def test_openai_uses_max_completion_tokens_others_max_tokens():
    assert SPECS["openai"].max_tokens_field == "max_completion_tokens"
    assert SPECS["mistral"].max_tokens_field == "max_tokens"


@respx.mock
async def test_compat_sends_images_as_data_urls():
    spec = SPECS["openai"]
    route = respx.post(f"{spec.base_url}/chat/completions").mock(return_value=httpx.Response(
        200, json={"choices": [{"message": {"content": "ok"}}]}))
    await OpenAICompatProvider(spec, "k").generate(GenerateRequest(model="m", prompt="what is this", images=[IMG]))
    content = body_of(route)["messages"][-1]["content"]
    assert content[0] == {"type": "text", "text": "what is this"}
    assert content[1]["image_url"]["url"] == "data:image/png;base64,QUJD"


@respx.mock
async def test_compat_lists_chat_models_only_and_handles_bare_list():
    respx.get(f"{SPECS['openai'].base_url}/models").mock(return_value=httpx.Response(200, json={"data": [
        {"id": "gpt-x"}, {"id": "text-embedding-3-small"}, {"id": "whisper-1"}]}))
    assert [m.model_id for m in await OpenAICompatProvider(SPECS["openai"], "k").list_models()] == ["gpt-x"]
    respx.get(f"{SPECS['together'].base_url}/models").mock(return_value=httpx.Response(200, json=[
        {"id": "meta/llama", "type": "chat"}, {"id": "bge-large", "type": "embedding"}]))
    assert [m.model_id for m in await OpenAICompatProvider(SPECS["together"], "k").list_models()] == ["meta/llama"]


@respx.mock
async def test_compat_auth_error_hides_secret_and_not_retried():
    spec = SPECS["deepseek"]
    route = respx.post(f"{spec.base_url}/chat/completions").mock(return_value=httpx.Response(401, text="bad sk-SECRETSECRET99"))
    r = await OpenAICompatProvider(spec, "k").generate(GenerateRequest(model="m", prompt="p"))
    assert r.status == CallStatus.ERROR and route.call_count == 1 and "SECRET" not in (r.error or "")


@respx.mock
async def test_compat_stream_collects_text_and_usage():
    spec = SPECS["mistral"]
    sse = ('data: {"choices":[{"delta":{"content":"he"}}]}\n\ndata: {"choices":[{"delta":{"content":"y"}}]}\n\n'
           'data: {"choices":[],"usage":{"prompt_tokens":2,"completion_tokens":2}}\n\ndata: [DONE]\n\n')
    respx.post(f"{spec.base_url}/chat/completions").mock(return_value=httpx.Response(200, text=sse))
    chunks = [c async for c in OpenAICompatProvider(spec, "k").stream(GenerateRequest(model="m", prompt="p"))]
    assert "".join(c.text for c in chunks) == "hey" and chunks[-1].usage.output_tokens == 2


AN = "https://api.anthropic.com/v1"


@respx.mock
async def test_anthropic_generate_payload_headers_usage():
    route = respx.post(f"{AN}/messages").mock(return_value=httpx.Response(200, json={
        "content": [{"type": "text", "text": "Hel"}, {"type": "text", "text": "lo"}],
        "usage": {"input_tokens": 9, "output_tokens": 2}}))
    r = await AnthropicProvider("ant-key-123").generate(GenerateRequest(model="c", prompt="p", system="be brief"))
    assert r.ok and r.text == "Hello" and (r.usage.input_tokens, r.usage.output_tokens) == (9, 2)
    h = route.calls.last.request.headers
    assert h["x-api-key"] == "ant-key-123" and h["anthropic-version"] == "2023-06-01"
    b = body_of(route)
    assert b["max_tokens"] == 4096 and b["system"] == "be brief" and b["messages"][0]["content"] == "p"


@respx.mock
async def test_anthropic_images_use_base64_blocks():
    route = respx.post(f"{AN}/messages").mock(return_value=httpx.Response(200, json={"content": [{"type": "text", "text": "x"}]}))
    await AnthropicProvider("k").generate(GenerateRequest(model="c", prompt="look", images=[IMG], max_output_tokens=10))
    blocks = body_of(route)["messages"][0]["content"]
    assert blocks[0] == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}
    assert blocks[1] == {"type": "text", "text": "look"} and body_of(route)["max_tokens"] == 10


@respx.mock
async def test_anthropic_stream_and_models():
    sse = ('data: {"type":"message_start","message":{"usage":{"input_tokens":7}}}\n\n'
           'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hi"}}\n\n'
           'data: {"type":"message_delta","usage":{"output_tokens":3}}\n\n')
    respx.post(f"{AN}/messages").mock(return_value=httpx.Response(200, text=sse))
    chunks = [c async for c in AnthropicProvider("k").stream(GenerateRequest(model="c", prompt="p"))]
    assert "".join(c.text for c in chunks) == "Hi" and (chunks[-1].usage.input_tokens, chunks[-1].usage.output_tokens) == (7, 3)
    respx.get(f"{AN}/models").mock(return_value=httpx.Response(200, json={"data": [{"id": "claude-x", "display_name": "Claude X"}]}))
    ms = await AnthropicProvider("k").list_models()
    assert ms[0].model_id == "claude-x" and ms[0].display_name == "Claude X"


async def test_manager_has_all_providers_and_no_user_urls():
    mgr = ProviderManager.for_keys(get_settings(), {"openai": "sk-test-key-1", "anthropic": "ant-test-key"})
    assert {"gemini", "groq", "openrouter", "openai", "anthropic", "mistral", "deepseek", "xai", "together"} <= set(mgr.names())
    assert mgr.get("openai").is_configured() and not mgr.get("mistral").is_configured()


# ---- image payloads of the older adapters (HTTP mocked; payload shape only, never sent to a live API) ----
def test_openrouter_groq_ollama_payloads_carry_images():
    from app.providers.ollama import OllamaProvider
    from app.providers.openrouter import OpenRouterProvider
    req = GenerateRequest(model="m", prompt="what is this", images=[IMG])
    content = OpenRouterProvider("k")._payload(req, False)["messages"][-1]["content"]
    assert content[1]["image_url"]["url"] == "data:image/png;base64,QUJD"
    assert OllamaProvider("http://x")._payload(req, False)["images"] == ["QUJD"]
    plain = GenerateRequest(model="m", prompt="hello")
    assert "images" not in OllamaProvider("http://x")._payload(plain, False)
    assert OpenRouterProvider("k")._payload(plain, False)["messages"][-1]["content"] == "hello"


def test_gemini_contents_include_image_part():
    from app.providers.gemini import GeminiProvider
    p = GeminiProvider("k")
    parts = p._contents(GenerateRequest(model="m", prompt="hi", images=[ImageInput("image/png", "QUJD")]))
    assert len(parts) == 2
    assert p._contents(GenerateRequest(model="m", prompt="hi")) == "hi"


async def test_groq_sends_image_content_through_its_sdk():
    from types import SimpleNamespace

    from app.providers.groq import GroqProvider
    seen = {}

    async def create(**kw):
        seen.update(kw)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))], usage=None)

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    r = await GroqProvider("k", client=client).generate(GenerateRequest(model="m", prompt="look", images=[IMG]))
    assert r.ok and seen["messages"][-1]["content"][1]["image_url"]["url"] == "data:image/png;base64,QUJD"
