"""Common provider abstraction. Orchestration depends only on this module."""
from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from enum import Enum


class CallStatus(str, Enum):
    SUCCESS = "success"
    ERROR = "error"
    TIMEOUT = "timeout"
    NOT_CONFIGURED = "not_configured"
    UNAVAILABLE = "unavailable"
    RATE_LIMITED = "rate_limited"


class ProviderError(Exception):
    """Provider failure with a user-safe message (never contains secrets)."""

    def __init__(self, status: CallStatus, message: str, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.message = message
        self.retryable = retryable


class ProviderNotConfigured(ProviderError):
    def __init__(self, provider: str, hint: str):
        super().__init__(CallStatus.NOT_CONFIGURED, f"{provider} is not configured: {hint}")


@dataclass(frozen=True)
class Usage:
    """Provider-reported token usage. None means the provider did not report it."""

    input_tokens: int | None = None
    output_tokens: int | None = None

    @property
    def total_tokens(self) -> int | None:
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class ImageInput:
    """An image sent with the prompt. `data` is standard base64 (no data: prefix)."""

    mime: str
    data: str

    @property
    def data_url(self) -> str:
        return f"data:{self.mime};base64,{self.data}"


@dataclass
class GenerateRequest:
    model: str
    prompt: str
    system: str | None = None
    temperature: float | None = None
    max_output_tokens: int | None = None
    timeout_seconds: float | None = None
    images: list[ImageInput] = field(default_factory=list)


@dataclass
class ProviderResult:
    provider: str
    model: str
    status: CallStatus
    text: str | None = None
    usage: Usage = field(default_factory=Usage)
    latency_ms: float | None = None
    retry_count: int = 0
    error: str | None = None  # redacted, user-safe
    cached: bool = False  # replayed from the experiment response cache (not a live call)

    @property
    def ok(self) -> bool:
        return self.status == CallStatus.SUCCESS


@dataclass(frozen=True)
class ProviderModel:
    provider: str
    model_id: str
    display_name: str
    context_window: int | None = None
    is_local: bool = False


@dataclass(frozen=True)
class HealthStatus:
    provider: str
    configured: bool
    reachable: bool | None  # None = not checked / not applicable
    detail: str


@dataclass
class StreamChunk:
    text: str = ""
    usage: Usage | None = None  # set on the final chunk when available
    done: bool = False


class Provider(ABC):
    name: str

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    async def _generate_once(self, req: GenerateRequest) -> tuple[str, Usage]:
        """Single attempt. Raise ProviderError on failure."""

    @abstractmethod
    def stream(self, req: GenerateRequest) -> AsyncIterator[StreamChunk]: ...

    @abstractmethod
    async def list_models(self) -> list[ProviderModel]: ...

    @abstractmethod
    async def health_check(self) -> HealthStatus: ...

    def get_usage(self, result: ProviderResult) -> Usage:
        return result.usage

    # Retry/timeout/latency handling lives here so adapters stay thin.
    max_retries: int = 2
    default_timeout: float = 60.0
    backoff_base: float = 0.5

    async def generate(self, req: GenerateRequest) -> ProviderResult:
        if not self.is_configured():
            err = ProviderNotConfigured(self.name, "missing credentials or base URL")
            return ProviderResult(self.name, req.model, err.status, error=err.message)
        timeout = req.timeout_seconds or self.default_timeout
        retries = 0
        start = time.perf_counter()
        last: ProviderError | None = None
        while True:
            try:
                text, usage = await asyncio.wait_for(self._generate_once(req), timeout)
                return ProviderResult(
                    self.name, req.model, CallStatus.SUCCESS, text, usage,
                    (time.perf_counter() - start) * 1000, retries,
                )
            except TimeoutError:
                last = ProviderError(CallStatus.TIMEOUT, f"Timed out after {timeout:.0f}s", True)
            except ProviderError as e:
                last = e
            if not last.retryable or retries >= self.max_retries:
                return ProviderResult(
                    self.name, req.model, last.status, None, Usage(),
                    (time.perf_counter() - start) * 1000, retries, last.message,
                )
            retries += 1
            await asyncio.sleep(self.backoff_base * (2 ** (retries - 1)))
