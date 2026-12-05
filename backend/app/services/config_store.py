"""User orchestration settings and DB-backed model registry."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.orchestration.agreement.canonicalize import AnswerFormat
from app.orchestration.types import ModelRef, OrchestrationConfig
from app.registry.models import ModelEntry, ModelRegistry, Price, Tier


class UserSettings(BaseModel):
    """Persisted defaults for chat orchestration (no secrets)."""
    default_strategy: str = "direct"
    cheap_models: list[ModelRef] = Field(default_factory=list)
    strong_model: ModelRef | None = None
    direct_model: ModelRef | None = None
    preferred_providers: list[str] = Field(default_factory=list)
    comparator: str = "normalized"
    similarity_threshold: float = Field(0.8, ge=0, le=1)
    majority_threshold: float = Field(0.5, gt=0, le=1)
    answer_format: AnswerFormat = AnswerFormat.FREE
    escalation_mode: str = "answer"
    max_model_calls: int = Field(8, ge=1, le=50)
    max_cost_usd: float | None = Field(None, ge=0)
    timeout_seconds: float = Field(60.0, gt=0, le=600)
    system_prompt: str | None = Field(None, max_length=4000)
    # Caps each reply. Without a cap some providers reserve the model's maximum (e.g. 65k tokens) and reject
    # requests when the account balance is small. Null = provider default.
    max_output_tokens: int | None = Field(2048, gt=0, le=200_000)
    routing_rules: dict[str, ModelRef] = Field(default_factory=dict)  # Auto router: category -> model
    router_strong_from: Literal["medium", "high"] = "high"
    calibration_id: str | None = None
    hardness_gate: bool = False
    audit_rate: float = Field(0.05, ge=0, le=1)
    audit_min_n: int = Field(30, ge=1)
    audit_max_disagreement: float = Field(0.02, ge=0, le=1)
    calibration_lambda: float | None = Field(None, ge=0)
    strong_cost_estimate_usd: float | None = Field(None, ge=0)


def _settings_row(user_id: str):
    return select(m.ModelConfiguration).where(m.ModelConfiguration.user_id == user_id,
                                              m.ModelConfiguration.name == "default")


async def get_user_settings(session: AsyncSession, user_id: str) -> UserSettings:
    row = (await session.execute(_settings_row(user_id))).scalar_one_or_none()
    return UserSettings(**row.config) if row else UserSettings()


async def save_user_settings(session: AsyncSession, user_id: str, s: UserSettings) -> UserSettings:
    row = (await session.execute(_settings_row(user_id))).scalar_one_or_none()
    data = s.model_dump(mode="json")
    if row is None:
        session.add(m.ModelConfiguration(user_id=user_id, name="default", config=data))
    else:
        row.config = data
    # keep the registry tier column consistent with the ordered lists
    tiers = {r.key: Tier.CHEAP.value for r in s.cheap_models}
    if s.strong_model:
        tiers[s.strong_model.key] = Tier.STRONG.value
    for mod in (await session.execute(select(m.Model).where(m.Model.user_id == user_id))).scalars():
        mod.tier = tiers.get(f"{mod.provider_id}:{mod.model_id}", Tier.UNASSIGNED.value)
    await session.commit()
    return s


async def load_registry(session: AsyncSession, user_id: str,
                        only_providers: set[str] | None = None) -> ModelRegistry:
    """The user's models. With only_providers, models of providers the user cannot use are left out."""
    providers = {p.id: p for p in (await session.execute(select(m.Provider))).scalars()}
    reg = ModelRegistry()
    for row in (await session.execute(select(m.Model).where(m.Model.user_id == user_id))).scalars():
        if only_providers is not None and row.provider_id not in only_providers:
            continue
        price = None
        if row.input_price_per_mtok is not None and row.output_price_per_mtok is not None \
                and row.price_source and row.price_verified_on:
            price = Price(row.input_price_per_mtok, row.output_price_per_mtok, row.price_source,
                          row.price_verified_on, row.price_currency or "USD")
        prov = providers.get(row.provider_id)
        reg.upsert(ModelEntry(row.provider_id, row.model_id, row.display_name, Tier(row.tier),
                              bool(prov and prov.is_local), row.context_window,
                              list(row.capabilities or []), None, price))
    return reg


