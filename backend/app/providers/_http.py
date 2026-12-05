"""Shared HTTP error mapping so no adapter leaks raw bodies or secrets."""
import httpx

from app.core.redaction import redact
from app.providers.base import CallStatus, ProviderError


def error_from_status(provider: str, status_code: int, body: str = "") -> ProviderError:
    snippet = redact(body)[:200]
    if status_code in (401, 403):
        return ProviderError(CallStatus.ERROR, f"{provider}: authentication failed (HTTP {status_code})")
    if status_code == 429:
        return ProviderError(CallStatus.RATE_LIMITED, f"{provider}: rate limited", retryable=True)
    if status_code >= 500:
        return ProviderError(CallStatus.ERROR, f"{provider}: server error (HTTP {status_code})", retryable=True)
    return ProviderError(CallStatus.ERROR, f"{provider}: request rejected (HTTP {status_code}) {snippet}".strip())


def error_from_exception(provider: str, exc: Exception) -> ProviderError:
    if isinstance(exc, httpx.TimeoutException):
        return ProviderError(CallStatus.TIMEOUT, f"{provider}: request timed out", retryable=True)
    if isinstance(exc, httpx.ConnectError):
        return ProviderError(CallStatus.UNAVAILABLE, f"{provider}: cannot connect", retryable=False)
    return ProviderError(CallStatus.ERROR, f"{provider}: {type(exc).__name__}", retryable=False)


def openai_user_content(prompt: str, images) -> str | list[dict]:
    """Chat-completions "user" content: plain text, or text plus image parts when images are attached."""
    if not images:
        return prompt
    parts: list[dict] = [{"type": "text", "text": prompt}]
    parts += [{"type": "image_url", "image_url": {"url": i.data_url}} for i in images]
    return parts
