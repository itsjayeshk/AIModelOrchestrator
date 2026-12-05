"""Model registry. Pricing is user-supplied, sourced and timestamped; never assumed."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from enum import Enum
from pathlib import Path


class Tier(str, Enum):
    CHEAP = "cheap"
    STRONG = "strong"
    UNASSIGNED = "unassigned"


@dataclass(frozen=True)
class Price:
    """USD per million tokens, with provenance. Without a source and date it is rejected."""

    input_per_mtok: float
    output_per_mtok: float
    source: str
    verified_on: date
    currency: str = "USD"

    def __post_init__(self):
        if not self.source.strip():
            raise ValueError("Price requires a source (URL or document).")
        if self.input_per_mtok < 0 or self.output_per_mtok < 0:
            raise ValueError("Price cannot be negative.")


@dataclass
class ModelEntry:
    provider: str
    model_id: str
    display_name: str
    tier: Tier = Tier.UNASSIGNED
    is_local: bool = False
    context_window: int | None = None
    capabilities: list[str] = field(default_factory=list)
    available: bool | None = None  # None = not checked yet
    price: Price | None = None

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model_id}"


class ModelRegistry:
    def __init__(self):
        self._models: dict[str, ModelEntry] = {}

    def upsert(self, entry: ModelEntry) -> None:
        self._models[entry.key] = entry

    def get(self, provider: str, model_id: str) -> ModelEntry | None:
        return self._models.get(f"{provider}:{model_id}")

    def all(self) -> list[ModelEntry]:
        return list(self._models.values())

    def by_tier(self, tier: Tier) -> list[ModelEntry]:
        return [m for m in self._models.values() if m.tier == tier]

    def set_tier(self, provider: str, model_id: str, tier: Tier) -> None:
        m = self.get(provider, model_id)
        if m is None:
            raise KeyError(f"{provider}:{model_id} not in registry")
        m.tier = tier

    def set_price(self, provider: str, model_id: str, price: Price) -> None:
        m = self.get(provider, model_id)
        if m is None:
            raise KeyError(f"{provider}:{model_id} not in registry")
        m.price = price

    # Persistence of user configuration (JSON), e.g. config/models.json
    def save(self, path: Path) -> None:
        def enc(o):
            if isinstance(o, date):
                return o.isoformat()
            if isinstance(o, Enum):
                return o.value
            raise TypeError(type(o))

        path.write_text(json.dumps([asdict(m) for m in self.all()], default=enc, indent=2))

    @classmethod
    def load(cls, path: Path) -> ModelRegistry:
        reg = cls()
        if not path.exists():
            return reg
        for raw in json.loads(path.read_text()):
            price = raw.pop("price", None)
            raw["tier"] = Tier(raw["tier"])
            entry = ModelEntry(**raw)
            if price:
                price["verified_on"] = date.fromisoformat(price["verified_on"])
                entry.price = Price(**price)
            reg.upsert(entry)
        return reg
