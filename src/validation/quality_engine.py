"""Rule-based validation of Open-Meteo hourly JSON responses."""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any


def expected_timestamps(start: date, end_inclusive: date) -> list[str]:
    current = datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc)
    end = datetime.combine(end_inclusive + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    values = []
    while current < end:
        values.append(f"{current.year:04d}-{current.month:02d}-{current.day:02d}T{current.hour:02d}:{current.minute:02d}")
        current += timedelta(hours=1)
    return values


def validate_response(body: bytes, start: date, end_inclusive: date, variables: dict[str, dict[str, Any]], null_policy: dict[str, Any], expected_units: dict[str, str], null_threshold_overrides: dict[str, float] | None = None, requested_coordinates: tuple[float, float] | None = None, expected_model: str | None = None, quality_policy_version: str | None = None, quality_policy_sha256: str | None = None, spatial_policy: dict[str, Any] | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"status": "FAIL", "checks": {}, "errors": [], "metrics": {}, "quality_policy_version": quality_policy_version, "quality_policy_sha256": quality_policy_sha256}
    def not_evaluated(reason: str, rule_ids: tuple[str, ...]) -> None:
        for rule_id in rule_ids:
            result["checks"][rule_id] = "NOT_EVALUATED"
            result["metrics"].setdefault("not_evaluated_reasons", {})[rule_id] = reason

    if not isinstance(expected_units, dict) or set(expected_units) != set(variables) or any(not isinstance(unit, str) or not unit for unit in expected_units.values()):
        result["checks"]["DQ-008"] = "FAIL"
        result["errors"].append({"code": "DQ_UNIT_MISMATCH", "rule_id": "DQ-008", "expected": "complete expected_units mapping", "observed": expected_units, "root_cause_status": "UNDETERMINED"})
        not_evaluated("expected units invalid", tuple(f"DQ-{number:03}" for number in range(1, 8)) + ("DQ-009", "DQ-011"))
        return result
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        result["checks"]["DQ-001"] = "FAIL"
        result["errors"].append({"code": "DQ_JSON_INVALID", "rule_id": "DQ-001", "exception_type": type(exc).__name__, "root_cause_status": "UNDETERMINED"})
        not_evaluated("invalid JSON", tuple(f"DQ-{number:03}" for number in range(2, 13)))
        return result
    result["checks"]["DQ-001"] = "PASS"
    if not isinstance(payload, dict):
        result["checks"]["DQ-002"] = "FAIL"
        result["errors"].append({"code": "DQ_SCHEMA_UNEXPECTED", "rule_id": "DQ-002", "observed": type(payload).__name__, "root_cause_status": "UNDETERMINED"})
        not_evaluated("response root is not an object", tuple(f"DQ-{number:03}" for number in range(3, 13)))
        return result
    required = {"latitude", "longitude", "elevation", "utc_offset_seconds", "timezone", "hourly", "hourly_units"}
    missing = required - payload.keys()
    errors = result["errors"]
    if missing:
        result["checks"]["DQ-002"] = "FAIL"
        errors.append({"code": "DQ_FIELDS_MISSING", "rule_id": "DQ-002", "observed": sorted(missing), "root_cause_status": "UNDETERMINED"})
        not_evaluated("required envelope fields missing", tuple(f"DQ-{number:03}" for number in range(3, 13)))
        return result
    hourly, units = payload["hourly"], payload["hourly_units"]
    metadata_ok = (
        isinstance(hourly, dict) and isinstance(units, dict)
        and all(isinstance(payload.get(key), (int, float)) and not isinstance(payload.get(key), bool) and math.isfinite(payload[key]) for key in ("latitude", "longitude"))
        and -90 <= payload["latitude"] <= 90 and -180 <= payload["longitude"] <= 180
        and (payload["elevation"] is None or isinstance(payload["elevation"], (int, float)) and not isinstance(payload["elevation"], bool) and math.isfinite(payload["elevation"]))
        and isinstance(payload["utc_offset_seconds"], int) and not isinstance(payload["utc_offset_seconds"], bool)
        and isinstance(payload["timezone"], str)
        and all(isinstance(key, str) and isinstance(value, str) for key, value in units.items())
    )
    if not metadata_ok:
        result["checks"]["DQ-002"] = "FAIL"
        errors.append({"code": "DQ_SCHEMA_UNEXPECTED", "rule_id": "DQ-002", "root_cause_status": "UNDETERMINED"})
        not_evaluated("response envelope types invalid", tuple(f"DQ-{number:03}" for number in range(3, 13)))
        return result
    expected_hourly_keys = {"time", *variables}
    unit_variable_keys = set(units) - {"time"}
    time_unit_ok = ("time" not in units) or (isinstance(units.get("time"), str) and bool(units.get("time", "").strip()))
    result["checks"]["DQ-002"] = "PASS" if set(hourly) == expected_hourly_keys and unit_variable_keys == set(variables) and time_unit_ok else "FAIL"
    if result["checks"]["DQ-002"] == "FAIL":
        errors.append({"code": "DQ_SCHEMA_UNEXPECTED", "rule_id": "DQ-002", "expected_hourly_fields": sorted(expected_hourly_keys), "observed_hourly_fields": sorted(hourly), "expected_unit_fields": sorted(variables), "observed_unit_fields": sorted(units), "root_cause_status": "UNDETERMINED"})
    times = hourly.get("time")
    if not isinstance(times, list) or any(not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", value) for value in (times if isinstance(times, list) else [])):
        result["checks"]["DQ-003"] = "FAIL"
        errors.append({"code": "DQ_TIMESTAMP_MISSING", "rule_id": "DQ-003", "observed": "time must be a list of ISO UTC hour strings", "root_cause_status": "UNDETERMINED"})
        times = []
    else:
        try:
            for stamp in times:
                datetime.strptime(stamp, "%Y-%m-%dT%H:%M")
            wanted, observed = expected_timestamps(start, end_inclusive), list(times)
            missing_times, unexpected = sorted(set(wanted) - set(observed)), sorted(set(observed) - set(wanted))
            result["metrics"].update({"expected_timestamp_count": len(wanted), "actual_timestamp_count": len(times), "unique_timestamp_count": len(set(times)), "missing_timestamp_count": len(missing_times), "unexpected_timestamp_count": len(unexpected)})
            result["checks"]["DQ-003"] = "PASS" if not missing_times and not unexpected else "FAIL"
            if missing_times or unexpected:
                errors.append({"code": "DQ_TIMESTAMP_MISSING", "rule_id": "DQ-003", "expected": len(wanted), "observed": len(times), "missing_examples": missing_times[:5], "unexpected_examples": unexpected[:5], "root_cause_status": "UNDETERMINED"})
        except ValueError as exc:
            result["checks"]["DQ-003"] = "FAIL"
            errors.append({"code": "DQ_TIMESTAMP_MISSING", "rule_id": "DQ-003", "exception_type": type(exc).__name__, "root_cause_status": "UNDETERMINED"})
            times = []
    duplicates = [value for value, count in Counter(times).items() if count > 1]
    result["checks"]["DQ-004"] = "PASS" if not duplicates else "FAIL"
    if duplicates:
        errors.append({"code": "DQ_TIMESTAMP_DUPLICATE", "rule_id": "DQ-004", "observed": duplicates[:5], "root_cause_status": "UNDETERMINED"})
    expected_count = len(expected_timestamps(start, end_inclusive))
    result["metrics"].update({"null_counts": {}, "null_ratios": {}})
    overrides = null_threshold_overrides or {}
    null_fail, null_warning = False, False
    arrays_ok, numeric_ok = True, True
    unit_ok = True
    for name, metadata in variables.items():
        values = hourly.get(name)
        if not isinstance(values, list):
            arrays_ok = numeric_ok = False
            errors.append({"code": "DQ_ARRAY_LENGTH", "rule_id": "DQ-006", "field": name, "expected": len(times), "observed": None, "root_cause_status": "UNDETERMINED"})
            unit_ok = unit_ok and units.get(name) == expected_units[name]
            continue
        if len(values) != len(times):
            arrays_ok = False
            errors.append({"code": "DQ_ARRAY_LENGTH", "rule_id": "DQ-006", "field": name, "expected": len(times), "observed": len(values), "root_cause_status": "UNDETERMINED"})
        null_count = sum(value is None for value in values)
        ratio = null_count / expected_count if expected_count else 0.0
        result["metrics"]["null_counts"][name], result["metrics"]["null_ratios"][name] = null_count, ratio
        threshold = float(overrides.get(name, null_policy["warning_max_ratio"]))
        if null_count:
            null_warning = True
            null_fail = null_fail or ratio > threshold
            errors.append({"code": "DQ_NULL_VALUES", "rule_id": "DQ-005", "field": name, "expected": 0, "observed": null_count, "ratio": ratio, "root_cause_status": "UNDETERMINED"})
        low, high = metadata.get("physical_min"), metadata.get("physical_max")
        for index, value in enumerate(values):
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                numeric_ok = False
                errors.append({"code": "DQ_NUMERIC_TYPE", "rule_id": "DQ-007", "field": name, "index": index, "observed": type(value).__name__, "root_cause_status": "UNDETERMINED"})
                break
            if low is not None and value < low or high is not None and value > high:
                numeric_ok = False
                errors.append({"code": "DQ_VALUE_RANGE", "rule_id": "DQ-007", "field": name, "index": index, "expected": [low, high], "observed": value, "root_cause_status": "UNDETERMINED"})
                break
        if units.get(name) != expected_units[name]:
            unit_ok = False
            errors.append({"code": "DQ_UNIT_MISMATCH", "rule_id": "DQ-008", "field": name, "expected": expected_units[name], "observed": units.get(name), "root_cause_status": "UNDETERMINED"})
    result["checks"].update({"DQ-005": "FAIL" if null_fail else "WARNING" if null_warning else "PASS", "DQ-006": "PASS" if arrays_ok else "FAIL", "DQ-007": "PASS" if numeric_ok else "FAIL", "DQ-008": "PASS" if unit_ok else "FAIL"})
    timezone_ok = payload["timezone"] in {"UTC", "GMT", "Etc/UTC"} and payload["utc_offset_seconds"] == 0
    model = payload.get("model")
    model_ok = model is None or isinstance(model, str) and (expected_model is None or model == expected_model)
    result["metrics"]["provider_model_confirmed"] = isinstance(model, str) and bool(model)
    result["metrics"]["provider_model"] = model if isinstance(model, str) else None
    result["checks"]["DQ-009"] = "PASS" if timezone_ok and model_ok else "FAIL"
    if not timezone_ok:
        errors.append({"code": "DQ_TIMEZONE_INVALID", "rule_id": "DQ-009", "expected": "UTC / offset 0", "observed": {"timezone": payload.get("timezone"), "utc_offset_seconds": payload.get("utc_offset_seconds")}, "root_cause_status": "UNDETERMINED"})
    if not model_ok:
        errors.append({"code": "DQ_SCHEMA_UNEXPECTED", "rule_id": "DQ-009", "expected_model": expected_model, "provider_model": model, "root_cause_status": "UNDETERMINED"})
    spatial_status = "NOT_EVALUATED"
    if requested_coordinates is not None:
        distance = spatial_difference_km(requested_coordinates, (payload["latitude"], payload["longitude"]))
        if spatial_policy is not None:
            pass_max = float(spatial_policy["pass_max_distance_km"])
            warning_max = float(spatial_policy["warning_max_distance_km"])
            spatial_status = "PASS" if distance <= pass_max else "WARNING" if distance <= warning_max else "FAIL"
            result["metrics"].update({"requested_returned_distance_km": distance, "spatial_threshold_status": "APPROVED_THRESHOLD", "spatial_policy": dict(spatial_policy)})
            if spatial_status == "FAIL":
                errors.append({"code": "DQ_SPATIAL_INVALID", "rule_id": "DQ-011", "expected": f"distance <= {warning_max} km", "observed": distance, "root_cause_status": "UNDETERMINED"})
        else:
            result["metrics"].update({"requested_returned_distance_km": distance, "spatial_threshold_status": "PENDING_EVIDENCE"})
    result["checks"]["DQ-011"] = spatial_status
    if result["checks"]["DQ-002"] == "FAIL":
        result["checks"]["DQ-012"] = "NOT_EVALUATED"
        result["metrics"].setdefault("not_evaluated_reasons", {})["DQ-012"] = "manifest validation is a separate integrity step"
    else:
        result["checks"]["DQ-012"] = "NOT_EVALUATED"
        result["metrics"].setdefault("not_evaluated_reasons", {})["DQ-012"] = "manifest validation is a separate integrity step"
    evaluated = [value for value in result["checks"].values() if value != "NOT_EVALUATED"]
    result["status"] = "FAIL" if "FAIL" in evaluated else "WARNING" if "WARNING" in evaluated else "PASS" if evaluated and all(value == "PASS" for value in evaluated) else "NOT_EVALUATED"
    return result


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _is_valid_metadata_value(value: Any) -> bool:
    if value is None or isinstance(value, (bool, list, dict)):
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


_METADATA_SCHEMA: dict[str, tuple[type, Any]] = {
    "source_id": (str, None), "provider": (str, None), "batch_id": (str, None),
    "logical_partition_id": (str, None), "location_id": (str, None),
    "requested_model": (str, None), "requested_start_date": (str, re.compile(r"^\d{4}-\d{2}-\d{2}$")),
    "requested_end_date": (str, re.compile(r"^\d{4}-\d{2}-\d{2}$")),
    "extracted_at_utc": (str, re.compile(r"^\d{4}-\d{2}-\d{2}T")),
    "extraction_started_at_utc": (str, re.compile(r"^\d{4}-\d{2}-\d{2}T")),
    "extraction_completed_at_utc": (str, re.compile(r"^\d{4}-\d{2}-\d{2}T")),
    "execution_status": (str, None), "data_quality_status": (str, None),
    "quality_policy_version": (str, None), "quality_policy_sha256": (str, re.compile(r"^[0-9a-f]{64}$")),
    "configuration_sha256": (str, re.compile(r"^[0-9a-f]{64}$")), "license": (str, None),
    "source_reference": (str, None), "raw_file": (str, None), "raw_file_relative_path": (str, None),
    "raw_sha256": (str, re.compile(r"^[0-9a-f]{64}$")),
    "http_status": (int, None), "attempt_count": (int, None), "retry_count": (int, None),
    "raw_file_size_bytes": (int, None), "expected_timestamp_count": (int, None),
    "actual_timestamp_count": (int, None), "unique_timestamp_count": (int, None),
    "missing_timestamp_count": (int, None), "duplicate_timestamp_count": (int, None),
    "request_duration_seconds": ((int, float), None), "response_received": (bool, None),
    "request_parameters": (dict, None), "requested_coordinates": (dict, None),
    "returned_coordinates": (dict, None), "response_units": (dict, None), "attempts": (list, None),
    "error_references": (list, None), "null_counts_by_variable": (dict, None),
    "null_ratios_by_variable": (dict, None),
}


def _metadata_field_valid(field: str, value: Any) -> bool:
    schema = _METADATA_SCHEMA.get(field)
    if schema is None or value is None:
        return False
    expected_type, domain = schema
    if isinstance(value, bool) and expected_type in (int, float, (int, float)):
        return False
    if not isinstance(value, expected_type):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value < 0 and field not in {"http_status"}:
        return False
    if field == "http_status" and not 100 <= value <= 599:
        return False
    if field in {"attempt_count"} and value < 1:
        return False
    if isinstance(domain, re.Pattern) and not domain.match(value):
        return False
    if isinstance(value, str) and not value.strip():
        return False
    if field == "execution_status" and value not in {"RESPONSE_CAPTURED", "FAILED", "DEFERRED"}:
        return False
    if field == "data_quality_status" and value not in {"PASS", "WARNING", "FAIL", "NOT_EVALUATED"}:
        return False
    if field in {"requested_start_date", "requested_end_date"}:
        try:
            date.fromisoformat(value)
        except ValueError:
            return False
    return True


def validate_integrity_and_provenance(raw: bytes, expected_sha256: str, manifest: dict[str, Any], required_metadata: set[str]) -> dict[str, Any]:
    actual_hash = sha256_bytes(raw)
    checksum_ok = bool(expected_sha256) and actual_hash == expected_sha256 and manifest.get("raw_sha256") == actual_hash and manifest.get("raw_file_size_bytes") == len(raw)
    missing = sorted(key for key in required_metadata if key not in manifest or not _metadata_field_valid(key, manifest.get(key)))
    return {"checks": {"DQ-010": "PASS" if checksum_ok else "FAIL", "DQ-012": "PASS" if not missing else "FAIL"}, "errors": ([{"code": "DQ_CHECKSUM_MISMATCH", "rule_id": "DQ-010", "expected": expected_sha256, "observed": actual_hash, "root_cause_status": "UNDETERMINED"}] if not checksum_ok else []) + ([{"code": "DQ_METADATA_MISSING", "rule_id": "DQ-012", "observed": missing, "root_cause_status": "UNDETERMINED"}] if missing else [])}


def spatial_difference_km(requested: tuple[float, float], returned: tuple[float, float]) -> float:
    """Haversine distance (diagnostic only; no approval threshold is configured)."""
    from math import asin, cos, radians, sin, sqrt
    lat1, lon1 = map(radians, requested)
    lat2, lon2 = map(radians, returned)
    delta_lat, delta_lon = lat2 - lat1, lon2 - lon1
    value = sin(delta_lat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(delta_lon / 2) ** 2
    return 6371.0088 * 2 * asin(sqrt(value))
