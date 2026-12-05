"""Calibration tables derived ONLY from labelled observations. Nothing is ever defaulted."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.orchestration.types import CalibrationEntry


@dataclass(frozen=True)
class CalibrationObservation:
    pattern_key: str
    vote_correct: bool
    strong_correct: bool | None  # None when the strong model failed / was not queried


def build_table(obs: list[CalibrationObservation]) -> dict[str, CalibrationEntry]:
    """Per pattern: n, vote accuracy, and strong accuracy computed on the same queries."""
    groups: dict[str, list[CalibrationObservation]] = defaultdict(list)
    for o in obs:
        groups[o.pattern_key].append(o)
    table: dict[str, CalibrationEntry] = {}
    for key, items in groups.items():
        strong = [o.strong_correct for o in items if o.strong_correct is not None]
        table[key] = CalibrationEntry(
            n=len(items),
            vote_accuracy=sum(o.vote_correct for o in items) / len(items),
            strong_accuracy=(sum(strong) / len(strong)) if strong else None)
    return table


async def store_table(session: AsyncSession, user_id: str, dataset_sha: str,
                      table: dict[str, CalibrationEntry]) -> None:
    await session.execute(delete(m.CalibrationPattern).where(
        m.CalibrationPattern.user_id == user_id,
        m.CalibrationPattern.calibration_dataset_sha256 == dataset_sha))
    for key, e in table.items():
        session.add(m.CalibrationPattern(user_id=user_id, calibration_dataset_sha256=dataset_sha, pattern=key, n=e.n,
                                         vote_accuracy=e.vote_accuracy, strong_accuracy=e.strong_accuracy))
    await session.commit()


async def load_calibration_table(session: AsyncSession, user_id: str,
                                 dataset_sha: str) -> dict[str, CalibrationEntry]:
    rows = (await session.execute(select(m.CalibrationPattern).where(
        m.CalibrationPattern.user_id == user_id,
        m.CalibrationPattern.calibration_dataset_sha256 == dataset_sha))).scalars()
    return {r.pattern: CalibrationEntry(n=r.n, vote_accuracy=r.vote_accuracy,
                                        strong_accuracy=r.strong_accuracy) for r in rows}
