"""Experiment lifecycle: create, run in the background, persist results, export."""
from __future__ import annotations

import asyncio
import csv
import io
import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.redaction import redact
from app.db import models as m
from app.db.session import session_scope
from app.experiments import calibration as cal
from app.experiments.cache import CachingProviderManager, DBResponseStore
from app.experiments.datasets import DatasetError, load_dataset, user_data_dir
from app.experiments.runner import ExperimentConfig, ItemResult, build_calibration, run_experiment
from app.orchestration.strategies.base import ConfigurationError
from app.providers.manager import ProviderManager
from app.services.config_store import load_registry
from app.services.persistence import _call_rows

log = get_logger("experiments")
_TASKS: dict[str, asyncio.Task] = {}
_CANCEL: dict[str, asyncio.Event] = {}
CAL_STATUS: dict[str, dict] = {}


def _providers(base: ProviderManager, use_cache: bool, user_id: str) -> ProviderManager:
    return CachingProviderManager(base, DBResponseStore(user_id)) if use_cache else base


async def create_experiment(session: AsyncSession, user_id: str, cfg: ExperimentConfig) -> m.Experiment:
    info, _ = load_dataset(user_data_dir(user_id), cfg.dataset_sha)
    exp = m.Experiment(user_id=user_id, name=cfg.name, dataset_name=info.name, dataset_sha256=info.sha256,
                       strategy_id=cfg.strategy, config=cfg.model_dump(mode="json"), seed=cfg.seed,
                       status="pending")
    session.add(exp)
    await session.commit()
    return exp


def start_many(experiment_ids: list[str], manager: ProviderManager) -> None:
    """Run experiments one after another. In a strategy comparison this lets later strategies reuse
    the model responses recorded by earlier ones instead of paying for identical calls twice."""
    for eid in experiment_ids:
        _CANCEL[eid] = asyncio.Event()

    async def chain() -> None:
        for eid in experiment_ids:
            await execute(eid, manager)

    task = asyncio.create_task(chain())
    for eid in experiment_ids:
        _TASKS[eid] = task


def start(experiment_id: str, manager: ProviderManager) -> None:
    start_many([experiment_id], manager)


def cancel(experiment_id: str) -> bool:
    ev = _CANCEL.get(experiment_id)
    if ev is None:
        return False
    ev.set()
    return True


async def mark_interrupted() -> None:
    """Experiments left 'running' by a previous process cannot be resumed; say so honestly."""
    async with session_scope() as s:
        await s.execute(update(m.Experiment).where(m.Experiment.status.in_(["running", "pending"]))
                        .values(status="failed", summary={"error": "Interrupted by server restart"}))
        await s.commit()


async def _set(experiment_id: str, **values) -> None:
    async with session_scope() as s:
        await s.execute(update(m.Experiment).where(m.Experiment.id == experiment_id).values(**values))
        await s.commit()


async def execute(experiment_id: str, manager: ProviderManager) -> None:
    ev = _CANCEL.get(experiment_id)
    if ev is not None and ev.is_set():  # cancelled while still queued
        await _set(experiment_id, status="cancelled", summary={"items_run": 0, "stopped_reason": "cancelled"})
        _TASKS.pop(experiment_id, None)
        _CANCEL.pop(experiment_id, None)
        return
    try:
        async with session_scope() as s:
            exp = await s.get(m.Experiment, experiment_id)
            if exp is None:
                return
            cfg = ExperimentConfig(**exp.config)
            user_id = exp.user_id
            registry = await load_registry(s, user_id)
            calibration = None
            if cfg.strategy == "calibrated_deo":
                if not cfg.calibration_id:
                    raise ConfigurationError("Calibrated DEO needs a calibration_id (a calibration table).")
                calibration = await cal.load_calibration_table(s, user_id, cfg.calibration_id)
                if not calibration:
                    raise ConfigurationError("No calibration table found for that calibration_id.")
        _, items = load_dataset(user_data_dir(user_id), cfg.dataset_sha)
        await _set(experiment_id, status="running", summary={"progress": {"done": 0}})
        done = 0

        async def on_item(r: ItemResult) -> None:
            nonlocal done
            async with session_scope() as s:
                o = r.outcome
                row = m.ExperimentResult(
                    experiment_id=experiment_id, item_index=r.item.index, query=r.item.query,
                    gold=r.item.gold, final_answer=r.final_answer, correct=r.correct,
                    cheap_correct=r.cheap_correct, escalated=bool(o and o.escalated),
                    agreement_pattern=o.agreement_pattern if o else None, agreed=o.agreed if o else None,
                    vote_share=r.vote_share, cost_amount=r.cost.amount if r.cost else None,
                    cost_kind=r.cost.kind.value if r.cost else None, n_calls=len(o.calls) if o else 0,
                    latency_ms=None if (o and any(c.result.cached for c in o.calls)) else (o.total_latency_ms if o else None),
                    error=r.error)  # wall-clock of a cache replay is not a latency measurement
                s.add(row)
                await s.flush()
                if o:
                    s.add_all(_call_rows(o, None, row.id))
                await s.commit()
            done += 1
            await _set(experiment_id, summary={"progress": {"done": done}})

        out = await run_experiment(cfg, items, _providers(manager, cfg.use_cache, user_id), registry, calibration,
                                   on_item, _CANCEL.get(experiment_id))
        status = {"cancelled": "cancelled", "budget": "stopped_budget"}.get(out.stopped_reason or "", "completed")
        await _set(experiment_id, status=status, summary=out.summary)
    except (ConfigurationError, DatasetError) as e:
        await _set(experiment_id, status="failed", summary={"error": str(e)})
    except Exception as e:  # noqa: BLE001
        log.error("experiment_failed", id=experiment_id, error_type=type(e).__name__, detail=redact(str(e)))
        await _set(experiment_id, status="failed", summary={"error": "Unexpected error; see server logs"})
    finally:
        _TASKS.pop(experiment_id, None)
        _CANCEL.pop(experiment_id, None)


