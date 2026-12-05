"""One adapter for every provider that speaks the OpenAI chat-completions wire format
(OpenAI, Mistral, DeepSeek, xAI, Together). Each has a FIXED base URL chosen here, never by a user:
a user-supplied URL would let an account make the server call arbitrary internal addresses."""
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from app.providers._http import error_from_exception, error_from_status, openai_user_content
from app.providers.base import (
    GenerateRequest,
    HealthStatus,
    Provider,
    ProviderModel,
    StreamChunk,
    Usage,
)


@dataclass(frozen=True)
class CompatSpec:
    name: str
    label: str
    base_url: str
    max_tokens_field: str = "max_tokens"       # OpenAI's newer models need max_completion_tokens
    skip_model_words: tuple[str, ...] = ()     # ids containing these are not chat models


SPECS: dict[str, CompatSpec] = {s.name: s for s in (
    CompatSpec("openai", "OpenAI", "https://api.openai.com/v1", "max_completion_tokens",
               ("embedding", "whisper", "tts", "dall-e", "moderation", "davinci", "babbage", "transcribe",
                "realtime", "audio", "image", "search")),
    CompatSpec("mistral", "Mistral", "https://api.mistral.ai/v1", skip_model_words=("embed", "moderation", "ocr")),
    CompatSpec("deepseek", "DeepSeek", "https://api.deepseek.com/v1"),
    CompatSpec("xai", "xAI (Grok)", "https://api.x.ai/v1", skip_model_words=("image",)),
    CompatSpec("together", "Together AI", "https://api.together.xyz/v1",
               skip_model_words=("embed", "rerank", "flux", "stable-diffusion")),
)}


class OpenAICompatProvider(Provider):
    def __init__(self, spec: CompatSpec, api_key: str | None, client: httpx.AsyncClient | None = None):
        self.spec = spec
        self.name = spec.name
        self._key = api_key
        self._base = spec.base_url.rstrip("/")
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}

    def _payload(self, req: GenerateRequest, stream: bool) -> dict:
        messages = []
        if req.system:
            messages.append({"role": "system", "content": req.system})
        messages.append({"role": "user", "content": openai_user_content(req.prompt, req.images)})
        body: dict = {"model": req.model, "messages": messages, "stream": stream}
        if req.temperature is not None:
            body["temperature"] = req.temperature
        if req.max_output_tokens:
            body[self.spec.max_tokens_field] = req.max_output_tokens
        if stream:
            body["stream_options"] = {"include_usage": True}
        return body

    def _http(self) -> httpx.AsyncClient:
        return self._client or httpx.AsyncClient(timeout=self.default_timeout)

    @staticmethod
    def _usage(data: dict | None) -> Usage:
        u = (data or {}).get("usage") or {}
        return Usage(u.get("prompt_tokens"), u.get("completion_tokens"))

    async def _generate_once(self, req: GenerateRequest) -> tuple[str, Usage]:
        client = self._http()
        try:
            resp = await client.post(f"{self._base}/chat/completions", headers=self._headers(),
                                     json=self._payload(req, False))
        except httpx.HTTPError as e:
            raise error_from_exception(self.name, e) from e
        finally:
            if self._client is None:
                await client.aclose()
        if resp.status_code != 200:
            raise error_from_status(self.name, resp.status_code, resp.text)
        data = resp.json()
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise error_from_status(self.name, 502, "malformed response") from e
        return text, self._usage(data)

    async def stream(self, req: GenerateRequest) -> AsyncIterator[StreamChunk]:
        client = self._http()
        usage: Usage | None = None
        try:
            async with client.stream("POST", f"{self._base}/chat/completions", headers=self._headers(),
                                     json=self._payload(req, True)) as resp:
                if resp.status_code != 200:
                    raise error_from_status(self.name, resp.status_code,
                                            (await resp.aread()).decode(errors="ignore"))
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        data = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if data.get("usage"):
                        usage = self._usage(data)
                    for choice in data.get("choices", []):
                        delta = (choice.get("delta") or {}).get("content")
                        if delta:
                            yield StreamChunk(text=delta)
        except httpx.HTTPError as e:
            raise error_from_exception(self.name, e) from e
        finally:
            if self._client is None:
                await client.aclose()
        yield StreamChunk(usage=usage, done=True)

    async def list_models(self) -> list[ProviderModel]:
        client = self._http()
        try:
            resp = await client.get(f"{self._base}/models", headers=self._headers())
        except httpx.HTTPError as e:
            raise error_from_exception(self.name, e) from e
        finally:
            if self._client is None:
                await client.aclose()
        if resp.status_code != 200:
            raise error_from_status(self.name, resp.status_code, resp.text)
        body = resp.json()
        rows = body if isinstance(body, list) else body.get("data", [])  # Together returns a bare list
        out = []
        for m in rows:
            mid = m.get("id")
            if not mid or any(w in mid.lower() for w in self.spec.skip_model_words):
                continue
            if m.get("type") not in (None, "chat", "language"):  # Together marks non-chat models
                continue
            out.append(ProviderModel(self.name, mid, m.get("display_name") or mid,
                                     m.get("context_length") or m.get("context_window")))
        return out

    async def health_check(self) -> HealthStatus:
        if not self.is_configured():
            return HealthStatus(self.name, False, None, "No API key added yet")
        try:
            await self.list_models()
        except Exception as e:  # noqa: BLE001
            return HealthStatus(self.name, True, False, getattr(e, "message", "unreachable"))
        return HealthStatus(self.name, True, True, "reachable")
