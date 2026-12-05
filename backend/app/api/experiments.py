from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user, user_manager
from app.core.timeutil import iso_utc
from app.db import models as m
from app.db.session import get_session
from app.experiments import calibration as cal
from app.experiments import datasets as ds
from app.experiments import service
from app.experiments.datasets import user_data_dir
from app.experiments.runner import ExperimentConfig
from app.orchestration.strategies import ConfigurationError, get_strategy
from app.providers.manager import ProviderManager

router = APIRouter(tags=["experiments"])
UNBOUNDED_LIMIT = 200  # datasets larger than this need an explicit limit or budget


class DatasetBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    format: str = "jsonl"
    content: str = Field(min_length=1)


@router.post("/datasets")
async def upload_dataset(body: DatasetBody, user: m.User = Depends(current_user)):
    try:
        info = ds.save_dataset(user_data_dir(user.id), body.name, body.content, body.format)
    except ds.DatasetError as e:
        raise HTTPException(422, str(e)) from e
    return info.__dict__


@router.get("/datasets")
async def datasets(user: m.User = Depends(current_user)):
    return [i.__dict__ for i in ds.list_datasets(user_data_dir(user.id))]


@router.get("/datasets/{sha}")
async def dataset_preview(sha: str, n: int = 5, user: m.User = Depends(current_user)):
    try:
        info, items = ds.load_dataset(user_data_dir(user.id), sha)
    except ds.DatasetError as e:
        raise HTTPException(404, str(e)) from e
    return {**info.__dict__, "preview": [{"query": i.query, "answer": i.gold} for i in items[:min(n, 20)]]}


class ExperimentRequest(ExperimentConfig):
    strategy: str | None = None
    strategies: list[str] | None = None


def _validate(cfg: ExperimentConfig, n_items: int, mgr: ProviderManager) -> None:
    names = set(mgr.names())
    refs = list(cfg.cheap_models) + [r for r in (cfg.strong_model, cfg.direct_model) if r]
    bad = sorted({r.provider for r in refs} - names)
    if bad:
        raise HTTPException(422, f"Unknown provider(s): {', '.join(bad)}")
    try:
        get_strategy(cfg.strategy)
    except ConfigurationError as e:
        raise HTTPException(422, str(e)) from e
    if cfg.limit is None and cfg.max_budget_usd is None and n_items > UNBOUNDED_LIMIT:
        raise HTTPException(422, f"Dataset has {n_items} items. Set a limit or a max budget first: "
                                 "experiments call real, possibly paid, models.")


@router.post("/experiments", status_code=201)
async def create_experiments(body: ExperimentRequest, user: m.User = Depends(current_user),
                             mgr: ProviderManager = Depends(user_manager),
                             session: AsyncSession = Depends(get_session)):
    strategies = body.strategies or ([body.strategy] if body.strategy else [])
    if not strategies:
        raise HTTPException(422, "Provide strategy or strategies")
    try:
        info, _items = ds.load_dataset(user_data_dir(user.id), body.dataset_sha)
    except ds.DatasetError as e:
        raise HTTPException(422, str(e)) from e
    group = body.group_id or (service.new_group_id() if len(strategies) > 1 else None)
    base = body.model_dump(exclude={"strategy", "strategies"})
    created = []
    cfgs = []
    for sid in strategies:
        cfg = ExperimentConfig(**{**base, "strategy": sid, "group_id": group,
                                  "name": body.name if len(strategies) == 1 else f"{body.name} / {sid}"})
        _validate(cfg, info.n_items, mgr)
        cfgs.append(cfg)
    for cfg in cfgs:
        exp = await service.create_experiment(session, user.id, cfg)
        created.append(exp.id)
    service.start_many(created, mgr)
    return {"ids": created, "group_id": group}


async def _owned(session: AsyncSession, user: m.User, eid: str) -> m.Experiment | None:
    e = await session.get(m.Experiment, eid)
    return e if e is not None and e.user_id == user.id else None


def _brief(e: m.Experiment) -> dict:
    s = e.summary or {}
    return {"id": e.id, "name": e.name, "strategy": e.strategy_id, "status": e.status,
            "dataset_name": e.dataset_name, "dataset_sha256": e.dataset_sha256, "seed": e.seed,
            "group_id": (e.config or {}).get("group_id"), "created_at": iso_utc(e.created_at),
            "summary": s}


@router.get("/experiments")
async def list_experiments(user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(m.Experiment).where(m.Experiment.user_id == user.id)
                                  .order_by(m.Experiment.created_at.desc()))).scalars()
    return [_brief(e) for e in rows]


