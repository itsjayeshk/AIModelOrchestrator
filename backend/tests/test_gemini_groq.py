from types import SimpleNamespace as NS

import groq as groq_sdk
import httpx

from app.providers.base import CallStatus, GenerateRequest
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider


def req():
    return GenerateRequest(model="m", prompt="hi")


# ---- Gemini (fake SDK client) ----
class FakeGeminiModels:
    def __init__(self, resp=None, exc=None, chunks=None):
        self.resp, self.exc, self.chunks = resp, exc, chunks

    async def generate_content(self, **kw):
        if self.exc:
            raise self.exc
        return self.resp

    async def generate_content_stream(self, **kw):
        async def gen():
            for c in self.chunks:
                yield c
        return gen()


def gemini_client(**kw):
    return NS(aio=NS(models=FakeGeminiModels(**kw)))


async def test_gemini_generate_usage():
    resp = NS(text="hi", usage_metadata=NS(prompt_token_count=3, candidates_token_count=4))
    r = await GeminiProvider(None, client=gemini_client(resp=resp)).generate(req())
    assert r.ok and r.usage.total_tokens == 7


async def test_gemini_no_usage_metadata():
    r = await GeminiProvider(None, client=gemini_client(resp=NS(text="x", usage_metadata=None))).generate(req())
    assert r.ok and r.usage.input_tokens is None


async def test_gemini_missing_key():
    r = await GeminiProvider(None).generate(req())
    assert r.status == CallStatus.NOT_CONFIGURED


async def test_gemini_api_error_mapped():
    from google.genai import errors
    exc = errors.ClientError(401, {"error": {"message": "key AIzaSyFAKEFAKEFAKEFAKEFAKEFAKE"}})
    r = await GeminiProvider(None, client=gemini_client(exc=exc)).generate(req())
    assert r.status == CallStatus.ERROR and "AIza" not in r.error


async def test_gemini_stream():
    chunks = [NS(text="a", usage_metadata=None),
              NS(text="b", usage_metadata=NS(prompt_token_count=1, candidates_token_count=2))]
    out = [c async for c in GeminiProvider(None, client=gemini_client(chunks=chunks)).stream(req())]
    assert "".join(c.text for c in out) == "ab" and out[-1].usage.total_tokens == 3


# ---- Groq (fake SDK client) ----
class FakeGroqCompletions:
    def __init__(self, resp=None, exc=None, chunks=None):
        self.resp, self.exc, self.chunks = resp, exc, chunks

    async def create(self, **kw):
        if self.exc:
            raise self.exc
        if kw.get("stream"):
            async def gen():
                for c in self.chunks:
                    yield c
            return gen()
        return self.resp


def groq_client(**kw):
    return NS(chat=NS(completions=FakeGroqCompletions(**kw)))


async def test_groq_generate_usage():
    resp = NS(choices=[NS(message=NS(content="yo"))], usage=NS(prompt_tokens=2, completion_tokens=3))
    r = await GroqProvider(None, client=groq_client(resp=resp)).generate(req())
    assert r.ok and r.text == "yo" and r.usage.total_tokens == 5


async def test_groq_rate_limit_retries_then_fails():
    request = httpx.Request("POST", "https://api.groq.com/x")
    exc = groq_sdk.RateLimitError("rl", response=httpx.Response(429, request=request), body=None)
    p = GroqProvider(None, client=groq_client(exc=exc))
    p.backoff_base, p.max_retries = 0, 2
    r = await p.generate(req())
    assert r.status == CallStatus.RATE_LIMITED and r.retry_count == 2


async def test_groq_missing_key():
    assert (await GroqProvider(None).generate(req())).status == CallStatus.NOT_CONFIGURED


async def test_groq_stream():
    mk = lambda t, u=None: NS(choices=[NS(delta=NS(content=t))] if t else [], usage=u)
    chunks = [mk("x"), mk("y"), mk(None, NS(prompt_tokens=1, completion_tokens=1))]
    out = [c async for c in GroqProvider(None, client=groq_client(chunks=chunks)).stream(req())]
    assert "".join(c.text for c in out) == "xy" and out[-1].usage.total_tokens == 2
