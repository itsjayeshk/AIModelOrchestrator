"""Timestamps leave the API as explicit UTC. SQLite hands back naive datetimes (stored in UTC),
which browsers would otherwise read as local time."""
from datetime import UTC, datetime


def iso_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat()