# ---------------- calibration ----------------
def cal_key(user_id: str, sha: str) -> str:
    return f"{user_id}:{sha}"


def start_calibration(cfg: ExperimentConfig, user_id: str, manager: ProviderManager) -> None:
    sha = cfg.dataset_sha
    ck = cal_key(user_id, sha)
    CAL_STATUS[ck] = {"status": "running", "done": 0, "total": None, "stats": None, "error": None}

    async def job():
        try:
            async with session_scope() as s:
                registry = await load_registry(s, user_id)
            _, items = load_dataset(user_data_dir(user_id), sha)

            async def progress(done: int, total: int):
                CAL_STATUS[ck].update(done=done, total=total)
            table, stats = await build_calibration(cfg, items, _providers(manager, cfg.use_cache, user_id),
                                                   registry, progress)
            async with session_scope() as s:
                await cal.store_table(s, user_id, sha, table)
            CAL_STATUS[ck].update(status="completed", stats=stats)
        except (ConfigurationError, DatasetError) as e:
            CAL_STATUS[ck].update(status="failed", error=str(e))
        except Exception as e:  # noqa: BLE001
            log.error("calibration_failed", error_type=type(e).__name__, detail=redact(str(e)))
            CAL_STATUS[ck].update(status="failed", error="Unexpected error; see server logs")

    asyncio.create_task(job())


# ---------------- export ----------------
def _safe_cell(v):
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v  # neutralise spreadsheet formula injection
    return v


RESULT_COLUMNS = ["item_index", "query", "gold", "final_answer", "correct", "cheap_correct", "escalated",
                  "agreement_pattern", "agreed", "vote_share", "cost_usd", "cost_kind", "n_calls",
                  "latency_ms", "error"]


def result_dict(r: m.ExperimentResult) -> dict:
    return {"item_index": r.item_index, "query": r.query, "gold": r.gold, "final_answer": r.final_answer,
            "correct": r.correct, "cheap_correct": r.cheap_correct, "escalated": r.escalated,
            "agreement_pattern": r.agreement_pattern, "agreed": r.agreed, "vote_share": r.vote_share,
            "cost_usd": r.cost_amount, "cost_kind": r.cost_kind, "n_calls": r.n_calls,
            "latency_ms": r.latency_ms, "error": r.error}


async def results_for(session: AsyncSession, experiment_id: str, offset=0, limit=100000) -> list[m.ExperimentResult]:
    q = (select(m.ExperimentResult).where(m.ExperimentResult.experiment_id == experiment_id)
         .order_by(m.ExperimentResult.item_index).offset(offset).limit(limit))
    return list((await session.execute(q)).scalars())


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=RESULT_COLUMNS)
    w.writeheader()
    for r in rows:
        w.writerow({k: _safe_cell(v) for k, v in r.items()})
    return buf.getvalue()


def new_group_id() -> str:
    return uuid.uuid4().hex[:12]
