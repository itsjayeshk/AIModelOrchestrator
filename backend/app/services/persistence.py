"""Persist orchestration outcomes and build the Execution Details summary from stored rows."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.timeutil import iso_utc
from app.costing.calculator import Cost, CostKind, sum_costs
from app.db import models as m
from app.orchestration.strategies import all_strategies
from app.orchestration.types import Outcome

PROVIDER_SEED = [("gemini", "Google Gemini", False), ("openrouter", "OpenRouter", False),
                 ("groq", "Groq", False), ("openai", "OpenAI", False), ("anthropic", "Anthropic (Claude)", False),
                 ("mistral", "Mistral", False), ("deepseek", "DeepSeek", False), ("xai", "xAI (Grok)", False),
                 ("together", "Together AI", False), ("ollama", "Ollama (local)", True)]


async def seed_metadata(session: AsyncSession) -> None:
    """Non-sensitive reference data only."""
    for pid, name, local in PROVIDER_SEED:
        if await session.get(m.Provider, pid) is None:
            session.add(m.Provider(id=pid, display_name=name, is_local=local))
    for s in all_strategies():
        row = await session.get(m.Strategy, s.id)
        if row is None:
            session.add(m.Strategy(id=s.id, display_name=s.display_name, description=s.description))
        else:
            row.display_name, row.description = s.display_name, s.description
    await session.commit()


def _call_rows(outcome: Outcome, trace_id: str | None, result_id: str | None = None) -> list[m.ModelCall]:
    rows = []
    for c in outcome.calls:
        r = c.result
        rows.append(m.ModelCall(
            trace_id=trace_id, experiment_result_id=result_id, provider_id=c.ref.provider,
            model_id=c.ref.model_id, role=c.role, status=r.status.value, error=r.error,
            input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens,
            total_tokens=r.usage.total_tokens, cost_amount=c.cost.amount, cost_currency=c.cost.currency,
            cost_kind=c.cost.kind.value, cost_note=c.cost.reason, latency_ms=r.latency_ms,
            retry_count=r.retry_count, cached=r.cached, response_text=r.text, canonical_answer=c.canonical))
    return rows


async def save_outcome(session: AsyncSession, outcome: Outcome, message_id: str | None,
                       user_id: str) -> m.ExecutionTrace:
    trace = m.ExecutionTrace(
        user_id=user_id, message_id=message_id, strategy_id=outcome.strategy_id, strategy_params=outcome.params,
        agreement_method=outcome.agreement_method, agreement_pattern=outcome.agreement_pattern,
        agreed=outcome.agreed, escalated=outcome.escalated, escalation_reason=outcome.escalation_reason,
        final_source=outcome.final_source, vote_share=outcome.vote_share, warnings=outcome.warnings,
        error=outcome.error, total_latency_ms=outcome.total_latency_ms)
    session.add(trace)
    await session.flush()
    for e in outcome.events:
        session.add(m.TraceEvent(trace_id=trace.id, seq=e.seq, kind=e.kind, detail=e.detail, at=e.at))
    session.add_all(_call_rows(outcome, trace.id))
    if outcome.audit_observation:
        o = outcome.audit_observation
        session.add(m.AuditObservation(user_id=user_id, pattern_key=o["key"], differed=bool(o["differed"]),
                                       source=o["source"], strategy_id=outcome.strategy_id))
    await session.commit()
    return trace


async def load_trace(session: AsyncSession, trace_id: str) -> m.ExecutionTrace | None:
    q = (select(m.ExecutionTrace).where(m.ExecutionTrace.id == trace_id)
         .options(selectinload(m.ExecutionTrace.events), selectinload(m.ExecutionTrace.calls)))
    return (await session.execute(q)).scalar_one_or_none()


def summarize(trace: m.ExecutionTrace) -> dict:
    """Execution Details payload. Every value comes from stored rows; unknowns stay None."""
    calls = sorted(trace.calls, key=lambda c: c.started_at)
    costs = [Cost(CostKind(c.cost_kind), c.cost_amount, c.cost_currency, c.cost_note)
             for c in calls if c.status == "success"]
    failed = [c for c in calls if c.status != "success"]
    total = sum_costs(costs) if costs else Cost(CostKind.UNAVAILABLE, reason="No successful calls")
    if failed and total.kind != CostKind.UNAVAILABLE:
        total = Cost(total.kind, total.amount, total.currency, "Excludes failed calls (no cost data)")
    known_in = [c.input_tokens for c in calls if c.input_tokens is not None]
    known_out = [c.output_tokens for c in calls if c.output_tokens is not None]
    ok_calls = [c for c in calls if c.status == "success"]
    return {
        "trace_id": trace.id,
        "strategy": trace.strategy_id,
        "agreement": {"method": trace.agreement_method, "pattern": trace.agreement_pattern,
                      "agreed": trace.agreed, "vote_share": trace.vote_share},
        "escalated": trace.escalated,
        "escalation_reason": trace.escalation_reason,
        "final_source": trace.final_source,
        "providers": sorted({c.provider_id for c in calls}),
        "model_call_count": len(calls),
        "tokens": {
            "input": sum(known_in) if known_in else None,
            "output": sum(known_out) if known_out else None,
            "complete": bool(calls) and len(known_in) == len(calls) and len(known_out) == len(calls),
        },
        "cost": {"amount": total.amount, "currency": total.currency, "kind": total.kind.value,
                 "note": total.reason},
        "latency_ms": trace.total_latency_ms,
        "calls": [{
            "provider": c.provider_id, "model": c.model_id, "role": c.role, "status": c.status,
            "error": c.error, "input_tokens": c.input_tokens, "output_tokens": c.output_tokens,
            "cost": {"amount": c.cost_amount, "currency": c.cost_currency, "kind": c.cost_kind,
                     "note": c.cost_note},
            "latency_ms": c.latency_ms, "retries": c.retry_count, "cached": c.cached,
            "answer": c.canonical_answer,
        } for c in calls],
        "events": [{"seq": e.seq, "kind": e.kind, "detail": e.detail, "at": iso_utc(e.at)}
                   for e in sorted(trace.events, key=lambda e: e.seq)],
        "warnings": trace.warnings or [],
        "error": trace.error,
        "successful_calls": len(ok_calls),
    }
