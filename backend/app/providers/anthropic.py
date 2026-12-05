"""Anthropic (Claude) adapter for the Messages API, over plain HTTP. The base URL is fixed."""
import json
from collections.abc import AsyncIterator

import httpx

from app.providers._http import error_from_exception, error_from_status
from app.providers.base import (
    GenerateRequest,
    HealthStatus,
    Provider,
    ProviderModel,
    StreamChunk,
    Usage,
)

BASE_URL = "https://api.anthropic.com/v1"
API_VERSION = "2023-06-01"
DEFAULT_MAX_TOKENS = 4096  # the Messages API requires max_tokens


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, api_key: str | None, client: httpx.AsyncClient | None = None):
        self._key = api_key
        self._base = BASE_URL
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._key)

    def _headers(self) -> dict[str, str]:
        return {"x-api-key": self._key or "", "anthropic-version": API_VERSION, "content-type": "application/json"}

    def _payload(self, req: GenerateRequest, stream: bool) -> dict:
        if req.images:
            content: str | list[dict] = [
                {"type": "image", "source": {"type": "base64", "media_type": i.mime, "data": i.data}}
                for i in req.images
            ] + [{"type": "text", "text": req.prompt}]
        else:
            content = req.prompt
        body: dict = {"model": req.model, "max_tokens": req.max_output_tokens or DEFAULT_MAX_TOKENS,
                      "messages": [{"role": "user", "content": content}], "stream": stream}
        if req.system:
            body["system"] = req.system
        if req.temperature is not None:
            body["temperature"] = req.temperature
        return body

    def _http(self) -> httpx.AsyncClient:
        return self._client or httpx.AsyncClient(timeout=self.default_timeout)

    async def _generate_once(self, req: GenerateRequest) -> tuple[str, Usage]:
        client = self._http()
        try:
            resp = await client.post(f"{self._base}/messages", headers=self._headers(), json=self._payload(req, False))
        except httpx.HTTPError as e:
            raise error_from_exception(self.name, e) from e
        finally:
            if self._client is None:
                await client.aclose()
        if resp.status_code != 200:
            raise error_from_status(self.name, resp.status_code, resp.text)
        data = resp.json()
        try:
            text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        except (KeyError, TypeError) as e:
            raise error_from_status(self.name, 502, "malformed response") from e
        u = data.get("usage") or {}
        return text, Usage(u.get("input_tokens"), u.get("output_tokens"))

    async def stream(self, req: GenerateRequest) -> AsyncIterator[StreamChunk]:
        client = self._http()
        in_tok: int | None = None
        out_tok: int | None = None
        try:
            async with client.stream("POST", f"{self._base}/messages", headers=self._headers(),
                                     json=self._payload(req, True)) as resp:
                if resp.status_code != 200:
                    raise error_from_status(self.name, resp.status_code,
                                            (await resp.aread()).decode(errors="ignore"))
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        ev = json.loads(line[5:].strip())
                    except json.JSONDecodeError:
                        continue
                    kind = ev.get("type")
                    if kind == "message_start":
                        in_tok = ((ev.get("message") or {}).get("usage") or {}).get("input_tokens")
                    elif kind == "content_block_delta":
                        delta = ev.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield StreamChunk(text=delta["text"])
                    elif kind == "message_delta":
                        out_tok = (ev.get("usage") or {}).get("output_tokens")
        except httpx.HTTPError as e:
            raise error_from_exception(self.name, e) from e
        finally:
            if self._client is None:
                await client.aclose()
        yield StreamChunk(usage=Usage(in_tok, out_tok) if (in_tok is not None or out_tok is not None) else None,
                          done=True)

    async def list_models(self) -> list[ProviderModel]:
        client = self._http()
        try:
            resp = await client.get(f"{self._base}/models", headers=self._headers(), params={"limit": 100})
        except httpx.HTTPError as e:
            raise error_from_exception(self.name, e) from e
        finally:
            if self._client is None:
                await client.aclose()
        if resp.status_code != 200:
            raise error_from_status(self.name, resp.status_code, resp.text)
        return [ProviderModel(self.name, m["id"], m.get("display_name") or m["id"])
                for m in resp.json().get("data", []) if m.get("id")]

    async def health_check(self) -> HealthStatus:
        if not self.is_configured():
            return HealthStatus(self.name, False, None, "No API key added yet")
        try:
            await self.list_models()
        except Exception as e:  # noqa: BLE001
            return HealthStatus(self.name, True, False, getattr(e, "message", "unreachable"))
        return HealthStatus(self.name, True, True, "reachable")
