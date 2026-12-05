"""Google Gemini adapter using the official google-genai SDK."""
from collections.abc import AsyncIterator

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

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
    if isinstance(e, genai_errors.APIError):
        code = getattr(e, "code", None) or 0
        if code in (401, 403):
            return ProviderError(CallStatus.ERROR, f"gemini: authentication failed (HTTP {code})")
        if code == 429:
            return ProviderError(CallStatus.RATE_LIMITED, "gemini: rate limited", retryable=True)
        if code >= 500:
            return ProviderError(CallStatus.ERROR, f"gemini: server error (HTTP {code})", retryable=True)
        return ProviderError(CallStatus.ERROR, f"gemini: request rejected (HTTP {code})")
    return ProviderError(CallStatus.ERROR, f"gemini: {type(e).__name__}")


class GeminiProvider(Provider):
    name = "gemini"

    def __init__(self, api_key: str | None, client: "genai.Client | None" = None):
        self._key = api_key
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._key) or self._client is not None

    def _sdk(self) -> "genai.Client":
        if self._client is None:
            self._client = genai.Client(api_key=self._key)
        return self._client

    @staticmethod
    def _config(req: GenerateRequest) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=req.system,
            temperature=req.temperature,
            max_output_tokens=req.max_output_tokens,
        )

    @staticmethod
    def _contents(req: GenerateRequest):
        if not req.images:
            return req.prompt
        import base64
        parts = [types.Part.from_bytes(data=base64.b64decode(i.data), mime_type=i.mime) for i in req.images]
        return [*parts, req.prompt]

    @staticmethod
    def _usage(meta) -> Usage:
        if meta is None:
            return Usage()
        return Usage(meta.prompt_token_count, meta.candidates_token_count)

    async def _generate_once(self, req: GenerateRequest) -> tuple[str, Usage]:
        try:
            resp = await self._sdk().aio.models.generate_content(
                model=req.model, contents=self._contents(req), config=self._config(req))
        except Exception as e:
            raise _map_error(e) from e
        return resp.text or "", self._usage(resp.usage_metadata)

    async def stream(self, req: GenerateRequest) -> AsyncIterator[StreamChunk]:
        usage: Usage | None = None
        try:
            agen = await self._sdk().aio.models.generate_content_stream(
                model=req.model, contents=self._contents(req), config=self._config(req))
            async for chunk in agen:
                if chunk.usage_metadata:
                    usage = self._usage(chunk.usage_metadata)
                if chunk.text:
                    yield StreamChunk(text=chunk.text)
        except Exception as e:
            raise _map_error(e) from e
        yield StreamChunk(usage=usage, done=True)

    async def list_models(self) -> list[ProviderModel]:
        out: list[ProviderModel] = []
        try:
            pager = await self._sdk().aio.models.list()
            async for m in pager:
                actions = getattr(m, "supported_actions", None) or []
                if "generateContent" not in actions:
                    continue
                mid = (m.name or "").removeprefix("models/")
                out.append(ProviderModel(self.name, mid, m.display_name or mid, m.input_token_limit))
        except Exception as e:
            raise _map_error(e) from e
        return out

    async def health_check(self) -> HealthStatus:
        if not self.is_configured():
            return HealthStatus(self.name, False, None, "GEMINI_API_KEY not set")
        try:
            await self.list_models()
        except ProviderError as e:
            return HealthStatus(self.name, True, False, e.message)
        return HealthStatus(self.name, True, True, "reachable")
