"""Strategy registry. Add a strategy by subclassing Strategy and calling register()."""
from app.orchestration.strategies.base import ConfigurationError, Strategy
from app.orchestration.strategies.baselines import AlwaysEnsemble, AutoRouter, DirectModel
from app.orchestration.strategies.deo import (
    AuditGatedDEO,
    CalibratedDEO,
    MajorityDEO,
    ProgressiveDEO,
    UnanimousDEO,
)

_REGISTRY: dict[str, Strategy] = {}


def register(strategy: Strategy) -> None:
    _REGISTRY[strategy.id] = strategy


def get_strategy(strategy_id: str) -> Strategy:
    try:
        return _REGISTRY[strategy_id]
    except KeyError:
        raise ConfigurationError(
            f"Unknown strategy '{strategy_id}'. Available: {sorted(_REGISTRY)}") from None


def all_strategies() -> list[Strategy]:
    return list(_REGISTRY.values())


for _s in (DirectModel(), AutoRouter(), UnanimousDEO(), MajorityDEO(), ProgressiveDEO(), CalibratedDEO(), AuditGatedDEO(),
           AlwaysEnsemble()):
    register(_s)

__all__ = ["ConfigurationError", "Strategy", "all_strategies", "get_strategy", "register"]
