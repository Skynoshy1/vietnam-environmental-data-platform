"""Dry-run planner and explicitly gated DE-003 live smoke runner."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.open_meteo import OpenMeteoClient
from src.ingestion.pipeline import run_partition_workflow
from src.ingestion.planner import assert_gapless_non_overlapping, plan_phase
from src.ingestion.recovery import completion_gate
from src.storage.raw_storage import LocalRawStorage
from src.utils.config import ConfigurationError, configuration_hash, load_project_config, load_yaml, validate_approved_scope, validate_auxiliary_configs

APPROVED_LIVE_AUX_CONFIG_SHA256 = {
    "retry_policy": "e0422f3f89d4ec6bdab6f69ab18a6cc0e2807d3560428cb81203d85aa6eccc8c",
    "quality_policy": "e097b0c9ed440a4c363875e9b19eea8e261db48b205802576eb1ce30cadf1e0b",
    "error_catalog": "ddbf0faf2182534cb9dd5a31ab358745d120a0a0882aa7400e73b27f6305139c",
}


def _mapping_sha256(value: dict) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def validate_live_auxiliary_configs(retry_policy: dict, quality_policy: dict, error_catalog: dict) -> None:
    observed = {
        "retry_policy": _mapping_sha256(retry_policy),
        "quality_policy": _mapping_sha256(quality_policy),
        "error_catalog": _mapping_sha256(error_catalog),
    }
    for name, expected_hash in APPROVED_LIVE_AUX_CONFIG_SHA256.items():
        if observed[name] != expected_hash:
            raise ConfigurationError(f"live execution rejects unapproved {name} configuration")


def make_params(config: dict, plan) -> dict[str, str]:
    source = config["source"]
    return {
        "latitude": str(plan.latitude),
        "longitude": str(plan.longitude),
        "start_date": plan.start_date.isoformat(),
        "end_date": plan.end_date.isoformat(),
        "hourly": ",".join(config["variables"].keys()),
        "models": source["model"],
        "timezone": source["timezone"],
        **source["request_units"],
        "format": source["response_format"],
    }


def validate_live_smoke_scope(config: dict, phase: str):
    """Fail closed unless the requested live phase matches its exact approved scope."""
    if phase not in {"smoke_test", "monthly_pilot", "multi_location_test"}:
        raise ConfigurationError("unsupported explicitly approved live phase")
    validate_approved_scope(config)
    expected_phase_config = {
        "smoke_test": {"locations": ["LOC-001"], "start": "2025-01-01", "days": 7, "expected_records": 168},
        "monthly_pilot": {"locations": ["LOC-001"], "start": "2025-01-01", "end": "2025-01-31", "expected_records": 744},
        "multi_location_test": {"locations": ["LOC-001", "LOC-002", "LOC-003"], "start": "2025-01-01", "days": 30, "expected_records": 2160},
    }[phase]
    if config["phases"].get(phase) != expected_phase_config:
        raise ConfigurationError(f"live {phase} scope differs from its approved locations, dates and timestamp count")
    location = next((item for item in config["locations"] if item.get("location_id") == "LOC-001"), None)
    if not location or location.get("city") != "Hanoi" or location.get("latitude") != 21.0285 or location.get("longitude") != 105.8542:
        raise ConfigurationError("live plan must retain the approved LOC-001 coordinates")
    plans = plan_phase(config, phase)
    if phase == "multi_location_test":
        expected_ids = ["LOC-001", "LOC-002", "LOC-003"]
        if len(plans) != 3 or [plan.location_id for plan in plans] != expected_ids:
            raise ConfigurationError("live multi-location phase requires exactly LOC-001, LOC-002 and LOC-003 in approved order")
        expected_start, expected_end, expected_count = date(2025, 1, 1), date(2025, 1, 30), 720
        for plan in plans:
            location_cfg = next(item for item in config["locations"] if item["location_id"] == plan.location_id)
            if (plan.start_date, plan.end_date, plan.expected_timestamps) != (expected_start, expected_end, expected_count):
                raise ConfigurationError(f"generated live partition for {plan.location_id} differs from approved 720-timestamp plan")
            if (plan.latitude, plan.longitude) != (float(location_cfg["latitude"]), float(location_cfg["longitude"])):
                raise ConfigurationError(f"generated live coordinates for {plan.location_id} differ from approved configuration")
        if sum(plan.expected_timestamps for plan in plans) != 2160:
            raise ConfigurationError("live multi-location plan must total exactly 2,160 timestamps")
    else:
        if len(plans) != 1:
            raise ConfigurationError("live smoke/monthly pilot permits exactly one request partition")
        plan = plans[0]
        expected_end, expected_count = (date(2025, 1, 7), 168) if phase == "smoke_test" else (date(2025, 1, 31), 744)
        if (plan.location_id, plan.start_date, plan.end_date, plan.expected_timestamps) != ("LOC-001", date(2025, 1, 1), expected_end, expected_count):
            raise ConfigurationError(f"generated live {phase} partition differs from its approved timestamp plan")
    return plans


def run_live_smoke(*, config: dict, phase: str, client, storage: LocalRawStorage, retry_policy: dict, quality_policy: dict, error_catalog: dict) -> dict:
    """Execute only the one approved partition and roll back if the final gate rejects it."""
    plans = validate_live_smoke_scope(config, phase)
    previous_snapshots = {plan.logical_partition_id: storage.active_snapshot(plan.logical_partition_id) for plan in plans}
    try:
        result = run_partition_workflow(
            config=config, phase=phase, client=client, storage=storage,
            retry_policy=retry_policy, quality_policy=quality_policy,
            error_catalog=error_catalog, mode="refresh",
        )
    except Exception as exc:
        # Also protect against a checkpoint/storage exception after activation but
        # before the pipeline can return its final gate result.
        rollback_failure_type = None
        for partition_id, previous in previous_snapshots.items():
            try:
                active = storage.active_snapshot(partition_id)
                if active and (previous is None or active.get("snapshot_id") != previous.get("snapshot_id")):
                    storage.rollback_committed_activation(
                        partition_id, active["snapshot_id"],
                        "live smoke workflow failed before final acceptance completed",
                    )
            except Exception as rollback_exc:
                rollback_failure_type = type(rollback_exc).__name__
        error_id = uuid.uuid4().hex
        safe_attempts = []
        for attempt in getattr(exc, "attempts", []):
            if isinstance(attempt, dict):
                safe_attempts.append({key: attempt[key] for key in ("attempt", "outcome", "http_status", "delay_seconds", "duration_seconds", "exception_type") if key in attempt})
        error_evidence = {
            "error_id": error_id, "error_code": "OP_APPLICATION", "category": "operational",
            "severity": "critical", "exception_type": type(exc).__name__,
            "execution_status": "FAILED", "resolution_status": "OPEN",
            "root_cause_status": "UNDETERMINED", "attempt_count": len(safe_attempts),
            "attempts": safe_attempts,
        }
        if rollback_failure_type:
            error_evidence["rollback_failure_type"] = rollback_failure_type
        try:
            checkpoint = storage.load_checkpoint() or {"schema_version": "1.0", "partitions": {}}
        except Exception:
            checkpoint = {"schema_version": "1.0", "partitions": {}}
        for plan in plans:
            checkpoint.setdefault("partitions", {})[plan.logical_partition_id] = {
                "state": "FAILED", "quality_status": "NOT_EVALUATED",
                "error_evidence": error_evidence,
            }
        checkpoint.setdefault("incidents", []).append({
            "incident_id": error_id, "status": "OPEN", "error_code": "OP_APPLICATION",
            "exception_type": type(exc).__name__, "recovery_evidence": None,
        })
        try:
            storage.save_checkpoint(checkpoint)
        except Exception as checkpoint_exc:
            error_evidence["checkpoint_persistence_failure_type"] = type(checkpoint_exc).__name__
            for plan in plans:
                checkpoint.setdefault("partitions", {})[plan.logical_partition_id]["error_evidence"] = error_evidence
        return {
            "phase": phase, "checkpoint": checkpoint, "partition_evidence": {},
            "logical_records": [], "errors": [error_evidence],
            "completion_gate": {"ready": False, "expected_partition_count": len(plans),
                                "expected_logical_records": sum(plan.expected_timestamps for plan in plans),
                                "blocking_incidents": [error_id]},
        }
    if result["completion_gate"].get("ready"):
        return result

    # The pipeline activates a quality-accepted snapshot before its final whole-plan
    # reconciliation. If that final gate rejects, restore the prior lifecycle and
    # pointer and make the persisted checkpoint non-complete before returning.
    for partition_id, evidence in result["partition_evidence"].items():
        snapshot_id = evidence.get("snapshot_id")
        active = storage.active_snapshot(partition_id)
        if active and active.get("snapshot_id") == snapshot_id:
            storage.rollback_committed_activation(
                partition_id, snapshot_id,
                "live smoke completion gate rejected the partition evidence",
            )
            result["checkpoint"]["partitions"][partition_id]["state"] = "FAILED"
            result["checkpoint"]["partitions"][partition_id]["completion_gate_rejected"] = True
            evidence["snapshot_status"] = "REJECTED"
    storage.save_checkpoint(result["checkpoint"])
    result["completion_gate"] = completion_gate(
        config, phase, result["checkpoint"], result["partition_evidence"],
        result["logical_records"],
        [item["error_id"] for item in result["errors"] if item.get("severity") == "critical"],
        storage=storage, expected_config_sha256=result["configuration_sha256"],
        expected_policy_sha256=result["quality_policy_sha256"],
    )
    return result


def _live_summary(result: dict) -> dict:
    return {
        "mode": f"LIVE_{result['phase'].upper()}",
        "network_accessed": True,
        "phase": result["phase"],
        "execution_status": "ACCEPTED" if result["completion_gate"].get("ready") else "REJECTED",
        "partition_count": result["completion_gate"].get("expected_partition_count", 1),
        "expected_timestamps": result["completion_gate"].get("expected_logical_records", 168),
        "completion_gate": result["completion_gate"],
        "partition_states": {key: item.get("state") for key, item in result["checkpoint"].get("partitions", {}).items()},
        "errors": [
            {key: item.get(key) for key in ("error_id", "error_code", "execution_status", "exception_type", "attempt_count", "rollback_failure_type", "checkpoint_persistence_failure_type") if item.get(key) is not None}
            for item in result["errors"]
        ],
    }


def main(argv: list[str] | None = None, *, client_factory=None, storage_factory=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(ROOT / "configs/open-meteo.yaml"))
    parser.add_argument("--retry-policy", default=str(ROOT / "configs/retry-policy.yaml"))
    parser.add_argument("--quality-rules", default=str(ROOT / "configs/data-quality-rules.yaml"))
    parser.add_argument("--error-catalog", default=str(ROOT / "configs/error-catalog.yaml"))
    parser.add_argument("--phase", choices=["smoke_test", "monthly_pilot", "multi_location_test", "historical_backfill"], default="historical_backfill")
    parser.add_argument("--dry-run", action="store_true", help="Validate config and print plans; default mode never accesses the network")
    parser.add_argument("--execute-live", action="store_true", help="Explicitly execute an approved smoke_test, monthly_pilot or multi_location_test phase")
    args = parser.parse_args(argv)
    if args.execute_live and args.dry_run:
        parser.error("--dry-run and --execute-live cannot be used together")
    if args.execute_live and args.phase not in {"smoke_test", "monthly_pilot", "multi_location_test"}:
        parser.error("live execution requires an explicitly selected approved smoke_test, monthly_pilot or multi_location_test phase")
    network_attempted = False
    try:
        config = load_project_config(args.config)
        if args.execute_live:
            repository_config = load_project_config(ROOT / "configs/open-meteo.yaml")
            if configuration_hash(config) != configuration_hash(repository_config):
                raise ConfigurationError("live smoke accepts only the repository-approved Open-Meteo configuration")
        retry = load_yaml(args.retry_policy, {"schema_version", "connect_timeout_seconds", "read_timeout_seconds", "execution_deadline_seconds", "max_retries", "base_delay_seconds", "backoff_multiplier", "jitter_enabled", "retryable_http_statuses", "respect_retry_after", "retryable_exception_names", "max_total_response_bytes", "pause_on_systemic_failure"})
        rules = load_yaml(args.quality_rules, {"schema_version", "policy_version", "null_policy", "rules", "variable_overrides"})
        catalog = load_yaml(args.error_catalog, {"schema_version", "errors"})
        validate_auxiliary_configs(retry, rules, catalog, set(config["variables"]))
        if args.execute_live:
            # Live requests are permitted only with the exact reviewed repository policies.
            # Dry-run intentionally continues to support caller-supplied policies.
            validate_live_auxiliary_configs(retry, rules, catalog)
        plans = plan_phase(config, args.phase)
        if args.phase == "historical_backfill":
            assert_gapless_non_overlapping(plans)

        if args.execute_live:
            validate_live_smoke_scope(config, args.phase)
            # Use the tighter of the approved run deadline and the configured retry deadline.
            retry = {**retry, "execution_deadline_seconds": min(float(retry["execution_deadline_seconds"]), float(config["limits"]["execution_deadline_seconds"]))}
            factory = client_factory or OpenMeteoClient
            client = factory(config["source"]["endpoint"], retry, config["limits"]["max_response_bytes"], error_catalog=catalog)
            storage_root = Path(config["storage"]["root"])
            if not storage_root.is_absolute():
                storage_root = ROOT / storage_root
            storage = (storage_factory or LocalRawStorage)(storage_root)
            network_attempted = True
            result = run_live_smoke(config=config, phase=args.phase, client=client, storage=storage, retry_policy=retry, quality_policy=rules, error_catalog=catalog)
            print(json.dumps(_live_summary(result), indent=2))
            return 0 if result["completion_gate"].get("ready") else 1

        records = []
        for plan in plans:
            params = make_params(config, plan)
            records.append({"phase": plan.phase, "partition_id": plan.logical_partition_id, "location_id": plan.location_id, "start_date": plan.start_date.isoformat(), "end_date": plan.end_date.isoformat(), "expected_timestamps": plan.expected_timestamps, "url": config["source"]["endpoint"] + "?" + urlencode(params)})
        print(json.dumps({"mode": "DRY_RUN", "network_accessed": False, "phase": args.phase, "partition_count": len(records), "expected_records": sum(item.expected_timestamps for item in plans), "config_sha256": configuration_hash(config), "plans": records}, indent=2))
        return 0
    except (ConfigurationError, ValueError, OSError) as exc:
        status = "FAILED" if network_attempted else "REJECTED_CONFIGURATION"
        print(json.dumps({"mode": f"LIVE_{args.phase.upper()}" if args.execute_live else "DRY_RUN", "network_accessed": network_attempted, "execution_status": status, "error_type": type(exc).__name__}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
