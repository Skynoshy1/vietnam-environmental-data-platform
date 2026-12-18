"""Snapshot comparison and fail-closed reconciliation helpers."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def weather_content_hash(payload: dict[str, Any], variable_names: list[str]) -> str:
    """Hash timestamps and selected weather arrays, excluding volatile envelope metadata."""
    hourly = payload.get("hourly", {})
    stable = {"time": hourly.get("time"), **{name: hourly.get(name) for name in sorted(variable_names)}}
    body = json.dumps(stable, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def compare_snapshots(previous: dict[str, Any] | None, candidate: dict[str, Any], variable_names: list[str]) -> dict[str, Any]:
    if previous is None:
        return {"comparison": "FIRST_SNAPSHOT", "selected_version_change": False, "requires_explicit_selection": False}
    previous_hash, candidate_hash = previous.get("raw_sha256"), candidate.get("raw_sha256")
    same_bytes = bool(previous_hash and candidate_hash and previous_hash == candidate_hash)
    old_content = previous.get("weather_content_sha256")
    new_content = candidate.get("weather_content_sha256")
    if not old_content and previous.get("payload") is not None:
        old_content = weather_content_hash(previous["payload"], variable_names)
    if not new_content and candidate.get("payload") is not None:
        new_content = weather_content_hash(candidate["payload"], variable_names)
    same_weather = old_content is not None and new_content is not None and old_content == new_content
    return {
        "comparison": "IDENTICAL_BYTES" if same_bytes else "SAME_WEATHER_CONTENT" if same_weather else "WEATHER_CONTENT_CHANGED" if old_content and new_content else "CONTENT_UNDETERMINED",
        "raw_bytes_identical": same_bytes,
        "raw_byte_identity_known": bool(previous_hash and candidate_hash),
        "weather_content_identical": same_weather,
        "selected_version_change": False,
        "requires_explicit_selection": not same_bytes and not same_weather,
    }


def reconcile_partitions(expected_ids: set[str], observed: dict[str, dict[str, Any]]) -> dict[str, Any]:
    expected = set(expected_ids)
    actual = set(observed)
    return {
        "expected_partition_count": len(expected),
        "observed_partition_count": len(actual),
        "missing_partition_ids": sorted(expected - actual),
        "unexpected_partition_ids": sorted(actual - expected),
        "states": {state: sorted(key for key, value in observed.items() if value.get("state") == state) for state in ("COMPLETED", "FAILED", "PENDING", "QUARANTINED", "DEFERRED")},
        "counts_reconcile": expected == actual,
    }
