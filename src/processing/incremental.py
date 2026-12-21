"""Reusable watermark calculation, lookback window, and idempotent upsert helpers."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any


def parse_utc_timestamp(value: str | datetime) -> datetime:
    """Parse an ISO-8601 string or datetime into a timezone-aware UTC datetime."""
    if isinstance(value, datetime):
        dt = value
    else:
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_watermark(timestamps: Iterable[str | datetime]) -> datetime | None:
    """Return the maximum UTC timestamp across records, or None if empty."""
    parsed = [parse_utc_timestamp(ts) for ts in timestamps]
    return max(parsed) if parsed else None


def compute_lookback_start(
    watermark: str | datetime | None,
    lookback_hours: int = 48,
) -> datetime | None:
    """Return watermark minus lookback_hours for safe late-arriving data reloads."""
    if lookback_hours < 0:
        raise ValueError("lookback_hours must be non-negative")
    if watermark is None:
        return None
    return parse_utc_timestamp(watermark) - timedelta(hours=lookback_hours)


def upsert_records(
    existing: Sequence[dict[str, Any]],
    incoming: Sequence[dict[str, Any]],
    unique_key: tuple[str, ...] = ("location_id", "timestamp_utc"),
    lookback_start: datetime | None = None,
    timestamp_field: str = "timestamp_utc",
) -> list[dict[str, Any]]:
    """Idempotently merge incoming records into existing records by unique_key.

    If ``lookback_start`` is provided, only incoming records with
    ``timestamp_field >= lookback_start`` are applied (simulating a safe
    incremental window reload for late-arriving data). Matching keys in
    ``incoming`` overwrite ``existing`` without creating duplicates.
    """
    merged: dict[tuple[Any, ...], dict[str, Any]] = {}

    for row in existing:
        key = tuple(row[col] for col in unique_key)
        merged[key] = dict(row)

    for row in incoming:
        if lookback_start is not None:
            row_ts = parse_utc_timestamp(row[timestamp_field])
            if row_ts < lookback_start:
                continue
        key = tuple(row[col] for col in unique_key)
        merged[key] = dict(row)

    return sorted(
        merged.values(),
        key=lambda r: tuple(r[col] for col in unique_key),
    )
