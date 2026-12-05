"""Shared orchestration types."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.costing.calculator import Cost
from app.orchestration.agreement.canonicalize import AnswerFormat
from app.providers.base import ProviderResult


class ModelRef(BaseModel):
    provider: str
    model_id: str

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model_id}"


class CalibrationEntry(BaseModel):
    n: int
    vote_accuracy: float
    strong_accuracy: float | None = None


class AuditEntry(BaseModel):
    """Label-free audit counts for one agreement pattern: how often the strong model's answer differed
    from the cheap-tier vote, among the queries where both were observed."""
    n: int = 0
    differed: int = 0

    @property
    def disagreement(self) -> float | None:
        return self.differed / self.n if self.n else None


class OrchestrationConfig(BaseModel):
    """Per-request configuration. Validated; no hidden defaults for models."""

    cheap_models: list[ModelRef] = Field(default_factory=list)
    strong_model: ModelRef | None = None
    direct_model: ModelRef | None = None
    comparator: str = "normalized"            # exact | normalized | token_f1
    similarity_threshold: float = Field(0.8, ge=0.0, le=1.0)
    majority_threshold: float = Field(0.5, gt=0.0, le=1.0)  # accept when share >= this
    answer_format: AnswerFormat = AnswerFormat.FREE
    labels: list[str] | None = None
    escalation_mode: str = "answer"           # answer | synthesize
    max_model_calls: int = Field(8, ge=1, le=50)
    max_cost_usd: float | None = Field(None, ge=0)
    timeout_seconds: float = Field(60.0, gt=0, le=600)
    temperature: float | None = Field(None, ge=0, le=2)
    max_output_tokens: int | None = Field(None, gt=0)
    system_prompt: str | None = None
    # Auto router inputs: optional per-category model choices made by the user
    routing_rules: dict[str, ModelRef] = Field(default_factory=dict)
    router_strong_from: str = "high"          # use the strong model from this complexity: medium | high
    # Calibrated DEO inputs (never defaulted/invented)
    calibration: dict[str, CalibrationEntry] | None = None
    calibration_lambda: float | None = Field(None, ge=0)
    strong_cost_estimate_usd: float | None = Field(None, ge=0)
    calibration_min_n: int = Field(5, ge=1)
    calibration_include_label: bool = False

    # Audit-gated DEO inputs. `audit` is mutated in place as observations arrive (offline experiments);
    # None means "no audit table supplied" and the strategy refuses to run rather than assume one.
    audit: dict[str, AuditEntry] | None = None
    audit_rate: float = Field(0.05, ge=0.0, le=1.0)          # share of accepted queries also sent to the strong model
    audit_min_n: int = Field(30, ge=1)                        # observations needed before a pattern may be trusted
    audit_max_disagreement: float = Field(0.02, ge=0.0, le=1.0)
    audit_always_escalate_below: int = Field(5, ge=0)         # patterns seen fewer times always escalate
    audit_seed: int | None = None                             # fixes the audit sampling (reproducible experiments)
    # Hardness gate: even when the cheap models agree, escalate queries the rule-based analyser rates "high"
    hardness_gate: bool = False

    @model_validator(mode="after")
    def _check(self):
        if self.escalation_mode not in ("answer", "synthesize"):
            raise ValueError("escalation_mode must be 'answer' or 'synthesize'")
        if self.router_strong_from not in ("medium", "high"):
            raise ValueError("router_strong_from must be 'medium' or 'high'")
        return self


@dataclass
class TraceEvent:
    seq: int
    kind: str
    detail: dict[str, Any]
    at: datetime = field(default_factory=lambda: datetime.now(UTC))


EventSink = Callable[[TraceEvent], Awaitable[None]]


@dataclass
class CallRecord:
    ref: ModelRef
    role: str                      # cheap | strong | direct
    result: ProviderResult
    cost: Cost
    canonical: str | None = None


@dataclass
class Outcome:
    strategy_id: str
    final_answer: str | None
    final_source: str | None            # model key, or "cheap_plurality" etc.
    calls: list[CallRecord]
    events: list[TraceEvent]
    agreement_method: str | None = None
    agreement_pattern: str | None = None
    agreed: bool | None = None
    vote_share: float | None = None
    escalated: bool = False
    escalation_reason: str | None = None
    total_latency_ms: float | None = None   # wall-clock for the whole request
    error: str | None = None
    audit_observation: dict[str, Any] | None = None  # {"key", "differed", "source"} when a label-free audit pair was observed
    warnings: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
