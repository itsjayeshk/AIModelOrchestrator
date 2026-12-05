"""Experiment runner: executes a strategy over a dataset and computes metrics from the results."""
from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.core.logging import get_logger
from app.core.redaction import redact
from app.costing.calculator import Cost, CostKind, sum_costs
from app.experiments.calibration import CalibrationObservation, build_table
from app.experiments.datasets import DatasetItem
from app.experiments.metrics import summarize_results
from app.orchestration.agreement.canonicalize import AnswerFormat, canonicalize
from app.orchestration.agreement.compare import make_comparator, token_f1, vote
from app.orchestration.engine import Orchestrator
from app.orchestration.strategies import get_strategy
from app.orchestration.strategies.base import ConfigurationError
from app.orchestration.strategies.deo import calibration_key
from app.orchestration.types import CalibrationEntry, ModelRef, OrchestrationConfig, Outcome
from app.providers.manager import ProviderManager
from app.registry.models import ModelRegistry

log = get_logger("experiment-runner")


class ExperimentConfig(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    dataset_sha: str
    strategy: str
    cheap_models: list[ModelRef] = Field(default_factory=list)
    num_models: int | None = Field(None, ge=1, le=20)   # use the first k cheap models
    strong_model: ModelRef | None = None
    direct_model: ModelRef | None = None
    comparator: str = "normalized"
    similarity_threshold: float = Field(0.8, ge=0, le=1)
    majority_threshold: float = Field(0.5, gt=0, le=1)
    answer_format: AnswerFormat = AnswerFormat.FREE
    labels: list[str] | None = None
    escalation_mode: str = "answer"
    max_model_calls: int = Field(8, ge=1, le=50)
    max_budget_usd: float | None = Field(None, ge=0)   # stop the whole run when reached
    seed: int = 0
    limit: int | None = Field(None, ge=1)
    shuffle: bool = True
    correctness: str = "exact"                          # exact | token_f1
    correctness_threshold: float = Field(0.5, ge=0, le=1)
    calibration_id: str | None = None
    calibration_lambda: float | None = Field(None, ge=0)
    strong_cost_estimate_usd: float | None = Field(None, ge=0)
    calibration_min_n: int = Field(5, ge=1)
    calibration_include_label: bool = False
    audit_rate: float = Field(0.05, ge=0, le=1)
    audit_min_n: int = Field(50, ge=1)                  # paper: 50 observations offline, 30 online
    audit_max_disagreement: float = Field(0.02, ge=0, le=1)
    audit_always_escalate_below: int = Field(5, ge=0)
    hardness_gate: bool = False
    use_cache: bool = True
    concurrency: int = Field(4, ge=1, le=16)
    temperature: float | None = Field(0.0, ge=0, le=2)
    timeout_seconds: float = Field(60.0, gt=0, le=600)
    system_prompt: str | None = Field(None, max_length=4000)
    group_id: str | None = None


@dataclass
class ItemResult:
    order: int
    item: DatasetItem
    outcome: Outcome | None
    final_answer: str | None
    pred_canonical: str | None
    gold_canonical: str | None
    correct: bool | None
    cheap_correct: bool | None
    vote_share: float | None
    cost: Cost | None
    error: str | None

    def metric_row(self) -> dict:
        o = self.outcome
        return {"correct": self.correct, "cheap_correct": self.cheap_correct, "escalated": bool(o and o.escalated),
                "agreed": o.agreed if o else None, "vote_share": self.vote_share,
                "cost_amount": self.cost.amount if self.cost else None,
                "cost_kind": self.cost.kind.value if self.cost else "unavailable",
                "latency_ms": o.total_latency_ms if o else None, "n_calls": len(o.calls) if o else 0,
                "n_cached": sum(1 for c in o.calls if c.result.cached) if o else 0,
                "error": self.error, "pred_canonical": self.pred_canonical, "gold_canonical": self.gold_canonical}


@dataclass
class RunOutput:
    results: list[ItemResult] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    stopped_reason: str | None = None


def select_items(items: list[DatasetItem], seed: int, limit: int | None, shuffle: bool) -> list[DatasetItem]:
    idx = list(range(len(items)))
    if shuffle:
        random.Random(seed).shuffle(idx)
    if limit is not None:
        idx = idx[:limit]
    return [items[i] for i in idx]


def orchestration_config(cfg: ExperimentConfig,
                         calibration: dict[str, CalibrationEntry] | None) -> OrchestrationConfig:
    cheap = cfg.cheap_models[: cfg.num_models] if cfg.num_models else cfg.cheap_models
    labels = cfg.labels
    return OrchestrationConfig(
        cheap_models=cheap, strong_model=cfg.strong_model, direct_model=cfg.direct_model,
        comparator=cfg.comparator, similarity_threshold=cfg.similarity_threshold,
        majority_threshold=cfg.majority_threshold, answer_format=cfg.answer_format, labels=labels,
        escalation_mode=cfg.escalation_mode, max_model_calls=cfg.max_model_calls,
        timeout_seconds=cfg.timeout_seconds, temperature=cfg.temperature, system_prompt=cfg.system_prompt,
        calibration=calibration, calibration_lambda=cfg.calibration_lambda,
        strong_cost_estimate_usd=cfg.strong_cost_estimate_usd, calibration_min_n=cfg.calibration_min_n,
        calibration_include_label=cfg.calibration_include_label,
        audit={} if cfg.strategy == "audit_gated_deo" else None,   # starts empty: learned during the run
        audit_rate=cfg.audit_rate, audit_min_n=cfg.audit_min_n,
        audit_max_disagreement=cfg.audit_max_disagreement,
        audit_always_escalate_below=cfg.audit_always_escalate_below, audit_seed=cfg.seed,
        hardness_gate=cfg.hardness_gate)


def is_correct(pred: str, gold: str, cfg: ExperimentConfig, labels: list[str] | None) -> bool:
    if cfg.correctness == "token_f1":
        return token_f1(pred, gold) >= cfg.correctness_threshold
    return canonicalize(pred, cfg.answer_format, labels) == canonicalize(gold, cfg.answer_format, labels)


def effective_labels(cfg: ExperimentConfig, items: list[DatasetItem]) -> list[str] | None:
    if cfg.labels:
        return cfg.labels
    if cfg.answer_format == AnswerFormat.LABEL:
        golds = sorted({i.gold.lower() for i in items if i.gold})
        return golds if 0 < len(golds) <= 20 else None
    return None


def _cheap_plurality(outcome: Outcome, ocfg: OrchestrationConfig) -> tuple[str | None, float | None]:
    cheap = [c for c in outcome.calls if c.role == "cheap"]
    ok = [c for c in cheap if c.result.ok and c.canonical is not None]
    if not cheap or not ok:
        return None, None
    v = vote([c.canonical for c in ok], make_comparator(ocfg.comparator, ocfg.similarity_threshold))  # type: ignore[misc]
    return ok[v.plurality_index].result.text, v.top_size / len(cheap)  # type: ignore[index]


async def run_item(orch: Orchestrator, order: int, item: DatasetItem, cfg: ExperimentConfig,
                   ocfg: OrchestrationConfig, labels: list[str] | None) -> ItemResult:
    try:
        outcome = await orch.run(item.query, cfg.strategy, ocfg)
    except ConfigurationError:
        raise
    except Exception as e:  # noqa: BLE001
        log.error("experiment_item_failed", item=item.index, error_type=type(e).__name__, detail=redact(str(e)))
        return ItemResult(order, item, None, None, None, None, None, None, None, None,
                          f"Unexpected error: {type(e).__name__}")
    pred = outcome.final_answer
    gold = item.gold
    pred_c = canonicalize(pred, cfg.answer_format, labels) if pred is not None else None
    gold_c = canonicalize(gold, cfg.answer_format, labels) if gold is not None else None
    correct = None
    if gold is not None and pred is not None:
        correct = is_correct(pred, gold, cfg, labels)
    cheap_text, share = _cheap_plurality(outcome, ocfg)
    cheap_correct = is_correct(cheap_text, gold, cfg, labels) if (cheap_text is not None and gold is not None) else None
    costs = [c.cost for c in outcome.calls if c.result.ok]
    total = sum_costs(costs) if costs else Cost(CostKind.UNAVAILABLE, reason="No successful calls")
    err = outcome.error
    return ItemResult(order, item, outcome, pred, pred_c, gold_c, correct, cheap_correct, share, total, err)


ItemSink = Callable[[ItemResult], Awaitable[None]]


async def run_experiment(cfg: ExperimentConfig, items: list[DatasetItem], providers: ProviderManager,
                         registry: ModelRegistry, calibration: dict[str, CalibrationEntry] | None = None,
                         on_item: ItemSink | None = None,
                         cancel: asyncio.Event | None = None) -> RunOutput:
    get_strategy(cfg.strategy)  # validate early
    ocfg = orchestration_config(cfg, calibration)
    labels = effective_labels(cfg, items)
    ocfg = ocfg.model_copy(update={"labels": labels})
    chosen = select_items(items, cfg.seed, cfg.limit, cfg.shuffle)
    orch = Orchestrator(providers, registry)
    out = RunOutput()
    spent = 0.0
    for start in range(0, len(chosen), cfg.concurrency):
        if cancel is not None and cancel.is_set():
            out.stopped_reason = "cancelled"
            break
        if cfg.max_budget_usd is not None and spent >= cfg.max_budget_usd:
            out.stopped_reason = "budget"
            break
        wave = chosen[start:start + cfg.concurrency]
        results = await asyncio.gather(*(run_item(orch, start + i, it, cfg, ocfg, labels)
                                         for i, it in enumerate(wave)))
        for r in results:
            out.results.append(r)
            if r.outcome:
                spent += sum(c.cost.amount or 0.0 for c in r.outcome.calls
                             if c.cost.kind != CostKind.UNAVAILABLE)
            if on_item:
                await on_item(r)
    out.summary = summarize_results([r.metric_row() for r in out.results], len(chosen), out.stopped_reason)
    if ocfg.audit is not None:
        out.summary["audit_table"] = {k: {"n": e.n, "differed": e.differed} for k, e in sorted(ocfg.audit.items())}
    out.summary["spent_usd_estimated"] = spent if any(r.cost and r.cost.kind == CostKind.ESTIMATED
                                                      for r in out.results) else None
    return out


async def build_calibration(cfg: ExperimentConfig, items: list[DatasetItem], providers: ProviderManager,
                            registry: ModelRegistry,
                            progress: Callable[[int, int], Awaitable[None]] | None = None
                            ) -> tuple[dict[str, CalibrationEntry], dict]:
    """Run the cheap tier and the strong model on a LABELLED set and tabulate per-pattern accuracy."""
    if cfg.strong_model is None:
        raise ConfigurationError("Calibration needs a strong model.")
    labelled = [i for i in items if i.gold is not None]
    if not labelled:
        raise ConfigurationError("Calibration dataset has no ground-truth labels.")
    chosen = select_items(labelled, cfg.seed, cfg.limit, cfg.shuffle)
    labels = effective_labels(cfg, items)
    ocfg = orchestration_config(cfg, None).model_copy(update={"labels": labels})
    orch = Orchestrator(providers, registry)
    strong_cfg = ocfg.model_copy(update={"direct_model": cfg.strong_model})
    obs: list[CalibrationObservation] = []
    skipped = 0
    sem = asyncio.Semaphore(cfg.concurrency)
    done = 0

    async def one(it: DatasetItem):
        nonlocal skipped, done
        async with sem:
            ens, strong = await asyncio.gather(orch.run(it.query, "always_ensemble", ocfg),
                                               orch.run(it.query, "direct", strong_cfg))
        done += 1
        if progress:
            await progress(done, len(chosen))
        if ens.final_answer is None or not ens.agreement_pattern or len(
                [c for c in ens.calls if c.result.ok]) < len(ocfg.cheap_models):
            skipped += 1  # incomplete tier answers: not a clean observation
            return
        rep = next((c for c in ens.calls if c.result.ok and c.result.text == ens.final_answer), None)
        key = calibration_key(ens.agreement_pattern, rep.canonical if rep else None,
                              cfg.calibration_include_label)
        vote_ok = is_correct(ens.final_answer, it.gold, cfg, labels)  # type: ignore[arg-type]
        strong_ok = is_correct(strong.final_answer, it.gold, cfg, labels) if strong.final_answer is not None \
            else None  # type: ignore[arg-type]
        obs.append(CalibrationObservation(key, vote_ok, strong_ok))

    await asyncio.gather(*(one(it) for it in chosen))
    return build_table(obs), {"items": len(chosen), "used": len(obs), "skipped_incomplete": skipped}
