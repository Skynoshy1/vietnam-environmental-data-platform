"""Atomic local raw snapshots, manifests and lifecycle metadata."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class StorageError(OSError):
    pass


def _contained(root: Path, target: Path) -> Path:
    root_resolved = root.resolve()
    target_resolved = target.resolve()
    if target_resolved != root_resolved and root_resolved not in target_resolved.parents:
        raise StorageError(f"path escapes configured root: {target}")
    return target_resolved


class LocalRawStorage:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def persist(self, relative_dir: str, body: bytes, manifest: dict[str, Any]) -> dict[str, Any]:
        target = _contained(self.root, self.root / relative_dir)
        if target.exists():
            raise StorageError(f"immutable batch path already exists: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=target.parent))
        stage = _contained(self.root, stage)
        raw_hash = hashlib.sha256(body).hexdigest()
        document = dict(manifest)
        document.pop("snapshot_status", None)
        document.update({"raw_file": "response.json", "raw_file_size_bytes": len(body), "raw_sha256": raw_hash})
        try:
            data_path = stage / "response.json"
            with data_path.open("xb") as output:
                output.write(body)
                output.flush()
                os.fsync(output.fileno())
            if data_path.stat().st_size != len(body) or hashlib.sha256(data_path.read_bytes()).hexdigest() != raw_hash:
                raise StorageError("raw artifact size or checksum verification failed")
            manifest_path = stage / "manifest.json"
            with manifest_path.open("x", encoding="utf-8", newline="\n") as output:
                json.dump(document, output, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                output.flush()
                os.fsync(output.fileno())
            if not json.loads(manifest_path.read_text(encoding="utf-8")):
                raise StorageError("manifest verification failed")
            _contained(self.root, target)
            os.replace(stage, target)
            return {**document, "snapshot_status": "PENDING", "snapshot_path": str(target)}
        except Exception:
            quarantine = self.root / "quarantine" / f"{target.name}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
            quarantine.parent.mkdir(parents=True, exist_ok=True)
            if stage.exists():
                try:
                    os.replace(stage, _contained(self.root, quarantine))
                except OSError:
                    shutil.rmtree(stage, ignore_errors=True)
            raise

    @staticmethod
    def build_manifest(*, config: dict[str, Any], plan: Any, params: dict[str, Any], captured: Any, quality: dict[str, Any], config_hash: str, quality_policy_version: str, batch_id: str, error_references: list[str] | None = None) -> dict[str, Any]:
        """Build provenance without inventing values absent from response or execution."""
        try:
            import json
            payload = json.loads(captured.body)
        except (ValueError, TypeError):
            payload = {}
        hourly = payload.get("hourly", {}) if isinstance(payload, dict) else {}
        timestamps = hourly.get("time", []) if isinstance(hourly, dict) else []
        if not isinstance(timestamps, list):
            timestamps = []
        attempts = captured.attempts if isinstance(captured.attempts, list) else []
        extraction_started_at = next((item.get("started_at") for item in attempts if isinstance(item, dict) and isinstance(item.get("started_at"), str)), None)
        if extraction_started_at is None:
            try:
                extraction_started_at = (datetime.fromisoformat(captured.extracted_at) - timedelta(seconds=float(captured.elapsed_seconds))).isoformat()
            except (TypeError, ValueError, OverflowError):
                extraction_started_at = None
        metrics = quality.get("metrics", {})
        return {
            "manifest_schema_version": "1.0",
            "source_id": config["source"]["source_id"],
            "provider": config["source"]["provider"],
            "batch_id": batch_id,
            "logical_partition_id": plan.logical_partition_id,
            "location_id": plan.location_id,
            "requested_coordinates": {"latitude": plan.latitude, "longitude": plan.longitude},
            "returned_coordinates": {"latitude": payload.get("latitude"), "longitude": payload.get("longitude")} if isinstance(payload, dict) else None,
            "requested_returned_distance_km": metrics.get("requested_returned_distance_km"),
            "spatial_quality_status": quality.get("checks", {}).get("DQ-011", "NOT_EVALUATED"),
            "spatial_threshold_status": metrics.get("spatial_threshold_status", "PENDING_EVIDENCE"),
            "spatial_policy": metrics.get("spatial_policy"),
            "requested_model": config["source"]["model"],
            "provider_confirmed_model": payload.get("model") if isinstance(payload, dict) else None,
            "provider_model_identified": bool(isinstance(payload, dict) and payload.get("model")),
            "request_parameters": dict(params),
            "requested_start_date": plan.start_date.isoformat(),
            "requested_end_date": plan.end_date.isoformat(),
            "granularity": config["source"]["granularity"],
            "timezone": payload.get("timezone") if isinstance(payload, dict) else None,
            "response_units": payload.get("hourly_units") if isinstance(payload, dict) else None,
            "extracted_at_utc": captured.extracted_at,
            "extraction_started_at_utc": extraction_started_at,
            "extraction_completed_at_utc": captured.extracted_at,
            "request_duration_seconds": captured.elapsed_seconds,
            "http_status": captured.status_code,
            "response_received": True,
            "attempt_count": len(captured.attempts),
            "retry_count": max(0, len(captured.attempts) - 1),
            "attempts": attempts,
            "expected_timestamp_count": plan.expected_timestamps,
            "actual_timestamp_count": len(timestamps),
            "unique_timestamp_count": metrics.get("unique_timestamp_count"),
            "missing_timestamp_count": metrics.get("missing_timestamp_count"),
            "duplicate_timestamp_count": max(0, len(timestamps) - len(set(timestamps))) if all(isinstance(value, str) for value in timestamps) else None,
            "null_counts_by_variable": metrics.get("null_counts", {}),
            "null_ratios_by_variable": metrics.get("null_ratios", {}),
            "execution_status": "RESPONSE_CAPTURED",
            "data_quality_status": quality.get("status", "NOT_EVALUATED"),
            "quality_policy_version": quality_policy_version,
            "configuration_sha256": config_hash,
            "license": config["source"]["license"],
            "source_reference": config["source"]["source_reference"],
            "error_references": error_references or [],
        }

    def select_active_version(self, logical_partition_id: str, snapshot_id: str, candidates: list[dict[str, Any]], explicitly_selected: bool = False) -> dict[str, Any]:
        """Select only integrity-checked, quality-accepted ACTIVE candidates."""
        candidate_ids = {item.get("snapshot_id") for item in candidates}
        if snapshot_id not in candidate_ids:
            raise StorageError("selected snapshot is not a known candidate")
        selected = next(item for item in candidates if item.get("snapshot_id") == snapshot_id)
        if selected.get("lifecycle_state") != "ACTIVE" or selected.get("quality_status") not in {"PASS", "WARNING"} or selected.get("checksum_valid") is not True or selected.get("manifest_valid") is not True:
            raise StorageError("failed, pending or unverified snapshots cannot be selected ACTIVE")
        changed_candidates = [item for item in candidates if item.get("weather_content_changed")]
        if changed_candidates and not explicitly_selected:
            raise StorageError("changed weather content requires explicit version selection")
        return {"logical_partition_id": logical_partition_id, "active_snapshot_id": snapshot_id, "selected_at_utc": datetime.now(timezone.utc).isoformat(), "selection_basis": "explicit" if explicitly_selected else "only_candidate_or_identical_content"}

    def transition_lifecycle(self, logical_partition_id: str, snapshot_id: str, target: str, metadata: dict[str, Any], *, explicit_approval: bool = False) -> Path:
        allowed_states = {"PENDING", "ACTIVE", "SUPERSEDED", "QUARANTINED", "REJECTED"}
        if target not in allowed_states:
            raise ValueError(f"unsupported lifecycle state {target}")
        path = _contained(self.root, self.root / "lifecycle" / logical_partition_id / f"{snapshot_id}.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        current = json.loads(path.read_text(encoding="utf-8"))["state"] if path.exists() else None
        transitions = {None: {"PENDING", "QUARANTINED", "REJECTED"}, "PENDING": {"ACTIVE", "QUARANTINED", "REJECTED"}, "ACTIVE": {"SUPERSEDED", "QUARANTINED"}, "SUPERSEDED": set(), "QUARANTINED": set(), "REJECTED": set()}
        if metadata.get("rollback_activation_id") and current == "ACTIVE" and target == "REJECTED":
            transitions["ACTIVE"].add("REJECTED")
        if metadata.get("rollback_activation_id") and current == "SUPERSEDED" and target == "ACTIVE":
            transitions["SUPERSEDED"].add("ACTIVE")
        if target not in transitions[current]:
            raise StorageError(f"invalid lifecycle transition {current!r} -> {target!r}")
        if target == "ACTIVE":
            if metadata.get("quality_status") not in {"PASS", "WARNING"} or metadata.get("manifest_valid") is not True or metadata.get("checksum_valid") is not True or metadata.get("blocking_incidents"):
                raise StorageError("ACTIVE requires accepted quality, valid manifest/checksum and no blocking incidents")
            if metadata.get("requires_explicit_selection") and not explicit_approval:
                raise StorageError("changed content requires explicit version selection approval")
        if current == "ACTIVE" and target == "SUPERSEDED" and not explicit_approval and metadata.get("identical_weather_content") is not True:
            raise StorageError("superseding an ACTIVE snapshot requires explicit approval")
        event = {"event_id": str(uuid.uuid4()), "event_type": "TRANSITION_PREPARED", "logical_partition_id": logical_partition_id, "snapshot_id": snapshot_id, "from_state": current, "to_state": target, "timestamp_utc": datetime.now(timezone.utc).isoformat(), "explicit_approval": explicit_approval, "metadata": metadata}
        events = _contained(self.root, path.parent / "events")
        events.mkdir(parents=True, exist_ok=True)
        event_path = _contained(self.root, events / f"{event['event_id']}.json")
        with event_path.open("x", encoding="utf-8") as stream:
            json.dump(event, stream, ensure_ascii=False, sort_keys=True)
        temp = path.with_suffix(".tmp")
        with temp.open("x", encoding="utf-8") as stream:
            json.dump({"logical_partition_id": logical_partition_id, "snapshot_id": snapshot_id, "state": target, "updated_at_utc": event["timestamp_utc"], **metadata}, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        committed = {**event, "event_id": str(uuid.uuid4()), "event_type": "TRANSITION_COMMITTED", "prepared_event_id": event["event_id"], "committed_at_utc": datetime.now(timezone.utc).isoformat()}
        with _contained(self.root, events / f"{committed['event_id']}.json").open("x", encoding="utf-8") as stream:
            json.dump(committed, stream, ensure_ascii=False, sort_keys=True)
        return path

    def write_lifecycle(self, logical_partition_id: str, snapshot_id: str, state: str, metadata: dict[str, Any]) -> Path:
        """Compatibility entry point; only first-state PENDING is safe to create."""
        return self.transition_lifecycle(logical_partition_id, snapshot_id, state, metadata)

    def active_snapshot(self, logical_partition_id: str) -> dict[str, Any] | None:
        self.recover_pending_activations()
        folder = _contained(self.root, self.root / "lifecycle" / logical_partition_id)
        if not folder.exists():
            return None
        active = []
        for state_path in folder.glob("*.json"):
            record = json.loads(state_path.read_text(encoding="utf-8"))
            if record.get("state") == "ACTIVE":
                active.append(record)
        if len(active) > 1:
            raise StorageError(f"multiple ACTIVE snapshots found for {logical_partition_id}")
        return active[0] if active else None

    def _activation_journal_path(self, logical_partition_id: str) -> Path:
        safe_id = logical_partition_id.replace("/", "__").replace(":", "_")
        return _contained(self.root, self.root / "activation_transactions" / f"{safe_id}.json")

    def _write_activation_journal(self, journal: dict[str, Any]) -> None:
        path = self._activation_journal_path(journal["logical_partition_id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        if temp.exists():
            temp.unlink()
        with temp.open("x", encoding="utf-8") as stream:
            json.dump(journal, stream, sort_keys=True, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)

    def activate_snapshot(self, logical_partition_id: str, snapshot_id: str, metadata: dict[str, Any], *, previous_snapshot_id: str | None, explicitly_approved: bool = False) -> None:
        """Activate with a durable journal; failures roll back pointer and lifecycle state."""
        self.recover_pending_activations()
        operation_id = str(uuid.uuid4())
        journal = {
            "schema_version": "1.0", "operation_id": operation_id,
            "logical_partition_id": logical_partition_id, "new_snapshot_id": snapshot_id,
            "previous_snapshot_id": previous_snapshot_id, "phase": "PREPARED",
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        if previous_snapshot_id:
            previous_path = _contained(self.root, self.root / "lifecycle" / logical_partition_id / f"{previous_snapshot_id}.json")
            if not previous_path.exists():
                raise StorageError("previous snapshot lifecycle record is missing")
            journal["previous_lifecycle_record"] = json.loads(previous_path.read_text(encoding="utf-8"))
        journal_path = self._activation_journal_path(logical_partition_id)
        if journal_path.exists():
            try:
                prior_journal = json.loads(journal_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise StorageError(f"corrupted activation journal exists: {journal_path}") from exc
            if prior_journal.get("phase") not in {"COMMITTED", "ROLLED_BACK"}:
                raise StorageError(f"unresolved activation journal exists: {journal_path}")
        self._write_activation_journal(journal)
        try:
            self.transition_lifecycle(logical_partition_id, snapshot_id, "ACTIVE", metadata, explicit_approval=explicitly_approved)
            journal["phase"] = "NEW_ACTIVE"
            self._write_activation_journal(journal)
            self.set_active_pointer(logical_partition_id, snapshot_id)
            journal["phase"] = "POINTER_SWAPPED"
            self._write_activation_journal(journal)
            if previous_snapshot_id and previous_snapshot_id != snapshot_id:
                self.transition_lifecycle(
                    logical_partition_id, previous_snapshot_id, "SUPERSEDED",
                    {"replacement_snapshot_id": snapshot_id, "identical_weather_content": metadata.get("identical_weather_content", False), "activation_operation_id": operation_id},
                    explicit_approval=explicitly_approved or metadata.get("identical_weather_content") is True,
                )
                journal["phase"] = "PREVIOUS_SUPERSEDED"
                self._write_activation_journal(journal)
            journal["phase"] = "COMMITTED"
            journal["committed_at_utc"] = datetime.now(timezone.utc).isoformat()
            self._write_activation_journal(journal)
        except Exception as exc:
            try:
                self._rollback_activation(journal, str(exc))
            except Exception as rollback_exc:
                journal["phase"] = "RECOVERY_REQUIRED"
                journal["failure"] = str(exc)
                journal["rollback_failure"] = str(rollback_exc)
                self._write_activation_journal(journal)
                raise StorageError(f"activation failed and rollback requires recovery: {rollback_exc}") from exc
            raise

    def _rollback_activation(self, journal: dict[str, Any], reason: str) -> None:
        logical_partition_id = journal["logical_partition_id"]
        new_snapshot_id = journal["new_snapshot_id"]
        previous_snapshot_id = journal.get("previous_snapshot_id")
        operation_id = journal["operation_id"]
        if previous_snapshot_id:
            previous_path = _contained(self.root, self.root / "lifecycle" / logical_partition_id / f"{previous_snapshot_id}.json")
            if not previous_path.exists():
                raise StorageError("previous snapshot lifecycle record is missing during rollback")
            previous = json.loads(previous_path.read_text(encoding="utf-8"))
            if previous.get("state") == "SUPERSEDED":
                original = journal.get("previous_lifecycle_record", {})
                metadata = {key: value for key, value in original.items() if key not in {"state", "updated_at_utc", "logical_partition_id", "snapshot_id"}}
                metadata["rollback_activation_id"] = operation_id
                self.transition_lifecycle(logical_partition_id, previous_snapshot_id, "ACTIVE", metadata, explicit_approval=True)
            elif previous.get("state") != "ACTIVE":
                raise StorageError("previous snapshot is not ACTIVE or recoverable during rollback")
            self.set_active_pointer(logical_partition_id, previous_snapshot_id)
        else:
            self.clear_active_pointer(logical_partition_id)
        new_path = _contained(self.root, self.root / "lifecycle" / logical_partition_id / f"{new_snapshot_id}.json")
        if new_path.exists():
            new_state = json.loads(new_path.read_text(encoding="utf-8")).get("state")
            if new_state == "ACTIVE":
                self.transition_lifecycle(logical_partition_id, new_snapshot_id, "REJECTED", {"rollback_activation_id": operation_id, "rollback_reason": reason}, explicit_approval=True)
            elif new_state == "PENDING":
                self.transition_lifecycle(logical_partition_id, new_snapshot_id, "REJECTED", {"rollback_activation_id": operation_id, "rollback_reason": reason})
        journal["phase"] = "ROLLED_BACK"
        journal["rollback_reason"] = reason
        journal["rolled_back_at_utc"] = datetime.now(timezone.utc).isoformat()
        self._write_activation_journal(journal)
        self.record_audit_event(logical_partition_id, new_snapshot_id, "activation_rollback", {"operation_id": operation_id, "restored_snapshot_id": previous_snapshot_id, "reason": reason})

    def recover_pending_activations(self) -> None:
        directory = _contained(self.root, self.root / "activation_transactions")
        if not directory.exists():
            return
        for path in directory.glob("*.json"):
            try:
                journal = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise StorageError(f"corrupted activation journal: {path}") from exc
            if not isinstance(journal, dict) or journal.get("phase") in {"COMMITTED", "ROLLED_BACK"}:
                continue
            self._rollback_activation(journal, "recovered incomplete activation transaction")

    def rollback_committed_activation(self, logical_partition_id: str, snapshot_id: str, reason: str) -> None:
        """Roll back a committed activation when the final acceptance gate rejects it."""
        path = self._activation_journal_path(logical_partition_id)
        if not path.exists():
            raise StorageError("activation journal is missing; cannot safely roll back rejected activation")
        try:
            journal = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StorageError("activation journal is unreadable; cannot safely roll back rejected activation") from exc
        if not isinstance(journal, dict) or journal.get("phase") != "COMMITTED" or journal.get("new_snapshot_id") != snapshot_id:
            raise StorageError("activation journal does not identify the committed snapshot to roll back")
        self._rollback_activation(journal, reason)

    def set_active_pointer(self, logical_partition_id: str, snapshot_id: str) -> Path:
        safe_id = logical_partition_id.replace("/", "__").replace(":", "_")
        path = _contained(self.root, self.root / "active_pointers" / f"{safe_id}.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        payload = {"logical_partition_id": logical_partition_id, "snapshot_id": snapshot_id, "updated_at_utc": datetime.now(timezone.utc).isoformat()}
        with temp.open("w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        return path

    def get_active_pointer(self, logical_partition_id: str) -> str | None:
        safe_id = logical_partition_id.replace("/", "__").replace(":", "_")
        path = _contained(self.root, self.root / "active_pointers" / f"{safe_id}.json")
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data.get("snapshot_id") if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def clear_active_pointer(self, logical_partition_id: str) -> None:
        safe_id = logical_partition_id.replace("/", "__").replace(":", "_")
        path = _contained(self.root, self.root / "active_pointers" / f"{safe_id}.json")
        if path.exists():
            path.unlink()

    def record_audit_event(self, logical_partition_id: str, snapshot_id: str, event: str, details: dict[str, Any] | None = None) -> Path:
        safe_id = logical_partition_id.replace("/", "__").replace(":", "_")
        path = _contained(self.root, self.root / "audit" / f"{safe_id}.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"timestamp_utc": datetime.now(timezone.utc).isoformat(), "logical_partition_id": logical_partition_id, "snapshot_id": snapshot_id, "event": event, "details": details or {}}
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return path

    def save_checkpoint(self, checkpoint: dict[str, Any]) -> Path:
        path = _contained(self.root, self.root / "checkpoints" / "open_meteo.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        with temp.open("w", encoding="utf-8") as stream:
            json.dump(checkpoint, stream, sort_keys=True, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        return path

    def load_checkpoint(self) -> dict[str, Any] | None:
        path = _contained(self.root, self.root / "checkpoints" / "open_meteo.json")
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StorageError(f"corrupted checkpoint file: {path}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("partitions"), dict):
            raise StorageError(f"invalid checkpoint structure: {path}")
        return data
