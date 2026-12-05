"""Groq adapter using the official groq SDK."""
from collections.abc import AsyncIterator

import groq as groq_sdk

from app.providers._http import openai_user_content
from app.providers.base import (
    CallStatus,
    GenerateRequest,
    HealthStatus,
    Provider,
    ProviderError,
    ProviderModel,
    StreamChunk,
    Usage,
)


def _map_error(e: Exception) -> ProviderError:
    if isinstance(e, groq_sdk.AuthenticationError | groq_sdk.PermissionDeniedError):
        return ProviderError(CallStatus.ERROR, "groq: authentication failed")
    if isinstance(e, groq_sdk.RateLimitError):
        return ProviderError(CallStatus.RATE_LIMITED, "groq: rate limited", retryable=True)
    if isinstance(e, groq_sdk.APITimeoutError):
        return ProviderError(CallStatus.TIMEOUT, "groq: request timed out", retryable=True)
    if isinstance(e, groq_sdk.APIConnectionError):
        return ProviderError(CallStatus.UNAVAILABLE, "groq: cannot connect", retryable=True)
    if isinstance(e, groq_sdk.InternalServerError):
        return ProviderError(CallStatus.ERROR, "groq: server error", retryable=True)
    if isinstance(e, groq_sdk.APIStatusError):
        return ProviderError(CallStatus.ERROR, f"groq: request rejected (HTTP {e.status_code})")
    return ProviderError(CallStatus.ERROR, f"groq: {type(e).__name__}")


class GroqProvider(Provider):
    name = "groq"

    def __init__(self, api_key: str | None, client: "groq_sdk.AsyncGroq | None" = None):
        self._key = api_key
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._key) or self._client is not None

    def _sdk(self) -> "groq_sdk.AsyncGroq":
        if self._client is None:
            # SDK-level retries off: retry policy is owned by Provider.generate.
            self._client = groq_sdk.AsyncGroq(api_key=self._key, max_retries=0)
        return self._client

    @staticmethod
    def _messages(req: GenerateRequest) -> list[dict]:
        msgs = []
        if req.system:
            msgs.append({"role": "system", "content": req.system})
        msgs.append({"role": "user", "content": openai_user_content(req.prompt, req.images)})
        return msgs

    @staticmethod
    def _kwargs(req: GenerateRequest) -> dict:
        kw: dict = {}
        if req.temperature is not None:
            kw["temperature"] = req.temperature
        if req.max_output_tokens:
            kw["max_completion_tokens"] = req.max_output_tokens
        return kw

    @staticmethod
    def _usage(u) -> Usage:
        if u is None:
            return Usage()
        return Usage(getattr(u, "prompt_tokens", None), getattr(u, "completion_tokens", None))

    async def _generate_once(self, req: GenerateRequest) -> tuple[str, Usage]:
        try:
            resp = await self._sdk().chat.completions.create(
                model=req.model, messages=self._messages(req), **self._kwargs(req))
        except Exception as e:
            raise _map_error(e) from e
        return resp.choices[0].message.content or "", self._usage(resp.usage)

    async def stream(self, req: GenerateRequest) -> AsyncIterator[StreamChunk]:
        usage: Usage | None = None
        try:
            s = await self._sdk().chat.completions.create(
                model=req.model, messages=self._messages(req), stream=True,
                stream_options={"include_usage": True}, **self._kwargs(req))
            async for chunk in s:
                if getattr(chunk, "usage", None):
                    usage = self._usage(chunk.usage)
                for ch in chunk.choices or []:
                    if ch.delta and ch.delta.content:
                        yield StreamChunk(text=ch.delta.content)
        except Exception as e:
            raise _map_error(e) from e
        yield StreamChunk(usage=usage, done=True)

    async def list_models(self) -> list[ProviderModel]:
        try:
            resp = await self._sdk().models.list()
        except Exception as e:
            raise _map_error(e) from e
        return [ProviderModel(self.name, m.id, m.id, getattr(m, "context_window", None))
                for m in resp.data]

    async def health_check(self) -> HealthStatus:
        if not self.is_configured():
            return HealthStatus(self.name, False, None, "GROQ_API_KEY not set")
        try:
            await self.list_models()
        except ProviderError as e:
            return HealthStatus(self.name, True, False, e.message)
        return HealthStatus(self.name, True, True, "reachable")
