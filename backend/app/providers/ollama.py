"""Ollama adapter for a locally running instance."""
import json
from collections.abc import AsyncIterator

import httpx

from app.providers._http import error_from_exception, error_from_status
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


class OllamaProvider(Provider):
    name = "ollama"
    default_timeout = 300.0  # local inference can be slow on CPU

    def __init__(self, base_url: str, client: httpx.AsyncClient | None = None):
        self._base = base_url.rstrip("/")
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._base)

    def _http(self) -> httpx.AsyncClient:
        return self._client or httpx.AsyncClient(timeout=self.default_timeout)

    def _payload(self, req: GenerateRequest, stream: bool) -> dict:
        body: dict = {"model": req.model, "prompt": req.prompt, "stream": stream}
        if req.system:
            body["system"] = req.system
        if req.images:
            body["images"] = [i.data for i in req.images]
        options = {}
        if req.temperature is not None:
            options["temperature"] = req.temperature
        if req.max_output_tokens:
            options["num_predict"] = req.max_output_tokens
        if options:
            body["options"] = options
        return body

    @staticmethod
    def _usage(data: dict) -> Usage:
        return Usage(data.get("prompt_eval_count"), data.get("eval_count"))

    async def _generate_once(self, req: GenerateRequest) -> tuple[str, Usage]:
        client = self._http()
        try:
            resp = await client.post(f"{self._base}/api/generate", json=self._payload(req, False))
        except httpx.HTTPError as e:
            raise self._unavailable(e) from e
        finally:
            if self._client is None:
                await client.aclose()
        if resp.status_code == 404:
            raise ProviderError(CallStatus.ERROR, f"ollama: model '{req.model}' is not installed")
        if resp.status_code != 200:
            raise error_from_status(self.name, resp.status_code, resp.text)
        data = resp.json()
        return data.get("response", ""), self._usage(data)

    def _unavailable(self, e: Exception) -> ProviderError:
        err = error_from_exception(self.name, e)
        if err.status == CallStatus.UNAVAILABLE:
            return ProviderError(
                CallStatus.UNAVAILABLE,
                f"Ollama is not reachable at {self._base}. Is it running (`ollama serve`)?",
            )
        return err

    async def stream(self, req: GenerateRequest) -> AsyncIterator[StreamChunk]:
        client = self._http()
        usage: Usage | None = None
        try:
            async with client.stream("POST", f"{self._base}/api/generate",
                                     json=self._payload(req, True)) as resp:
                if resp.status_code != 200:
                    raise error_from_status(self.name, resp.status_code,
                                            (await resp.aread()).decode(errors="ignore"))
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if data.get("response"):
                        yield StreamChunk(text=data["response"])
                    if data.get("done"):
                        usage = self._usage(data)
        except httpx.HTTPError as e:
            raise self._unavailable(e) from e
        finally:
            if self._client is None:
                await client.aclose()
        yield StreamChunk(usage=usage, done=True)

    async def list_models(self) -> list[ProviderModel]:
        client = self._http()
        try:
            resp = await client.get(f"{self._base}/api/tags")
        except httpx.HTTPError as e:
            raise self._unavailable(e) from e
        finally:
            if self._client is None:
                await client.aclose()
        if resp.status_code != 200:
            raise error_from_status(self.name, resp.status_code, resp.text)
        return [
            ProviderModel(self.name, m["name"], m["name"], None, is_local=True)
            for m in resp.json().get("models", [])
        ]

    async def health_check(self) -> HealthStatus:
        try:
            models = await self.list_models()
        except ProviderError as e:
            return HealthStatus(self.name, True, False, e.message)
        return HealthStatus(self.name, True, True, f"reachable, {len(models)} model(s) installed")
