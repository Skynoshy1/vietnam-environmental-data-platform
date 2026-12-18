"""Dry-run planner and explicitly gated DE-003 live smoke runner."""
from __future__ import annotations

import argparse
import json
import sys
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
    """Fail closed unless this is exactly the approved Hanoi seven-day smoke plan."""
    if phase != "smoke_test":
        raise ConfigurationError("live execution is restricted to --phase smoke_test")
    validate_approved_scope(config)
    phase_config = config["phases"].get("smoke_test", {})
    if phase_config != {"locations": ["LOC-001"], "start": "2025-01-01", "days": 7, "expected_records": 168}:
        raise ConfigurationError("live smoke scope must remain LOC-001, 2025-01-01 through 2025-01-07, 168 timestamps")
    location = next((item for item in config["locations"] if item.get("location_id") == "LOC-001"), None)
    if not location or location.get("city") != "Hanoi" or location.get("latitude") != 21.0285 or location.get("longitude") != 105.8542:
        raise ConfigurationError("live smoke location must remain the approved Hanoi LOC-001 coordinates")
    plans = plan_phase(config, phase)
    if len(plans) != 1:
        raise ConfigurationError("live smoke permits exactly one request partition")
    plan = plans[0]
    if (plan.location_id, plan.start_date, plan.end_date, plan.expected_timestamps) != (
        "LOC-001", date(2025, 1, 1), date(2025, 1, 7), 168,
    ):
        raise ConfigurationError("generated live smoke partition differs from the approved 168-timestamp plan")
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
    except Exception:
        # Also protect against a checkpoint/storage exception after activation but
        # before the pipeline can return its final gate result.
        for partition_id, previous in previous_snapshots.items():
            active = storage.active_snapshot(partition_id)
            if active and (previous is None or active.get("snapshot_id") != previous.get("snapshot_id")):
                storage.rollback_committed_activation(
                    partition_id, active["snapshot_id"],
                    "live smoke workflow failed before final acceptance completed",
                )
        raise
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
        "mode": "LIVE_SMOKE",
        "network_accessed": True,
        "phase": result["phase"],
        "execution_status": "ACCEPTED" if result["completion_gate"].get("ready") else "REJECTED",
        "partition_count": result["completion_gate"].get("expected_partition_count", 1),
        "expected_timestamps": result["completion_gate"].get("expected_logical_records", 168),
        "completion_gate": result["completion_gate"],
        "partition_states": {key: item.get("state") for key, item in result["checkpoint"].get("partitions", {}).items()},
        "errors": [
            {key: item.get(key) for key in ("error_id", "error_code", "execution_status") if item.get(key) is not None}
            for item in result["errors"]
        ],
    }


def main(argv: list[str] | None = None, *, client_factory=None, storage_factory=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(ROOT / "configs/open-meteo.yaml"))
    parser.add_argument("--retry-policy", default=str(ROOT / "configs/retry-policy.yaml"))
    parser.add_argument("--quality-rules", default=str(ROOT / "configs/data-quality-rules.yaml"))
    parser.add_argument("--error-catalog", default=str(ROOT / "configs/error-catalog.yaml"))
    parser.add_argument("--phase", choices=["smoke_test", "multi_location_test", "historical_backfill"], default="historical_backfill")
    parser.add_argument("--dry-run", action="store_true", help="Validate config and print plans; default mode never accesses the network")
    parser.add_argument("--execute-live", action="store_true", help="Explicitly execute the one approved LOC-001 smoke partition")
    args = parser.parse_args(argv)
    if args.execute_live and args.dry_run:
        parser.error("--dry-run and --execute-live cannot be used together")
    if args.execute_live and args.phase != "smoke_test":
        parser.error("live execution is restricted to an explicitly selected --phase smoke_test")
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
        print(json.dumps({"mode": "LIVE_SMOKE" if args.execute_live else "DRY_RUN", "network_accessed": network_attempted, "execution_status": status, "error_type": type(exc).__name__}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