@router.get("/compare-experiments")
async def compare_experiments(a: str, b: str, seed: int = 0, user: m.User = Depends(current_user),
                              session: AsyncSession = Depends(get_session)):
    """Paired comparison of two finished runs (McNemar exact, bootstrap CI, regret, cost)."""
    from app.experiments.stats import compare_runs
    ea, eb = await _owned(session, user, a), await _owned(session, user, b)
    if ea is None or eb is None:
        raise HTTPException(404, "Experiment not found")
    if ea.dataset_sha256 != eb.dataset_sha256:
        raise HTTPException(422, "The two runs used different datasets; they cannot be paired.")
    ra = [service.result_dict(r) for r in await service.results_for(session, a)]
    rb = [service.result_dict(r) for r in await service.results_for(session, b)]
    return {"a": _brief(ea), "b": _brief(eb), **compare_runs(ra, rb, seed)}


@router.get("/experiments/{eid}")
async def get_experiment(eid: str, user: m.User = Depends(current_user),
                         session: AsyncSession = Depends(get_session)):
    e = await _owned(session, user, eid)
    if e is None:
        raise HTTPException(404, "Experiment not found")
    return {**_brief(e), "config": e.config}


@router.get("/experiments/{eid}/results")
async def experiment_results(eid: str, offset: int = 0, limit: int = 100,
                             user: m.User = Depends(current_user),
                             session: AsyncSession = Depends(get_session)):
    if await _owned(session, user, eid) is None:
        raise HTTPException(404, "Experiment not found")
    rows = await service.results_for(session, eid, max(0, offset), min(max(1, limit), 1000))
    return [service.result_dict(r) for r in rows]


@router.get("/experiments/{eid}/export")
async def export(eid: str, format: str = "json", user: m.User = Depends(current_user),
                 session: AsyncSession = Depends(get_session)):
    e = await _owned(session, user, eid)
    if e is None:
        raise HTTPException(404, "Experiment not found")
    rows = [service.result_dict(r) for r in await service.results_for(session, eid)]
    if format == "csv":
        return Response(service.to_csv(rows), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="experiment-{eid}.csv"'})
    if format != "json":
        raise HTTPException(422, "format must be json or csv")
    payload = {"experiment": {"id": e.id, "name": e.name, "strategy": e.strategy_id, "status": e.status,
                              "dataset_name": e.dataset_name, "dataset_sha256": e.dataset_sha256,
                              "seed": e.seed, "config": e.config, "created_at": iso_utc(e.created_at)},
               "summary": e.summary, "results": rows}
    return Response(json.dumps(payload, indent=2, default=str), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="experiment-{eid}.json"'})


@router.post("/experiments/{eid}/cancel")
async def cancel(eid: str, user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    if await _owned(session, user, eid) is None or not service.cancel(eid):
        raise HTTPException(409, "Experiment is not running")
    return {"ok": True}


@router.delete("/experiments/{eid}", status_code=204)
async def delete(eid: str, user: m.User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    e = await _owned(session, user, eid)
    if e is None:
        raise HTTPException(404, "Experiment not found")
    if e.status in ("running", "pending"):
        raise HTTPException(409, "Cancel the experiment before deleting it")
    await session.delete(e)
    await session.commit()


# ---- calibration ----
class CalibrationRequest(ExperimentRequest):
    pass


@router.post("/calibrations", status_code=202)
async def start_calibration(body: CalibrationRequest, user: m.User = Depends(current_user),
                            mgr: ProviderManager = Depends(user_manager)):
    try:
        info, _ = ds.load_dataset(user_data_dir(user.id), body.dataset_sha)
    except ds.DatasetError as e:
        raise HTTPException(422, str(e)) from e
    if info.n_labelled == 0:
        raise HTTPException(422, "Calibration needs a labelled dataset")
    cfg = ExperimentConfig(**{**body.model_dump(exclude={"strategy", "strategies"}), "strategy": "always_ensemble"})
    _validate(cfg, info.n_items, mgr)
    if cfg.strong_model is None or len(cfg.cheap_models) < 2:
        raise HTTPException(422, "Calibration needs >= 2 cheap models and a strong model")
    service.start_calibration(cfg, user.id, mgr)
    return {"dataset_sha": cfg.dataset_sha, "status": "running"}


@router.get("/calibrations/{sha}")
async def calibration_status(sha: str, user: m.User = Depends(current_user),
                             session: AsyncSession = Depends(get_session)):
    table = await cal.load_calibration_table(session, user.id, sha)
    st = service.CAL_STATUS.get(service.cal_key(user.id, sha), {"status": "idle" if not table else "completed"})
    return {"dataset_sha": sha, **st, "table": {k: v.model_dump() for k, v in table.items()}}
