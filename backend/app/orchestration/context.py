"""Per-request execution context: trace recording, model calling, budget enforcement."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from app.costing.calculator import Cost, CostKind, estimate_cost
from app.orchestration.agreement.canonicalize import canonicalize
from app.orchestration.types import (
    CallRecord,
    EventSink,
    ModelRef,
    OrchestrationConfig,
    TraceEvent,
)
from app.providers.base import CallStatus, GenerateRequest, ImageInput
from app.providers.capabilities import image_support
from app.providers.manager import ProviderManager
from app.registry.models import ModelRegistry


class ExecutionContext:
    def __init__(self, prompt: str, config: OrchestrationConfig, providers: ProviderManager,
                 registry: ModelRegistry, sink: EventSink | None = None,
                 delta_sink: Callable[[str], Awaitable[None]] | None = None,
                 query: str | None = None, images: list[ImageInput] | None = None):
        self.images = images or []
        self.prompt = prompt
        self.query = query if query is not None else prompt  # the user's latest message, without history
        self.config = config
        self.providers = providers
        self.registry = registry
        self.calls: list[CallRecord] = []
        self.events: list[TraceEvent] = []
        self._sink = sink
        self.delta_sink = delta_sink  # when set, 'direct' calls stream real tokens
        self._seq = 0
        self._lock = asyncio.Lock()
        self.warnings: list[str] = []

    async def emit(self, kind: str, **detail) -> None:
        self._seq += 1
        ev = TraceEvent(self._seq, kind, detail, datetime.now(UTC))
        self.events.append(ev)
        if self._sink:
            await self._sink(ev)

    # ---- budget ----
    @property
    def calls_made(self) -> int:
        return len(self.calls)

    def known_cost(self) -> float:
        return sum(c.cost.amount or 0.0 for c in self.calls if c.cost.kind != CostKind.UNAVAILABLE)

    def calls_remaining(self) -> int:
        return max(0, self.config.max_model_calls - self.calls_made)

    def over_cost_budget(self) -> bool:
        limit = self.config.max_cost_usd
        return limit is not None and self.known_cost() >= limit

    # ---- calling ----
    def _request(self, ref: ModelRef, prompt: str) -> GenerateRequest:
        c = self.config
        return GenerateRequest(model=ref.model_id, prompt=prompt, system=c.system_prompt,
                               temperature=c.temperature, max_output_tokens=c.max_output_tokens,
                               timeout_seconds=c.timeout_seconds, images=list(self.images))

    async def call(self, ref: ModelRef, role: str, prompt: str | None = None) -> CallRecord:
        await self.emit("model_call_started", provider=ref.provider, model=ref.model_id, role=role)
        from app.providers.base import ProviderResult
        res: ProviderResult | None = None
        provider = None
        if self.images and image_support(ref.provider, ref.model_id) == "no":
            # Never silently drop the image: the call fails visibly and the strategy's usual failure handling applies.
            res = ProviderResult(ref.provider, ref.model_id, CallStatus.ERROR,
                                 error=f"{ref.model_id} does not accept images")
        else:
            try:
                provider = self.providers.get(ref.provider)
            except KeyError:
                res = ProviderResult(ref.provider, ref.model_id, CallStatus.ERROR,
                                     error=f"Unknown provider '{ref.provider}'")
        if res is None:
            assert provider is not None
            if self.delta_sink is not None and role == "direct":
                res = await self._stream(provider, ref, prompt or self.prompt)
            else:
                res = await provider.generate(self._request(ref, prompt or self.prompt))
        entry = self.registry.get(ref.provider, ref.model_id)
        if entry is None and ref.provider == "ollama":
            from app.registry.models import ModelEntry
            entry = ModelEntry("ollama", ref.model_id, ref.model_id, is_local=True)
        cost = estimate_cost(entry, res.usage) if res.ok else Cost(CostKind.UNAVAILABLE,
                                                                    reason="Call failed")
        rec = CallRecord(ref, role, res, cost)
        if res.ok and res.text is not None:
            rec.canonical = canonicalize(res.text, self.config.answer_format, self.config.labels)
        async with self._lock:
            self.calls.append(rec)
        await self.emit("model_call_finished", provider=ref.provider, model=ref.model_id, role=role,
                        status=res.status.value, latency_ms=res.latency_ms, retries=res.retry_count,
                        input_tokens=res.usage.input_tokens, output_tokens=res.usage.output_tokens,
                        cost_kind=cost.kind.value, cost=cost.amount, error=res.error)
        return rec

    async def call_many(self, refs: list[ModelRef], role: str) -> list[CallRecord]:
        allowed = refs[: self.calls_remaining()]
        if len(allowed) < len(refs):
            skipped = [r.key for r in refs[len(allowed):]]
            self.warnings.append(f"max_model_calls reached; skipped {', '.join(skipped)}")
            await self.emit("budget_limit", limit="max_model_calls", skipped=skipped)
        return list(await asyncio.gather(*(self.call(r, role) for r in allowed)))

    async def _stream(self, provider, ref: ModelRef, prompt: str):
        """Real token streaming. Usage comes from the provider's final chunk (None if absent)."""
        from app.providers.base import (
            ProviderError,
            ProviderNotConfigured,
            ProviderResult,
            Usage,
        )
        if not provider.is_configured():
            err = ProviderNotConfigured(provider.name, "missing credentials or base URL")
            return ProviderResult(provider.name, ref.model_id, err.status, error=err.message)
        start = time.perf_counter()
        parts: list[str] = []
        usage = Usage()
        try:
            async with asyncio.timeout(self.config.timeout_seconds):
                async for chunk in provider.stream(self._request(ref, prompt)):
                    if chunk.text:
                        parts.append(chunk.text)
                        assert self.delta_sink is not None
                        await self.delta_sink(chunk.text)
                    if chunk.usage:
                        usage = chunk.usage
        except TimeoutError:
            return ProviderResult(provider.name, ref.model_id, CallStatus.TIMEOUT, "".join(parts) or None,
                                  latency_ms=(time.perf_counter() - start) * 1000,
                                  error=f"Timed out after {self.config.timeout_seconds:.0f}s")
        except ProviderError as e:
            return ProviderResult(provider.name, ref.model_id, e.status, "".join(parts) or None,
                                  latency_ms=(time.perf_counter() - start) * 1000, error=e.message)
        return ProviderResult(provider.name, ref.model_id, CallStatus.SUCCESS, "".join(parts), usage,
                              (time.perf_counter() - start) * 1000)
