"""Atomic local raw snapshots, manifests and lifecycle metadata."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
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
            "request_duration_seconds": captured.elapsed_seconds,
            "http_status": captured.status_code,
            "response_received": True,
            "attempt_count": len(captured.attempts),
            "retry_count": max(0, len(captured.attempts) - 1),
            "attempts": captured.attempts,
            "expected_timestamp_count": plan.expected_timestamps,
            "actual_timestamp_count": len(timestamps),
            "unique_timestamp_count": metrics.get("unique_timestamp_count"),
            "missing_timestamp_count": metrics.get("missing_timestamp_count"),
            "duplicate_timestamp_count": max(0, len(timestamps) - len(set(timestamps))) if isinstance(timestamps, list) and all(isinstance(value, str) for value in timestamps) else None,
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
