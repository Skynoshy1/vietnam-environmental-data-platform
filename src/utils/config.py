"""Strict YAML configuration loading and validation."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import yaml


class ConfigurationError(ValueError):
    """Invalid or incomplete project configuration."""


class _UniqueKeyLoader(yaml.SafeLoader):
    pass


def _construct_unique_mapping(loader: _UniqueKeyLoader, node: yaml.nodes.MappingNode, deep: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise ConfigurationError(f"duplicate YAML key: {key}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def load_yaml(path: str | Path, required_keys: set[str]) -> dict[str, Any]:
    file_path = Path(path)
    try:
        with file_path.open("r", encoding="utf-8") as stream:
            value = yaml.load(stream, Loader=_UniqueKeyLoader)
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigurationError(f"Cannot load YAML config {file_path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ConfigurationError(f"{file_path}: root must be a mapping")
    missing = required_keys - value.keys()
    if missing:
        raise ConfigurationError(f"{file_path}: missing required keys: {sorted(missing)}")
    return value


def reject_unknown(mapping: dict[str, Any], allowed: set[str], where: str) -> None:
    unknown = mapping.keys() - allowed
    if unknown:
        raise ConfigurationError(f"{where}: unknown fields: {sorted(unknown)}")


def load_project_config(path: str | Path) -> dict[str, Any]:
    cfg = load_yaml(path, {"schema_version", "source", "locations", "variables", "date_range", "phases", "storage", "limits", "quality", "scope_approval"})
    reject_unknown(cfg, {"schema_version", "source", "locations", "variables", "date_range", "phases", "storage", "limits", "quality", "scope_approval"}, "root")
    source = cfg["source"]
    if not isinstance(source, dict):
        raise ConfigurationError("source must be a mapping")
    reject_unknown(source, {"source_id", "provider", "endpoint", "access", "model", "granularity", "timezone", "response_format", "request_units", "license", "source_reference"}, "source")
    required_source = {"source_id", "provider", "endpoint", "access", "model", "granularity", "timezone", "response_format", "request_units", "license", "source_reference"}
    if required_source-source.keys():
        raise ConfigurationError(f"source: missing fields {sorted(required_source-source.keys())}")
    if source["source_id"] != "SRC-001" or source["provider"] != "Open-Meteo":
        raise ConfigurationError("source identity must be SRC-001 / Open-Meteo")
    if source["endpoint"] != "https://archive-api.open-meteo.com/v1/archive":
        raise ConfigurationError("unsupported endpoint; expected approved public archive endpoint")
    if not isinstance(source["model"], str) or not source["model"] or source["granularity"] != "hourly" or source["timezone"] != "UTC" or source["response_format"] != "json":
        raise ConfigurationError("model, granularity, timezone or format differs from approved configuration")
    request_units = source["request_units"]
    if not isinstance(request_units, dict) or set(request_units) != {"temperature_unit", "wind_speed_unit", "precipitation_unit"}:
        raise ConfigurationError("request_units must define temperature, wind speed and precipitation units")
    unit_pairs = {"temperature_unit": {"celsius": "°C", "fahrenheit": "°F"}, "wind_speed_unit": {"kmh": "km/h", "ms": "m/s", "mph": "mph", "kn": "kn"}, "precipitation_unit": {"mm": "mm", "inch": "inch"}}
    for key, choices in unit_pairs.items():
        if request_units[key] not in choices:
            raise ConfigurationError(f"unsupported API request unit {key}={request_units[key]!r}")
    if source["access"] != "public_non_commercial":
        raise ConfigurationError("only public non-commercial access is configured")
    if not isinstance(cfg["locations"], list) or not cfg["locations"]:
        raise ConfigurationError("locations must be a non-empty list")
    location_ids: set[str] = set()
    for index, location in enumerate(cfg["locations"]):
        if not isinstance(location, dict):
            raise ConfigurationError(f"locations[{index}] must be a mapping")
        reject_unknown(location, {"location_id", "city", "latitude", "longitude"}, f"locations[{index}]")
        if set(location) != {"location_id", "city", "latitude", "longitude"}:
            raise ConfigurationError(f"locations[{index}] has missing fields")
        if not isinstance(location["location_id"], str) or not location["location_id"] or location["location_id"] in location_ids:
            raise ConfigurationError(f"duplicate location_id {location['location_id']}")
        location_ids.add(location["location_id"])
        try:
            lat, lon = float(location["latitude"]), float(location["longitude"])
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(f"invalid coordinates for {location['location_id']}") from exc
        if not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ConfigurationError(f"coordinates out of range for {location['location_id']}")
    required_variables = {"temperature_2m", "relative_humidity_2m", "precipitation", "wind_speed_10m", "wind_direction_10m", "surface_pressure", "cloud_cover", "shortwave_radiation"}
    if not isinstance(cfg["variables"], dict) or set(cfg["variables"]) != required_variables:
        raise ConfigurationError(f"variables must exactly match approved set; expected {sorted(required_variables)}")
    for name, metadata in cfg["variables"].items():
        if not isinstance(metadata, dict) or "unit" not in metadata or not isinstance(metadata["unit"], str) or not metadata["unit"]:
            raise ConfigurationError(f"variables.{name} must declare unit")
        reject_unknown(metadata, {"unit", "physical_min", "physical_max"}, f"variables.{name}")
        low, high = metadata.get("physical_min"), metadata.get("physical_max")
        for bound in (low, high):
            if bound is not None and (isinstance(bound, bool) or not isinstance(bound, (int, float))):
                raise ConfigurationError(f"invalid physical range for {name}")
        if low is not None and high is not None and float(low) > float(high):
            raise ConfigurationError(f"invalid physical range for {name}")
    expected_output_units = {"temperature_2m": unit_pairs["temperature_unit"][request_units["temperature_unit"]], "wind_speed_10m": unit_pairs["wind_speed_unit"][request_units["wind_speed_unit"]], "precipitation": unit_pairs["precipitation_unit"][request_units["precipitation_unit"]]}
    if any(cfg["variables"][name]["unit"] != unit for name, unit in expected_output_units.items()):
        raise ConfigurationError("configured expected units conflict with API request units")
    from datetime import date, timedelta
    if not isinstance(cfg["date_range"], dict) or set(cfg["date_range"]) != {"start", "end"}:
        raise ConfigurationError("date_range must contain start and end only")
    try:
        start, end = date.fromisoformat(cfg["date_range"]["start"]), date.fromisoformat(cfg["date_range"]["end"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ConfigurationError("date_range requires ISO start and end dates") from exc
    if start > end:
        raise ConfigurationError("date_range start is after end")
    storage = cfg["storage"]
    if not isinstance(storage, dict):
        raise ConfigurationError("storage must be a mapping")
    if set(storage) != {"root", "source_path", "quarantine_path", "runtime_path"}:
        raise ConfigurationError("storage must define root, source_path, quarantine_path, runtime_path only")
    limits = cfg["limits"]
    if not isinstance(limits, dict):
        raise ConfigurationError("limits must be a mapping")
    if set(limits) != {"max_response_bytes", "execution_deadline_seconds"}:
        raise ConfigurationError("limits must define max_response_bytes and execution_deadline_seconds only")
    if any(not isinstance(v, int) or v <= 0 for v in limits.values()):
        raise ConfigurationError("all limits must be positive integers")
    quality = cfg["quality"]
    if not isinstance(quality, dict):
        raise ConfigurationError("quality must be a mapping")
    reject_unknown(quality, {"policy_version", "config_hash_algorithm", "max_spatial_distance_km", "spatial_threshold_status"}, "quality")
    if set(quality) != {"policy_version", "config_hash_algorithm", "max_spatial_distance_km", "spatial_threshold_status"}:
        raise ConfigurationError("quality must define policy version, hash algorithm and spatial threshold state")
    if quality["config_hash_algorithm"] != "sha256":
        raise ConfigurationError("only sha256 configuration hashes are supported")
    if quality.get("spatial_threshold_status") != "approved_threshold" or quality.get("max_spatial_distance_km") != 20.0:
        raise ConfigurationError("quality spatial threshold must use the approved 20 km maximum")
    phase = cfg["phases"]
    if set(phase) != {"smoke_test", "monthly_pilot", "multi_location_test", "historical_backfill"}:
        raise ConfigurationError("phases must define smoke_test, monthly_pilot, multi_location_test, historical_backfill")
    for name in ("smoke_test", "multi_location_test"):
        if set(phase[name]) != {"locations", "start", "days", "expected_records"} or int(phase[name]["days"]) <= 0:
            raise ConfigurationError(f"invalid {name} phase configuration")
        try:
            phase_start = date.fromisoformat(phase[name]["start"])
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(f"invalid {name} start date") from exc
        if not isinstance(phase[name]["locations"], list) or not phase[name]["locations"] or len(set(phase[name]["locations"])) != len(phase[name]["locations"]) or set(phase[name]["locations"]) - location_ids:
            raise ConfigurationError(f"unknown location in {name}")
        if phase_start < start or phase_start + timedelta(days=int(phase[name]["days"]) - 1) > end:
            raise ConfigurationError(f"{name} dates must stay inside the approved date range")
        expected_records = int(phase[name]["days"]) * 24 * len(phase[name]["locations"])
        if phase[name]["expected_records"] != expected_records:
            raise ConfigurationError(f"{name} expected_records must equal days × locations × 24")
    pilot = phase["monthly_pilot"]
    if set(pilot) != {"locations", "start", "end", "expected_records"}:
        raise ConfigurationError("monthly_pilot must define locations, start, end and expected_records")
    try:
        pilot_start, pilot_end = date.fromisoformat(pilot["start"]), date.fromisoformat(pilot["end"])
    except (TypeError, ValueError) as exc:
        raise ConfigurationError("monthly_pilot requires ISO start and end dates") from exc
    if pilot_start != date(2025, 1, 1) or pilot_end != date(2025, 1, 31) or pilot["locations"] != ["LOC-001"] or pilot["expected_records"] != 744:
        raise ConfigurationError("monthly_pilot must remain exactly LOC-001 / January 2025 / 744 hourly timestamps")
    if pilot_start < start or pilot_end > end:
        raise ConfigurationError("monthly_pilot dates must stay inside the approved date range")
    if set(phase["historical_backfill"]) != {"partition", "locations"} or phase["historical_backfill"]["partition"] != "monthly":
        raise ConfigurationError("historical_backfill must use monthly partitioning")
    historical_locations = phase["historical_backfill"]["locations"]
    if not isinstance(historical_locations, list) or not historical_locations or len(set(historical_locations)) != len(historical_locations) or set(historical_locations) - location_ids:
        raise ConfigurationError("historical_backfill locations must be non-empty, unique and approved")
    validate_approved_scope(cfg)
    return cfg


def approved_scope_fingerprint(config: dict[str, Any]) -> str:
    scope = {
        "model": config["source"]["model"],
        "granularity": config["source"]["granularity"],
        "timezone": config["source"]["timezone"],
        "request_units": config["source"]["request_units"],
        "locations": sorted(config["locations"], key=lambda item: item["location_id"]),
        "variables": {key: config["variables"][key]["unit"] for key in sorted(config["variables"])},
        "date_range": config["date_range"],
        "phases": config["phases"],
    }
    canonical = json.dumps(scope, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def validate_approved_scope(config: dict[str, Any]) -> None:
    approval = config.get("scope_approval")
    if not isinstance(approval, dict) or set(approval) != {"approval_id", "approved_scope_sha256"} or not isinstance(approval["approval_id"], str) or not approval["approval_id"]:
        raise ConfigurationError("scope_approval requires approval_id and approved_scope_sha256")
    if approval["approved_scope_sha256"] != approved_scope_fingerprint(config):
        raise ConfigurationError("request scope differs from approved scope; explicit approval record required")


def configuration_hash(config: dict[str, Any]) -> str:
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def validate_auxiliary_configs(retry: dict[str, Any], quality: dict[str, Any], catalog: dict[str, Any], variable_names: set[str] | None = None) -> None:
    retry_keys = {"schema_version", "connect_timeout_seconds", "read_timeout_seconds", "execution_deadline_seconds", "max_retries", "base_delay_seconds", "backoff_multiplier", "jitter_enabled", "retryable_http_statuses", "respect_retry_after", "retryable_exception_names", "max_total_response_bytes", "pause_on_systemic_failure"}
    reject_unknown(retry, retry_keys, "retry-policy")
    if retry.keys() != retry_keys:
        raise ConfigurationError(f"retry-policy missing keys: {sorted(retry_keys-retry.keys())}")
    numeric_positive = ("connect_timeout_seconds", "read_timeout_seconds", "execution_deadline_seconds", "backoff_multiplier", "max_total_response_bytes")
    for key in numeric_positive:
        if isinstance(retry[key], bool) or not isinstance(retry[key], (int, float)) or retry[key] <= 0:
            raise ConfigurationError(f"retry-policy.{key} must be positive")
    if isinstance(retry["max_retries"], bool) or not isinstance(retry["max_retries"], int) or retry["max_retries"] < 0:
        raise ConfigurationError("retry-policy.max_retries must be a non-negative integer")
    if retry["base_delay_seconds"] < 0 or retry["backoff_multiplier"] < 1:
        raise ConfigurationError("retry backoff values invalid")
    if not isinstance(retry["retryable_http_statuses"], list) or any(not isinstance(code, int) or (code != 429 and not 500 <= code <= 599) for code in retry["retryable_http_statuses"]):
        raise ConfigurationError("retryable HTTP statuses must be 429 or 5xx")
    if not isinstance(quality.get("null_policy"), dict):
        raise ConfigurationError("quality null_policy must be a mapping")
    reject_unknown(quality, {"schema_version", "policy_version", "null_policy", "rules", "variable_overrides", "spatial_policy"}, "data-quality-rules")
    spatial = quality.get("spatial_policy")
    if not isinstance(spatial, dict) or set(spatial) != {"earth_radius_km", "pass_max_distance_km", "warning_max_distance_km"}:
        raise ConfigurationError("spatial_policy must define earth radius and pass/warning distance boundaries")
    if any(isinstance(spatial[key], bool) or not isinstance(spatial[key], (int, float)) or not math.isfinite(spatial[key]) for key in spatial):
        raise ConfigurationError("spatial policy values must be finite numbers")
    if spatial["earth_radius_km"] != 6371.0088 or spatial["pass_max_distance_km"] != 10.0 or spatial["warning_max_distance_km"] != 20.0:
        raise ConfigurationError("spatial policy must use the approved Haversine thresholds")
    null = quality["null_policy"]
    reject_unknown(null, {"pass_ratio", "warning_max_ratio", "denominator"}, "null_policy")
    if set(null) != {"pass_ratio", "warning_max_ratio", "denominator"} or null["pass_ratio"] != 0 or null["denominator"] != "expected_hourly_positions":
        raise ConfigurationError("null policy must use zero-pass and expected-hourly-position denominator")
    if isinstance(null["warning_max_ratio"], bool) or not isinstance(null["warning_max_ratio"], (int, float)) or not 0 < null["warning_max_ratio"] <= 1:
        raise ConfigurationError("null warning ratio must be greater than zero and at most one")
    overrides = quality.get("variable_overrides", {})
    if not isinstance(overrides, dict):
        raise ConfigurationError("variable_overrides must be a mapping")
    for variable, override in overrides.items():
        if not isinstance(variable, str) or not variable:
            raise ConfigurationError("threshold override variable names must be non-empty strings")
        if variable_names is not None and variable not in variable_names:
            raise ConfigurationError(f"threshold override references unknown variable {variable}")
        if not isinstance(override, dict) or set(override) != {"warning_max_ratio"}:
            raise ConfigurationError(f"invalid null threshold override for {variable}")
        ratio = override["warning_max_ratio"]
        if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not 0 < ratio <= 1:
            raise ConfigurationError(f"invalid warning threshold override for {variable}")
    rules = quality["rules"]
    expected_rules = {f"DQ-{number:03}" for number in range(1, 13)}
    if not isinstance(rules, list) or {item.get("rule_id") for item in rules if isinstance(item, dict)} != expected_rules:
        raise ConfigurationError("quality policy must define DQ-001 through DQ-012 exactly")
    if any(set(item) != {"rule_id", "name", "enabled", "severity"} for item in rules):
        raise ConfigurationError("quality rule entries contain missing or unknown keys")
    if any(not isinstance(item["enabled"], bool) for item in rules):
        raise ConfigurationError("quality rule enabled must be boolean")
    reject_unknown(catalog, {"schema_version", "errors"}, "error-catalog")
    if set(catalog) != {"schema_version", "errors"} or not isinstance(catalog["errors"], dict):
        raise ConfigurationError("error catalog requires an errors mapping")
    for code, item in catalog["errors"].items():
        if not isinstance(item, dict) or set(item) != {"name", "category", "severity", "retryable"}:
            raise ConfigurationError(f"invalid error definition {code}")
        if item["category"] not in {"data_quality", "operational"}:
            raise ConfigurationError(f"invalid error category for {code}")
    required_error_codes = {
        "DQ_JSON_INVALID", "DQ_FIELDS_MISSING", "DQ_TIMESTAMP_MISSING", "DQ_TIMESTAMP_DUPLICATE", "DQ_NULL_VALUES", "DQ_ARRAY_LENGTH", "DQ_NUMERIC_TYPE", "DQ_VALUE_RANGE", "DQ_UNIT_MISMATCH", "DQ_TIMEZONE_INVALID", "DQ_CHECKSUM_MISMATCH", "DQ_SPATIAL_INVALID", "DQ_METADATA_MISSING", "DQ_SCHEMA_UNEXPECTED",
        "OP_DNS_FAILURE", "OP_CONNECT_TIMEOUT", "OP_READ_TIMEOUT", "OP_CONNECTION_RESET", "OP_EMPTY_RESPONSE", "OP_HTTP_429", "OP_HTTP_CLIENT", "OP_HTTP_SERVER", "OP_TLS_FAILURE", "OP_DISK_SPACE", "OP_FILE_WRITE", "OP_APPLICATION",
    }
    if set(catalog["errors"]) != required_error_codes:
        raise ConfigurationError(f"error catalog codes mismatch; missing={sorted(required_error_codes-catalog['errors'].keys())}, unknown={sorted(catalog['errors'].keys()-required_error_codes)}")
    if len(catalog["errors"]) != len(set(catalog["errors"])):
        raise ConfigurationError("error codes must be unique")
