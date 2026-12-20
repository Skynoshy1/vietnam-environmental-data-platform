"""Offline-capable composition of capture, validation, storage and checkpoints."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import uuid
from datetime import date
from typing import Any

from src.ingestion.open_meteo import RequestExecutionError
from src.ingestion.planner import plan_phase
from src.ingestion.reconciliation import compare_snapshots, reconcile_partitions, weather_content_hash
from src.ingestion.recovery import completion_gate, recovery_plan
from src.storage.raw_storage import LocalRawStorage, StorageError
from src.utils.config import configuration_hash, validate_approved_scope
from src.utils.errors import error_record
from src.validation.quality_engine import validate_integrity_and_provenance, validate_response


def _quality_hash(policy: dict[str, Any]) -> str:
    payload = json.dumps(policy, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _is_systemic_error(exc: RequestExecutionError) -> bool:
    code = exc.error_evidence.get("error_code")
    if exc.http_status == 429 or (exc.http_status is not None and exc.http_status >= 500):
        return True
    if code in {"OP_HTTP_429", "OP_HTTP_SERVER", "OP_TLS_FAILURE", "OP_CONNECT_TIMEOUT", "OP_READ_TIMEOUT", "OP_CONNECTION_RESET"}:
        return True
    return exc.http_status is None


def run_partition_workflow(*, config: dict[str, Any], phase: str, client: Any, storage: LocalRawStorage, retry_policy: dict[str, Any], quality_policy: dict[str, Any], error_catalog: dict[str, Any], approved_changed_partitions: set[str] | None = None, mode: str = "resume", replay_partitions: set[str] | None = None) -> dict[str, Any]:
    """Run a composed workflow; tests inject a deterministic mocked client."""
    if mode not in {"resume", "replay", "refresh"}:
        raise ValueError(f"unsupported workflow mode: {mode}")
    validate_approved_scope(config)
    plans = plan_phase(config, phase)
    config_hash = configuration_hash(config)
    policy_hash = _quality_hash(quality_policy)
    expected_ids = {plan.logical_partition_id for plan in plans}
    loaded_checkpoint = storage.load_checkpoint() if mode in {"resume", "replay"} else None
    checkpoint: dict[str, Any] = loaded_checkpoint if loaded_checkpoint is not None else {"schema_version": "1.0", "partitions": {}}
    plan_summary = recovery_plan(expected_ids, checkpoint) if mode == "resume" and loaded_checkpoint is not None else None
    preserve_ids = set(plan_summary["preserve"]) if plan_summary else set()
    if mode == "replay":
        target_replay = replay_partitions if replay_partitions is not None else expected_ids
        preserve_ids = {pid for pid, item in checkpoint.get("partitions", {}).items() if item.get("state") == "COMPLETED" and pid not in target_replay}
    elif mode == "resume" and replay_partitions:
        preserve_ids -= replay_partitions
    evidence: dict[str, dict[str, Any]] = {}
    logical_records: list[tuple[str, str]] = []
    errors: list[dict[str, Any]] = []
    variables = config["variables"]
    expected_units = {name: item["unit"] for name, item in variables.items()}
    threshold_overrides = {name: item["warning_max_ratio"] for name, item in quality_policy.get("variable_overrides", {}).items()}

    for plan in plans:
        if plan.logical_partition_id in preserve_ids:
            active = storage.active_snapshot(plan.logical_partition_id)
            if active and active.get("snapshot_path"):
                raw_path = Path(active["snapshot_path"]) / "response.json"
                manifest_path = Path(active["snapshot_path"]) / "manifest.json"
                if raw_path.exists() and manifest_path.exists():
                    raw_bytes = raw_path.read_bytes()
                    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
                    payload_data = json.loads(raw_bytes)
                    preserved_quality = validate_response(
                        raw_bytes, plan.start_date, plan.end_date, variables, quality_policy["null_policy"],
                        expected_units=expected_units, null_threshold_overrides=threshold_overrides,
                        requested_coordinates=(plan.latitude, plan.longitude), expected_model=config["source"]["model"],
                        quality_policy_version=quality_policy["policy_version"], quality_policy_sha256=policy_hash,
                        spatial_policy=quality_policy.get("spatial_policy"),
                    )
                    preserved_integrity = validate_integrity_and_provenance(
                        raw_bytes, manifest_data.get("raw_sha256", ""), manifest_data,
                        {"source_id", "provider", "batch_id", "logical_partition_id", "location_id", "requested_model", "request_parameters", "requested_start_date", "requested_end_date", "extracted_at_utc", "extraction_started_at_utc", "extraction_completed_at_utc", "http_status", "attempt_count", "execution_status", "data_quality_status", "quality_policy_version", "quality_policy_sha256", "configuration_sha256", "license", "source_reference", "raw_file", "raw_file_relative_path", "raw_file_size_bytes", "raw_sha256"},
                    )
                    preserved_quality["checks"].update(preserved_integrity["checks"])
                    for timestamp in payload_data.get("hourly", {}).get("time", []):
                        logical_records.append((plan.location_id, timestamp))
                    evidence[plan.logical_partition_id] = {
                        "quality_status": preserved_quality["status"],
                        "quality_checks": preserved_quality["checks"],
                        "spatial_threshold_status": preserved_quality["metrics"].get("spatial_threshold_status"),
                        "manifest": manifest_data,
                        "raw_sha256": active.get("raw_sha256") or manifest_data.get("raw_sha256"),
                        "checksum_valid": preserved_integrity["checks"]["DQ-010"] == "PASS",
                        "manifest_valid": preserved_integrity["checks"]["DQ-012"] == "PASS",
                        "snapshot_status": "ACTIVE",
                        "snapshot_id": active.get("snapshot_id"),
                        "blocking_incidents": [],
                    }
                    continue
        batch_id = str(uuid.uuid4())
        params = {
            "latitude": plan.latitude, "longitude": plan.longitude,
            "start_date": plan.start_date.isoformat(), "end_date": plan.end_date.isoformat(),
            "hourly": ",".join(variables), "models": config["source"]["model"],
            "timezone": config["source"]["timezone"], **config["source"]["request_units"], "format": "json",
        }
        try:
            captured = client.fetch(params)
        except RequestExecutionError as exc:
            errors.append(exc.error_evidence)
            state = exc.execution_status if exc.execution_status in {"FAILED", "DEFERRED"} else "FAILED"
            checkpoint["partitions"][plan.logical_partition_id] = {"state": state, "quality_status": "NOT_EVALUATED", "batch_id": batch_id, "attempts": exc.attempts, "error_evidence": exc.error_evidence}
            if _is_systemic_error(exc):
                incident_id = exc.error_evidence.get("error_id", str(uuid.uuid4()))
                checkpoint.setdefault("incidents", []).append({"incident_id": incident_id, "status": "OPEN", "error_code": exc.error_evidence.get("error_code"), "partition_id": plan.logical_partition_id, "opened_at_utc": exc.error_evidence.get("timestamp_utc"), "recovery_evidence": None})
                checkpoint["fail_fast_triggered"] = True
                checkpoint["fail_fast_reason"] = exc.error_evidence.get("error_code")
                checkpoint["halted_partition_id"] = plan.logical_partition_id
                storage.save_checkpoint(checkpoint)
                break
            storage.save_checkpoint(checkpoint)
            continue
        quality = validate_response(
            captured.body, plan.start_date, plan.end_date, variables, quality_policy["null_policy"],
            expected_units=expected_units, null_threshold_overrides=threshold_overrides,
            requested_coordinates=(plan.latitude, plan.longitude), expected_model=config["source"]["model"],
            quality_policy_version=quality_policy["policy_version"], quality_policy_sha256=policy_hash,
            spatial_policy=quality_policy.get("spatial_policy"),
        )
        manifest = storage.build_manifest(
            config=config, plan=plan, params=params, captured=captured, quality=quality,
            config_hash=config_hash, quality_policy_version=quality_policy["policy_version"], batch_id=batch_id,
        )
        manifest["quality_policy_sha256"] = policy_hash
        relative_dir = f"open_meteo/historical/location={plan.location_id}/year={plan.start_date.year}/month={plan.start_date.month:02}/batch_id={batch_id}"
        manifest["raw_file_relative_path"] = f"{relative_dir}/response.json"
        try:
            persisted = storage.persist(relative_dir, captured.body, manifest)
            storage.transition_lifecycle(plan.logical_partition_id, batch_id, "PENDING", {"quality_status": quality["status"], "snapshot_path": persisted["snapshot_path"]})
        except (OSError, StorageError) as exc:
            record = error_record("OP_FILE_WRITE", error_catalog, batch_id=batch_id, partition_id=plan.logical_partition_id, exception=exc, attempt_count=len(captured.attempts), evidence_reference="local-storage")
            errors.append(record)
            checkpoint["partitions"][plan.logical_partition_id] = {"state": "FAILED", "quality_status": quality["status"], "batch_id": batch_id, "error_evidence": record}
            storage.save_checkpoint(checkpoint)
            continue
        try:
            persisted_raw = (Path(persisted["snapshot_path"]) / persisted.get("raw_file", "response.json")).read_bytes()
        except OSError:
            persisted_raw = b""
        integrity = validate_integrity_and_provenance(
            persisted_raw, persisted["raw_sha256"], persisted,
            {"source_id", "provider", "batch_id", "logical_partition_id", "location_id", "requested_model", "request_parameters", "requested_start_date", "requested_end_date", "extracted_at_utc", "extraction_started_at_utc", "extraction_completed_at_utc", "http_status", "attempt_count", "execution_status", "data_quality_status", "quality_policy_version", "quality_policy_sha256", "configuration_sha256", "license", "source_reference", "raw_file", "raw_file_relative_path", "raw_file_size_bytes", "raw_sha256"},
        )
        quality["checks"].update(integrity["checks"])
        quality["errors"].extend(integrity["errors"])
        accepted_quality = quality["status"] in {"PASS", "WARNING"} and all(value == "PASS" for value in integrity["checks"].values())
        if not accepted_quality:
            for error in quality["errors"]:
                if error.get("code") in error_catalog.get("errors", {}):
                    errors.append(error_record(error["code"], error_catalog, batch_id=batch_id, partition_id=plan.logical_partition_id, rule_id=error.get("rule_id"), field=error.get("field"), expected=error.get("expected"), observed=error.get("observed"), evidence_reference=persisted["snapshot_path"]))
            storage.transition_lifecycle(plan.logical_partition_id, batch_id, "QUARANTINED", {"quality_status": "FAIL", "manifest_valid": integrity["checks"]["DQ-012"] == "PASS", "checksum_valid": integrity["checks"]["DQ-010"] == "PASS"})
            checkpoint["partitions"][plan.logical_partition_id] = {"state": "QUARANTINED", "quality_status": "FAIL", "batch_id": batch_id, "snapshot_id": batch_id, "error_count": len(quality["errors"])}
            storage.save_checkpoint(checkpoint)
            continue
        payload = json.loads(captured.body)
        content_hash = weather_content_hash(payload, list(variables))
        previous = storage.active_snapshot(plan.logical_partition_id)
        comparison = compare_snapshots(previous, {"raw_sha256": persisted["raw_sha256"], "weather_content_sha256": content_hash, "payload": payload}, list(variables))
        requires_approval = comparison["requires_explicit_selection"]
        approved = plan.logical_partition_id in (approved_changed_partitions or set())
        if requires_approval and not approved:
            record = error_record("OP_APPLICATION", error_catalog, batch_id=batch_id, partition_id=plan.logical_partition_id, expected="explicit changed-content selection approval", observed=comparison["comparison"], evidence_reference=persisted["snapshot_path"], recommended_action="Review and explicitly select this changed snapshot before activation")
            errors.append(record)
            checkpoint["partitions"][plan.logical_partition_id] = {"state": "DEFERRED", "quality_status": quality["status"], "batch_id": batch_id, "snapshot_id": batch_id, "selection_required": True, "comparison": comparison, "error_evidence": record}
            storage.save_checkpoint(checkpoint)
            continue
        storage.record_audit_event(plan.logical_partition_id, batch_id, "prepare", {"previous_snapshot_id": previous["snapshot_id"] if previous else None})
        try:
            storage.activate_snapshot(plan.logical_partition_id, batch_id, {"quality_status": quality["status"], "manifest_valid": integrity["checks"]["DQ-012"] == "PASS", "checksum_valid": integrity["checks"]["DQ-010"] == "PASS", "blocking_incidents": [], "raw_sha256": persisted["raw_sha256"], "configuration_sha256": config_hash, "quality_policy_sha256": policy_hash, "weather_content_sha256": content_hash, "snapshot_path": persisted["snapshot_path"], "requires_explicit_selection": requires_approval, "identical_weather_content": comparison.get("weather_content_identical") is True}, previous_snapshot_id=previous["snapshot_id"] if previous else None, explicitly_approved=requires_approval and approved)
            storage.record_audit_event(plan.logical_partition_id, batch_id, "activation", {"previous_snapshot_id": previous["snapshot_id"] if previous else None})
        except (StorageError, OSError) as exc:
            storage.record_audit_event(plan.logical_partition_id, batch_id, "rollback", {"reason": str(exc), "preserved_snapshot_id": previous["snapshot_id"] if previous else None})
            record = error_record("OP_APPLICATION", error_catalog, batch_id=batch_id, partition_id=plan.logical_partition_id, exception=exc, evidence_reference=persisted["snapshot_path"])
            errors.append(record)
            checkpoint["partitions"][plan.logical_partition_id] = {"state": "FAILED", "quality_status": quality["status"], "batch_id": batch_id, "error_evidence": record}
            storage.save_checkpoint(checkpoint)
            continue
        provider_payload = payload
        for timestamp in provider_payload["hourly"]["time"]:
            logical_records.append((plan.location_id, timestamp))
        final_manifest = {**persisted, "logical_partition_id": plan.logical_partition_id, "location_id": plan.location_id}
        evidence[plan.logical_partition_id] = {
            "quality_status": quality["status"], "quality_checks": quality["checks"],
            "spatial_threshold_status": quality["metrics"].get("spatial_threshold_status"),
            "manifest": final_manifest, "raw_sha256": persisted["raw_sha256"],
            "checksum_valid": integrity["checks"]["DQ-010"] == "PASS", "manifest_valid": integrity["checks"]["DQ-012"] == "PASS",
            "snapshot_status": "ACTIVE", "snapshot_id": batch_id, "blocking_incidents": [],
        }
        checkpoint["partitions"][plan.logical_partition_id] = {"state": "COMPLETED", "quality_status": quality["status"], "batch_id": batch_id, "snapshot_id": batch_id}
        storage.save_checkpoint(checkpoint)

    expected_now = {plan.logical_partition_id for plan in plans}
    all_complete = expected_now == set(checkpoint.get("partitions", {})) and all(item.get("state") == "COMPLETED" for item in checkpoint.get("partitions", {}).values()) and expected_now.issubset(evidence)
    if all_complete and checkpoint.get("incidents"):
        for incident in checkpoint["incidents"]:
            if incident.get("status") == "OPEN":
                incident.update({"status": "RESOLVED", "resolved_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(), "recovery_evidence": {"completed_partition_ids": sorted(expected_now), "evidence_snapshot_ids": sorted(item.get("snapshot_id") for item in evidence.values())}})
        checkpoint["fail_fast_triggered"] = False
        checkpoint["fail_fast_reason"] = None
        checkpoint["halted_partition_id"] = None
        storage.save_checkpoint(checkpoint)
    gate = completion_gate(config, phase, checkpoint, evidence, logical_records, [item["error_id"] for item in errors if item.get("severity") == "critical"], storage=storage, expected_config_sha256=config_hash, expected_policy_sha256=policy_hash)
    partition_reconciliation = reconcile_partitions({plan.logical_partition_id for plan in plans}, checkpoint["partitions"])
    return {"phase": phase, "checkpoint": checkpoint, "partition_evidence": evidence, "logical_records": logical_records, "errors": errors, "partition_reconciliation": partition_reconciliation, "completion_gate": gate, "configuration_sha256": config_hash, "quality_policy_sha256": policy_hash}