async def upsert_models(session: AsyncSession, user_id: str, provider_id: str, models: list) -> int:
    """Insert discovered models; never overwrite user-set tier or price."""
    existing = {r.model_id: r for r in (await session.execute(
        select(m.Model).where(m.Model.user_id == user_id, m.Model.provider_id == provider_id))).scalars()}
    added = 0
    for pm in models:
        row = existing.get(pm.model_id)
        if row is None:
            session.add(m.Model(user_id=user_id, provider_id=provider_id, model_id=pm.model_id,
                                display_name=pm.display_name, context_window=pm.context_window))
            added += 1
        else:
            row.display_name = pm.display_name
            if pm.context_window:
                row.context_window = pm.context_window
    await session.commit()
    return added


class PriceInput(BaseModel):
    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)
    source: str = Field(min_length=3, max_length=500)
    verified_on: date
    currency: str = "USD"


async def set_model_price(session: AsyncSession, user_id: str, provider_id: str, model_id: str,
                          p: PriceInput | None) -> m.Model:
    row = (await session.execute(select(m.Model).where(
        m.Model.user_id == user_id, m.Model.provider_id == provider_id,
        m.Model.model_id == model_id))).scalar_one_or_none()
    if row is None:
        row = m.Model(user_id=user_id, provider_id=provider_id, model_id=model_id, display_name=model_id)
        session.add(row)
    if p is None:
        row.input_price_per_mtok = row.output_price_per_mtok = None
        row.price_source = row.price_verified_on = row.price_currency = None
    else:
        row.input_price_per_mtok, row.output_price_per_mtok = p.input_per_mtok, p.output_per_mtok
        row.price_source, row.price_verified_on, row.price_currency = p.source, p.verified_on, p.currency
    await session.commit()
    return row


async def build_config(session: AsyncSession, user_id: str, s: UserSettings, direct_model: ModelRef | None,
                       strategy_id: str) -> OrchestrationConfig:
    calibration = None
    if strategy_id == "calibrated_deo" and s.calibration_id:
        from app.experiments.calibration import load_calibration_table
        calibration = await load_calibration_table(session, user_id, s.calibration_id)
    audit = await load_audit_table(session, user_id) if strategy_id == "audit_gated_deo" else None
    return OrchestrationConfig(
        audit=audit, hardness_gate=s.hardness_gate, audit_rate=s.audit_rate, audit_min_n=s.audit_min_n,
        audit_max_disagreement=s.audit_max_disagreement,
        cheap_models=s.cheap_models, strong_model=s.strong_model,
        direct_model=direct_model or s.direct_model, comparator=s.comparator,
        similarity_threshold=s.similarity_threshold, majority_threshold=s.majority_threshold,
        answer_format=s.answer_format, escalation_mode=s.escalation_mode,
        max_model_calls=s.max_model_calls, max_cost_usd=s.max_cost_usd,
        timeout_seconds=s.timeout_seconds, system_prompt=s.system_prompt, max_output_tokens=s.max_output_tokens, calibration=calibration,
        calibration_lambda=s.calibration_lambda, strong_cost_estimate_usd=s.strong_cost_estimate_usd,
        routing_rules=s.routing_rules, router_strong_from=s.router_strong_from)


async def load_audit_table(session: AsyncSession, user_id: str):
    """Aggregate this user's stored audit observations into per-pattern counts."""
    from sqlalchemy import func

    from app.orchestration.types import AuditEntry
    q = (select(m.AuditObservation.pattern_key, func.count(), func.sum(case((m.AuditObservation.differed, 1), else_=0)))
         .where(m.AuditObservation.user_id == user_id).group_by(m.AuditObservation.pattern_key))
    return {k: AuditEntry(n=int(n), differed=int(d or 0)) for k, n, d in (await session.execute(q)).all()}
