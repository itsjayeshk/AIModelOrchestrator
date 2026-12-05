"""Relational schema. Provider keys are stored only encrypted (UserProviderKey); never in plaintext."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


def _user_fk() -> Mapped[str]:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lower-case
    password_hash: Mapped[str] = mapped_column(String(300))  # scrypt, never the password
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuthSession(Base):
    """Server-side login session. Only the SHA-256 of the cookie token is stored."""
    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = _user_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class UserProviderKey(Base):
    """A user's own provider API key, encrypted at rest (Fernet). Never returned by the API."""
    __tablename__ = "user_provider_keys"
    __table_args__ = (UniqueConstraint("user_id", "provider_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = _user_fk()
    provider_id: Mapped[str] = mapped_column(ForeignKey("providers.id"))
    encrypted_key: Mapped[str] = mapped_column(Text)
    key_hint: Mapped[str] = mapped_column(String(8))  # last 4 characters, for recognition only
    status: Mapped[str] = mapped_column(String(16), default="unchecked")  # valid | invalid | unreachable
    status_detail: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditObservation(Base):
    """One label-free observation: did the cheap-tier vote differ from the strong model's answer?"""
    __tablename__ = "audit_observations"
    __table_args__ = (Index("ix_audit_user_key", "user_id", "pattern_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = _user_fk()
    pattern_key: Mapped[str] = mapped_column(String(128))
    differed: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(String(16))  # escalation | audit
    strategy_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Provider(Base):
    __tablename__ = "providers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # gemini, groq, ...
    display_name: Mapped[str] = mapped_column(String(64))
    is_local: Mapped[bool] = mapped_column(Boolean, default=False)


class Model(Base):
    __tablename__ = "models"
    __table_args__ = (UniqueConstraint("user_id", "provider_id", "model_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = _user_fk()
    provider_id: Mapped[str] = mapped_column(ForeignKey("providers.id"), index=True)
    model_id: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200))
    tier: Mapped[str] = mapped_column(String(16), default="unassigned")
    context_window: Mapped[int | None] = mapped_column(Integer)
    capabilities: Mapped[list] = mapped_column(JSON, default=list)
    # Pricing is optional, and only valid with source + verification date.
    input_price_per_mtok: Mapped[float | None] = mapped_column(Float)
    output_price_per_mtok: Mapped[float | None] = mapped_column(Float)
    price_currency: Mapped[str | None] = mapped_column(String(8))
    price_source: Mapped[str | None] = mapped_column(Text)
    price_verified_on: Mapped[date | None] = mapped_column(Date)


class ModelConfiguration(Base):
    """User-level orchestration settings (tiers, budgets, timeouts)."""
    __tablename__ = "model_configurations"
    __table_args__ = (UniqueConstraint("user_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = _user_fk()
    name: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Strategy(Base):
    __tablename__ = "strategies"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # unanimous_deo, ...
    display_name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text, default="")
    implemented: Mapped[bool] = mapped_column(Boolean, default=True)


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = _user_fk()
    title: Mapped[str] = mapped_column(String(200), default="New chat")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    messages: Mapped[list[Message]] = relationship(back_populates="conversation",
                                                   cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_conv_created", "conversation_id", "created_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    is_error: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    conversation: Mapped[Conversation] = relationship(back_populates="messages")
    trace: Mapped[ExecutionTrace | None] = relationship(back_populates="message", uselist=False)


class Attachment(Base):
    """A file a user attached to a message. The bytes live on disk under the user's data directory (by id,
    never by the uploaded name); documents also keep their extracted text here."""
    __tablename__ = "attachments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = _user_fk()
    message_id: Mapped[str | None] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(200))   # display only
    mime: Mapped[str] = mapped_column(String(100))        # sniffed from the content, not trusted from the client
    kind: Mapped[str] = mapped_column(String(16))         # image | document
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    extracted_text: Mapped[str | None] = mapped_column(Text)
    truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ExecutionTrace(Base):
    __tablename__ = "execution_traces"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = _user_fk()
    message_id: Mapped[str | None] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"),
                                                   unique=True)
    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategies.id"), index=True)
    strategy_params: Mapped[dict] = mapped_column(JSON, default=dict)
    agreement_method: Mapped[str | None] = mapped_column(String(32))
    agreement_pattern: Mapped[str | None] = mapped_column(String(32))
    agreed: Mapped[bool | None] = mapped_column(Boolean)
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    escalation_reason: Mapped[str | None] = mapped_column(Text)
    final_source: Mapped[str | None] = mapped_column(String(300))
    vote_share: Mapped[float | None] = mapped_column(Float)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    total_latency_ms: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    message: Mapped[Message | None] = relationship(back_populates="trace")
    events: Mapped[list[TraceEvent]] = relationship(back_populates="trace",
                                                    order_by="TraceEvent.seq",
                                                    cascade="all, delete-orphan")
    calls: Mapped[list[ModelCall]] = relationship(back_populates="trace",
                                                  cascade="all, delete-orphan")


class TraceEvent(Base):
    """One timeline step, reflecting what actually happened."""
    __tablename__ = "trace_events"
    __table_args__ = (Index("ix_trace_events_trace_seq", "trace_id", "seq"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[str] = mapped_column(ForeignKey("execution_traces.id", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(48))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    trace: Mapped[ExecutionTrace] = relationship(back_populates="events")


class ModelCall(Base):
    __tablename__ = "model_calls"
    __table_args__ = (Index("ix_model_calls_provider_model", "provider_id", "model_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    trace_id: Mapped[str | None] = mapped_column(ForeignKey("execution_traces.id", ondelete="CASCADE"),
                                                 index=True)
    experiment_result_id: Mapped[str | None] = mapped_column(
        ForeignKey("experiment_results.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[str] = mapped_column(String(32))
    model_id: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(16))  # cheap | strong | direct
    status: Mapped[str] = mapped_column(String(24))
    error: Mapped[str | None] = mapped_column(Text)  # redacted
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_amount: Mapped[float | None] = mapped_column(Float)
    cost_currency: Mapped[str | None] = mapped_column(String(8))
    cost_kind: Mapped[str] = mapped_column(String(24), default="unavailable")
    cost_note: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    cached: Mapped[bool] = mapped_column(Boolean, default=False)
    response_text: Mapped[str | None] = mapped_column(Text)
    canonical_answer: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    trace: Mapped[ExecutionTrace | None] = relationship(back_populates="calls")


class Experiment(Base):
    __tablename__ = "experiments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = _user_fk()
    name: Mapped[str] = mapped_column(String(200))
    dataset_name: Mapped[str] = mapped_column(String(200))
    dataset_sha256: Mapped[str] = mapped_column(String(64))
    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategies.id"))
    config: Mapped[dict] = mapped_column(JSON)  # pool, k, threshold, escalation model, budget, seed
    seed: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    summary: Mapped[dict | None] = mapped_column(JSON)  # computed metrics only
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    results: Mapped[list[ExperimentResult]] = relationship(back_populates="experiment",
                                                           cascade="all, delete-orphan")


class ExperimentResult(Base):
    __tablename__ = "experiment_results"
    __table_args__ = (Index("ix_exp_results_exp", "experiment_id", "item_index"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    experiment_id: Mapped[str] = mapped_column(ForeignKey("experiments.id", ondelete="CASCADE"))
    item_index: Mapped[int] = mapped_column(Integer)
    query: Mapped[str] = mapped_column(Text)
    gold: Mapped[str | None] = mapped_column(Text)
    final_answer: Mapped[str | None] = mapped_column(Text)
    correct: Mapped[bool | None] = mapped_column(Boolean)  # None when no label
    cheap_correct: Mapped[bool | None] = mapped_column(Boolean)  # plurality of cheap answers vs gold
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    agreement_pattern: Mapped[str | None] = mapped_column(String(32))
    agreed: Mapped[bool | None] = mapped_column(Boolean)
    vote_share: Mapped[float | None] = mapped_column(Float)
    cost_amount: Mapped[float | None] = mapped_column(Float)
    cost_kind: Mapped[str | None] = mapped_column(String(24))
    n_calls: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)
    experiment: Mapped[Experiment] = relationship(back_populates="results")


class CalibrationPattern(Base):
    """Per-pattern accuracy estimates derived from a labelled calibration set (never invented)."""
    __tablename__ = "calibration_patterns"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = _user_fk()
    calibration_dataset_sha256: Mapped[str] = mapped_column(String(64), index=True)
    pattern: Mapped[str] = mapped_column(String(64))
    n: Mapped[int] = mapped_column(Integer)
    vote_accuracy: Mapped[float] = mapped_column(Float)
    strong_accuracy: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ResponseCache(Base):
    """Replayable provider responses for reproducible experiments (experiments only)."""
    __tablename__ = "response_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256 of request
    provider_id: Mapped[str] = mapped_column(String(32))
    model_id: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
