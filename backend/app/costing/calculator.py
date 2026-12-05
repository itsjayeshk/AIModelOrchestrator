"""Cost calculation. A cost is produced only when BOTH usage and verified pricing exist."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.providers.base import Usage
from app.registry.models import ModelEntry


class CostKind(str, Enum):
    ESTIMATED = "estimated"            # provider-reported tokens x configured price
    LOCAL_NO_CHARGE = "local_no_charge"  # local inference; no provider charge (hardware/power not counted)
    UNAVAILABLE = "unavailable"
    # Deliberately no "actual_billed": we have no billing data source.


@dataclass(frozen=True)
class Cost:
    kind: CostKind
    amount: float | None = None
    currency: str | None = None
    reason: str | None = None
    price_source: str | None = None
    price_verified_on: str | None = None


def estimate_cost(model: ModelEntry | None, usage: Usage) -> Cost:
    if model is not None and model.is_local:
        return Cost(CostKind.LOCAL_NO_CHARGE, 0.0, "USD",
                    "Local inference: no provider charge. Hardware and electricity are not included.")
    if model is None:
        return Cost(CostKind.UNAVAILABLE, reason="Model not in registry")
    if model.price is None:
        return Cost(CostKind.UNAVAILABLE, reason="No verified price configured")
    if usage.input_tokens is None or usage.output_tokens is None:
        return Cost(CostKind.UNAVAILABLE, reason="Provider did not report token usage")
    p = model.price
    amount = (usage.input_tokens * p.input_per_mtok + usage.output_tokens * p.output_per_mtok) / 1_000_000
    return Cost(CostKind.ESTIMATED, amount, p.currency, None, p.source, p.verified_on.isoformat())


def sum_costs(costs: list[Cost]) -> Cost:
    """Total is available only if every cost is known; otherwise partial totals are not disguised."""
    if not costs:
        return Cost(CostKind.UNAVAILABLE, reason="No model calls")
    if any(c.kind == CostKind.UNAVAILABLE for c in costs):
        return Cost(CostKind.UNAVAILABLE, reason="At least one call has unavailable cost")
    currencies = {c.currency for c in costs}
    if len(currencies) > 1:
        return Cost(CostKind.UNAVAILABLE, reason="Mixed currencies")
    total = sum(c.amount or 0.0 for c in costs)
    kind = CostKind.ESTIMATED if any(c.kind == CostKind.ESTIMATED for c in costs) else CostKind.LOCAL_NO_CHARGE
    return Cost(kind, total, currencies.pop())
