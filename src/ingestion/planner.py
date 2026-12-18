"""Calendar-aware request planning with inclusive API date windows."""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any


@dataclass(frozen=True)
class RequestPlan:
    phase: str
    logical_partition_id: str
    location_id: str
    latitude: float
    longitude: float
    start_date: date
    end_date: date
    expected_timestamps: int


def hourly_positions(start: date, end_inclusive: date) -> int:
    if end_inclusive < start:
        raise ValueError("end date precedes start date")
    return ((end_inclusive - start).days + 1) * 24


def plan_phase(config: dict[str, Any], phase: str) -> list[RequestPlan]:
    locations = {item["location_id"]: item for item in config["locations"]}
    if phase == "monthly_pilot":
        cfg = config["phases"][phase]
        selected = cfg["locations"]
        periods = [(date.fromisoformat(cfg["start"]), date.fromisoformat(cfg["end"]))]
    elif phase == "historical_backfill":
        first = date.fromisoformat(config["date_range"]["start"])
        last = date.fromisoformat(config["date_range"]["end"])
        selected = config["phases"][phase]["locations"]
        periods: list[tuple[date, date]] = []
        year, month = first.year, first.month
        while (year, month) <= (last.year, last.month):
            month_start = date(year, month, 1)
            month_end = date(year, month, calendar.monthrange(year, month)[1])
            periods.append((max(first, month_start), min(last, month_end)))
            if month == 12:
                year, month = year + 1, 1
            else:
                month += 1
    elif phase in {"smoke_test", "multi_location_test"}:
        cfg = config["phases"][phase]
        first = date.fromisoformat(cfg["start"])
        last = first + timedelta(days=int(cfg["days"]) - 1)
        selected = cfg["locations"]
        periods = [(first, last)]
    else:
        raise ValueError(f"unsupported phase {phase!r}")
    plans = []
    for location_id in selected:
        location = locations[location_id]
        for start, end in periods:
            if phase in {"historical_backfill", "monthly_pilot"}:
                partition = f"{location_id}-{start:%Y-%m}"
            else:
                partition = f"{location_id}-{start:%Y%m%d}-{end:%Y%m%d}"
            plans.append(RequestPlan(phase, partition, location_id, float(location["latitude"]), float(location["longitude"]), start, end, hourly_positions(start, end)))
    return plans


def assert_gapless_non_overlapping(plans: list[RequestPlan]) -> None:
    by_location: dict[str, list[RequestPlan]] = {}
    for plan in plans:
        by_location.setdefault(plan.location_id, []).append(plan)
    for location_id, location_plans in by_location.items():
        ordered = sorted(location_plans, key=lambda item: item.start_date)
        for previous, current in zip(ordered, ordered[1:]):
            if current.start_date != previous.end_date + timedelta(days=1):
                raise ValueError(f"gap or overlap for {location_id}: {previous.end_date} then {current.start_date}")
