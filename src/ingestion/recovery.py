"""Checkpoint planning and exact, fail-closed dataset completion gate."""
from __future__ import annotations

from collections import Counter
from datetime import date
import json
from pathlib import Path
from typing import Any, Iterable

from src.ingestion.planner import plan_phase
from src.utils.config import validate_approved_scope
from src.validation.quality_engine import expected_timestamps, sha256_bytes

PARTITION_STATES = {"COMPLETED", "FAILED", "PENDING", "QUARANTINED", "DEFERRED"}
MANDATORY_QUALITY_CHECKS = {f"DQ-{number:03}" for number in range(1, 11)} | {"DQ-012"}
ALL_QUALITY_CHECKS = {f"DQ-{number:03}" for number in range(1, 13)}


def recovery_plan(expected_partition_ids: set[str], checkpoint: dict[str, Any], systemic_failure: bool = False, impact_scope_known: bool = True) -> dict[str, Any]:
    observed = checkpoint.get("partitions", {})
    unknown = set(observed) - expected_partition_ids
    if unknown:
        raise ValueError(f"checkpoint contains unexpected partitions: {sorted(unknown)}")
    if systemic_failure or not impact_scope_known:
        return {"mode": "FAIL_FAST", "resume": [], "preserve": [], "failed": sorted(expected_partition_ids), "reason": "systemic failure or unknown impact scope"}
    invalid = {key: item for key, item in observed.items() if item.get("state") not in PARTITION_STATES}
    if invalid:
        raise ValueError(f"checkpoint has invalid states: {invalid}")
    preserve = sorted(key for key, item in observed.items() if item["state"] == "COMPLETED")
    resume = sorted(key for key in expected_partition_ids if key not in observed or observed[key]["state"] in {"FAILED", "PENDING", "DEFERRED"})
    quarantined = sorted(key for key, item in observed.items() if item["state"] == "QUARANTINED")
    return {"mode": "CONDITIONAL_RECOVERY", "resume": resume, "preserve": preserve, "quarantined": quarantined, "reason": "resume only known independent incomplete partitions"}


def _plan_times(plan: Any) -> set[tuple[str, str]]:
    if isinstance(plan, dict):
        location_id, start, end = plan["location_id"], plan["start_date"], plan["end_date"]
        start = date.fromisoformat(start) if isinstance(start, str) else start
        end = date.fromisoformat(end) if isinstance(end, str) else end
    else:
        location_id, start, end = plan.location_id, plan.start_date, plan.end_date
    return {(location_id, stamp) for stamp in expected_timestamps(start, end)}


