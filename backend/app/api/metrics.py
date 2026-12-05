"""Aggregate metrics, computed from stored execution records only."""
from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user
from app.db import models as m
from app.db.session import get_session

router = APIRouter(tags=["metrics"])


def _rate(num: int, den: int) -> float | None:
    return num / den if den else None


@router.get("/metrics")
async def metrics(user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    mine = m.ExecutionTrace.user_id == user.id
    chat_calls = m.ModelCall.trace_id.in_(select(m.ExecutionTrace.id).where(mine))
    total_requests = (await session.execute(select(func.count()).select_from(m.ExecutionTrace)
                                            .where(mine))).scalar_one()
    total_calls = (await session.execute(select(func.count()).select_from(m.ModelCall)
                                         .where(chat_calls))).scalar_one()
    ok_calls = m.ModelCall.status == "success"
    avg_call_latency = (await session.execute(select(func.avg(m.ModelCall.latency_ms))
                                              .where(chat_calls, ok_calls))).scalar_one()
    avg_req_latency = (await session.execute(select(func.avg(m.ExecutionTrace.total_latency_ms))
                                             .where(mine, m.ExecutionTrace.error.is_(None)))).scalar_one()
    cost_rows = (await session.execute(
        select(m.ModelCall.cost_currency, func.sum(m.ModelCall.cost_amount), func.count())
        .where(chat_calls, m.ModelCall.cost_kind.in_(["estimated", "local_no_charge"]))
        .group_by(m.ModelCall.cost_currency))).all()
    unavailable_cost = (await session.execute(select(func.count()).select_from(m.ModelCall).where(
        chat_calls, ok_calls, m.ModelCall.cost_kind == "unavailable"))).scalar_one()
    escalated = (await session.execute(select(func.count()).select_from(m.ExecutionTrace)
                                       .where(mine, m.ExecutionTrace.escalated.is_(True)))).scalar_one()
    judged = (await session.execute(select(func.count()).select_from(m.ExecutionTrace)
                                    .where(mine, m.ExecutionTrace.agreed.is_not(None)))).scalar_one()
    agreed = (await session.execute(select(func.count()).select_from(m.ExecutionTrace)
                                    .where(mine, m.ExecutionTrace.agreed.is_(True)))).scalar_one()
    failed = (await session.execute(select(func.count()).select_from(m.ModelCall)
                                    .where(chat_calls, ~ok_calls))).scalar_one()
    err = func.sum(case((m.ModelCall.status != "success", 1), else_=0))
    by_provider = [{"provider": p, "calls": n, "errors": int(e or 0), "error_rate": _rate(int(e or 0), n)}
                   for p, n, e in (await session.execute(
                       select(m.ModelCall.provider_id, func.count(), err)
                       .where(chat_calls).group_by(m.ModelCall.provider_id))).all()]
    esc = func.sum(case((m.ExecutionTrace.escalated.is_(True), 1), else_=0))
    by_strategy = [{"strategy": s, "requests": n, "escalated": int(e or 0),
                    "escalation_rate": _rate(int(e or 0), n)}
                   for s, n, e in (await session.execute(
                       select(m.ExecutionTrace.strategy_id, func.count(), esc).where(mine)
                       .group_by(m.ExecutionTrace.strategy_id))).all()]
    return {
        "scope": "chat (experiment runs are excluded)",
        "total_requests": total_requests,
        "total_model_calls": total_calls,
        "avg_call_latency_ms": avg_call_latency,
        "avg_request_latency_ms": avg_req_latency,
        "estimated_cost": [{"currency": c, "amount": a, "calls": n} for c, a, n in cost_rows],
        "calls_with_unavailable_cost": unavailable_cost,
        "escalation_rate": _rate(escalated, total_requests),
        "agreement_rate": _rate(agreed, judged),
        "agreement_judged_requests": judged,
        "provider_error_rate": _rate(failed, total_calls),
        "by_provider": by_provider,
        "by_strategy": by_strategy,
        "notes": ["Costs are estimates (provider-reported tokens x configured price), not billing data.",
                  "Local inference is counted as no provider charge; hardware/power are not included."],
    }

