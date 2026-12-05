"""Orchestrator: runs one strategy for one request and returns a complete Outcome."""
from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

from app.core.logging import get_logger
from app.orchestration.context import ExecutionContext
from app.orchestration.strategies import get_strategy
from app.orchestration.types import EventSink, OrchestrationConfig, Outcome
from app.providers.manager import ProviderManager
from app.registry.models import ModelRegistry

log = get_logger("orchestrator")


class Orchestrator:
    def __init__(self, providers: ProviderManager, registry: ModelRegistry):
        self.providers = providers
        self.registry = registry

    async def run(self, prompt: str, strategy_id: str, config: OrchestrationConfig,
                  sink: EventSink | None = None,
                  delta_sink: Callable[[str], Awaitable[None]] | None = None,
                  query: str | None = None, images=None) -> Outcome:
        strategy = get_strategy(strategy_id)  # raises ConfigurationError for unknown ids
        ctx = ExecutionContext(prompt, config, self.providers, self.registry, sink, delta_sink, query, images)
        start = time.perf_counter()
        await ctx.emit("request_received", prompt_chars=len(prompt), images=len(images or []))
        await ctx.emit("strategy_selected", strategy=strategy.id, name=strategy.display_name,
                       comparator=config.comparator,
                       cheap_models=[m.key for m in config.cheap_models],
                       strong_model=config.strong_model.key if config.strong_model else None)
        outcome = await strategy.run(ctx)
        outcome.total_latency_ms = (time.perf_counter() - start) * 1000
        outcome.params = {"comparator": config.comparator,
                          "similarity_threshold": config.similarity_threshold,
                          "majority_threshold": config.majority_threshold,
                          "answer_format": config.answer_format.value,
                          "escalation_mode": config.escalation_mode,
                          "max_model_calls": config.max_model_calls}
        if outcome.error:
            await ctx.emit("final_error", error=outcome.error)
        else:
            await ctx.emit("final_answer", source=outcome.final_source, escalated=outcome.escalated)
        outcome.events = ctx.events
        log.info("orchestration_done", strategy=strategy.id, calls=len(outcome.calls),
                 escalated=outcome.escalated, ok=outcome.error is None)
        return outcome