def completion_gate(config: dict[str, Any], phase: str, checkpoint: dict[str, Any], partition_evidence: dict[str, dict[str, Any]], logical_records: Iterable[tuple[str, str]], blocking_incidents: list[str] | None = None, *, storage: Any | None = None, expected_config_sha256: str | None = None, expected_policy_sha256: str | None = None) -> dict[str, Any]:
    """Derive expected work from approved config and accept only exact records/evidence."""
    validate_approved_scope(config)
    plans = plan_phase(config, phase)
    expected_by_id: dict[str, set[tuple[str, str]]] = {}
    for plan in plans:
        partition_id = plan["logical_partition_id"] if isinstance(plan, dict) else plan.logical_partition_id
        if partition_id in expected_by_id:
            raise ValueError(f"duplicate expected logical partition: {partition_id}")
        expected_by_id[partition_id] = _plan_times(plan)
    expected_ids = set(expected_by_id)
    partitions = checkpoint.get("partitions", {})
    partition_extra = set(partitions) - expected_ids
    partition_missing = expected_ids - set(partitions)
    evidence_extra = set(partition_evidence) - expected_ids
    evidence_missing = expected_ids - set(partition_evidence)
    failures: dict[str, list[str]] = {}
    for partition_id in sorted(expected_ids):
        evidence = partition_evidence.get(partition_id)
        checkpoint_item = partitions.get(partition_id, {})
        reasons: list[str] = []
        if not evidence:
            reasons.append("missing_partition_evidence")
        else:
            if evidence.get("quality_status") not in {"PASS", "WARNING"}:
                reasons.append("quality_not_accepted")
            checks = evidence.get("quality_checks")
            if not isinstance(checks, dict) or not ALL_QUALITY_CHECKS.issubset(checks):
                reasons.append("missing_quality_checks")
            elif any(checks[key] != "PASS" for key in MANDATORY_QUALITY_CHECKS - {"DQ-005"}) or checks["DQ-005"] not in {"PASS", "WARNING"}:
                reasons.append("mandatory_quality_check_failed_or_not_evaluated")
            if checks and checks.get("DQ-011") == "NOT_EVALUATED" and evidence.get("spatial_threshold_status") != "PENDING_EVIDENCE":
                reasons.append("spatial_not_evaluated_without_pending_policy")
            if checks and checks.get("DQ-011") not in {"PASS", "NOT_EVALUATED"}:
                reasons.append("spatial_validation_not_accepted")
            manifest = evidence.get("manifest")
            if not isinstance(manifest, dict) or not manifest:
                reasons.append("missing_manifest")
            else:
                if manifest.get("logical_partition_id") != partition_id:
                    reasons.append("manifest_partition_mismatch")
                if manifest.get("location_id") not in {record[0] for record in expected_by_id[partition_id]}:
                    reasons.append("manifest_location_mismatch")
                expected_count = len(expected_by_id[partition_id])
                if manifest.get("batch_id") != evidence.get("snapshot_id") or checkpoint_item.get("snapshot_id") != evidence.get("snapshot_id"):
                    reasons.append("snapshot_identity_mismatch")
                if manifest.get("expected_timestamp_count") != expected_count or manifest.get("actual_timestamp_count") != expected_count or manifest.get("unique_timestamp_count") != expected_count or manifest.get("missing_timestamp_count") != 0 or manifest.get("duplicate_timestamp_count") != 0:
                    reasons.append("manifest_timestamp_evidence_incomplete")
                if not isinstance(manifest.get("raw_sha256"), str) or len(manifest["raw_sha256"]) != 64 or manifest.get("raw_sha256") != evidence.get("raw_sha256"):
                    reasons.append("missing_or_mismatched_checksum")
                if not manifest.get("raw_file_relative_path") or not manifest.get("quality_policy_version") or not manifest.get("quality_policy_sha256") or not manifest.get("configuration_sha256"):
                    reasons.append("manifest_provenance_incomplete")
                if not isinstance(manifest.get("raw_file_size_bytes"), int) or manifest["raw_file_size_bytes"] <= 0:
                    reasons.append("invalid_manifest_size")
            if evidence.get("checksum_valid") is not True or evidence.get("manifest_valid") is not True:
                reasons.append("integrity_evidence_incomplete")
            if evidence.get("snapshot_status") != "ACTIVE" or not evidence.get("snapshot_id"):
                reasons.append("snapshot_not_accepted_active")
            if evidence.get("blocking_incidents") != []:
                reasons.append("partition_blocking_incidents")
            if expected_config_sha256 and isinstance(manifest, dict) and manifest.get("configuration_sha256") != expected_config_sha256:
                reasons.append("configuration_hash_mismatch")
            if expected_policy_sha256 and isinstance(manifest, dict) and manifest.get("quality_policy_sha256") != expected_policy_sha256:
                reasons.append("quality_policy_hash_mismatch")
            if storage is not None and isinstance(manifest, dict):
                active = storage.active_snapshot(partition_id)
                if not active or active.get("state") != "ACTIVE":
                    reasons.append("lifecycle_missing_or_not_active")
                elif active.get("snapshot_id") != evidence.get("snapshot_id"):
                    reasons.append("lifecycle_snapshot_mismatch")
                rel_path = manifest.get("raw_file_relative_path")
                if not isinstance(rel_path, str) or not rel_path:
                    reasons.append("raw_file_missing_on_disk")
                else:
                    raw_path = Path(storage.root) / rel_path
                    manifest_path = raw_path.parent / "manifest.json"
                    if not manifest_path.exists():
                        reasons.append("manifest_file_missing_on_disk")
                    else:
                        try:
                            disk_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                            if expected_policy_sha256 and disk_manifest.get("quality_policy_sha256") != expected_policy_sha256:
                                reasons.append("disk_manifest_policy_hash_mismatch")
                        except (OSError, json.JSONDecodeError):
                            reasons.append("manifest_file_corrupted_on_disk")
                            disk_manifest = None
                    if not raw_path.exists():
                        reasons.append("raw_file_missing_on_disk")
                    else:
                        raw_bytes = raw_path.read_bytes()
                        actual_sha = sha256_bytes(raw_bytes)
                        if actual_sha != manifest.get("raw_sha256") or actual_sha != evidence.get("raw_sha256") or len(raw_bytes) != manifest.get("raw_file_size_bytes"):
                            reasons.append("raw_file_checksum_or_size_mismatch_on_disk")
        if checkpoint_item.get("state") != "COMPLETED" or checkpoint_item.get("quality_status") not in {"PASS", "WARNING"}:
            reasons.append("checkpoint_not_completed_and_accepted")
        if reasons:
            failures[partition_id] = reasons

    raw_records = list(logical_records)
    malformed_records = [record for record in raw_records if not isinstance(record, (tuple, list)) or len(record) != 2 or not all(isinstance(value, str) for value in record)]
    records = [tuple(record) for record in raw_records if isinstance(record, (tuple, list)) and len(record) == 2 and all(isinstance(value, str) for value in record)]
    counts = Counter(records)
    duplicate_records = sorted([list(record) for record, count in counts.items() if count > 1])
    actual_set = set(records)
    expected_set = set().union(*expected_by_id.values()) if expected_by_id else set()
    missing_records = expected_set - actual_set
    unexpected_records = actual_set - expected_set
    incidents = list(blocking_incidents or [])
    ready = not any((partition_extra, partition_missing, evidence_extra, evidence_missing, failures, duplicate_records, missing_records, unexpected_records, malformed_records, incidents))
    return {
        "ready": ready,
        "expected_partition_count": len(expected_ids),
        "accepted_partition_count": sum(1 for key in expected_ids if partitions.get(key, {}).get("state") == "COMPLETED" and partitions.get(key, {}).get("quality_status") in {"PASS", "WARNING"}),
        "unexpected_partitions": sorted(partition_extra | evidence_extra),
        "missing_partitions": sorted(partition_missing | evidence_missing),
        "partition_evidence_failures": failures,
        "expected_logical_records": len(expected_set),
        "actual_logical_records": len(records),
        "missing_logical_records": sorted([list(record) for record in missing_records]),
        "unexpected_logical_records": sorted([list(record) for record in unexpected_records]),
        "duplicate_logical_records": duplicate_records,
        "malformed_logical_record_count": len(malformed_records),
        "blocking_incidents": incidents,
    }
