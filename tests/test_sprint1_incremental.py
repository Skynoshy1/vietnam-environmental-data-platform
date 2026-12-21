"""Offline unit tests for Sprint 1 watermark, lookback window, and idempotent upsert."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.processing.incremental import (
    compute_lookback_start,
    compute_watermark,
    upsert_records,
)


def test_compute_watermark_returns_max_utc() -> None:
    wm = compute_watermark(
        [
            "2025-01-01T00:00:00+00:00",
            "2025-01-30T23:00:00Z",
            "2025-01-15T12:00:00+00:00",
        ]
    )
    assert wm == datetime(2025, 1, 30, 23, 0, tzinfo=timezone.utc)


def test_compute_watermark_empty() -> None:
    assert compute_watermark([]) is None


def test_compute_lookback_start_default_48h() -> None:
    start = compute_lookback_start("2025-01-30T23:00:00+00:00", lookback_hours=48)
    assert start == datetime(2025, 1, 28, 23, 0, tzinfo=timezone.utc)


def test_compute_lookback_start_negative_raises() -> None:
    with pytest.raises(ValueError):
        compute_lookback_start("2025-01-30T23:00:00+00:00", lookback_hours=-1)


def test_upsert_records_idempotent_rerun_and_late_arrival() -> None:
    existing = [
        {"location_id": "LOC-001", "timestamp_utc": "2025-01-27T00:00:00+00:00", "temperature_2m": 15.0},
        {"location_id": "LOC-001", "timestamp_utc": "2025-01-29T12:00:00+00:00", "temperature_2m": 18.0},
        {"location_id": "LOC-001", "timestamp_utc": "2025-01-30T23:00:00+00:00", "temperature_2m": 19.0},
    ]
    watermark = compute_watermark(r["timestamp_utc"] for r in existing)
    lookback_start = compute_lookback_start(watermark, lookback_hours=48)

    # Incoming contains:
    # - 1 stale record before lookback window (should be ignored)
    # - 1 revised record inside 48h lookback window (should overwrite)
    # - 1 duplicate of existing latest (should not duplicate)
    # - 1 brand new record (should insert)
    incoming = [
        {"location_id": "LOC-001", "timestamp_utc": "2025-01-27T00:00:00+00:00", "temperature_2m": 99.0},
        {"location_id": "LOC-001", "timestamp_utc": "2025-01-29T12:00:00+00:00", "temperature_2m": 18.5},
        {"location_id": "LOC-001", "timestamp_utc": "2025-01-30T23:00:00+00:00", "temperature_2m": 19.0},
        {"location_id": "LOC-001", "timestamp_utc": "2025-01-31T00:00:00+00:00", "temperature_2m": 17.5},
    ]

    first_run = upsert_records(existing, incoming, lookback_start=lookback_start)
    second_run = upsert_records(first_run, incoming, lookback_start=lookback_start)

    assert len(first_run) == 4
    assert len(second_run) == 4
    assert first_run == second_run
    by_ts = {r["timestamp_utc"]: r["temperature_2m"] for r in second_run}
    assert by_ts["2025-01-27T00:00:00+00:00"] == 15.0  # untouched (outside 48h window)
    assert by_ts["2025-01-29T12:00:00+00:00"] == 18.5  # updated (inside 48h window)
    assert by_ts["2025-01-31T00:00:00+00:00"] == 17.5  # inserted
