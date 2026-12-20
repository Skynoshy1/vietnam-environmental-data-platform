"""Regression tests for DE-003 Part 2B (REV-007 through REV-012). Offline only."""
from __future__ import annotations

import json
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
import requests

from src.ingestion.open_meteo import OpenMeteoClient, RequestExecutionError
from src.ingestion.pipeline import run_partition_workflow
from src.ingestion.recovery import completion_gate
from src.storage.raw_storage import LocalRawStorage, StorageError
from src.utils.config import load_yaml
from src.validation.quality_engine import expected_timestamps, validate_integrity_and_provenance, validate_response


ENDPOINT = "https://archive-api.open-meteo.com/v1/archive"


from tests.test_de003_part2a import fixture_config


def _load_configs() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    root = Path(__file__).resolve().parent.parent / "configs"
    return (
        fixture_config(),
        load_yaml(root / "retry-policy.yaml", {"schema_version", "connect_timeout_seconds", "read_timeout_seconds", "execution_deadline_seconds", "max_retries", "base_delay_seconds", "backoff_multiplier", "jitter_enabled", "retryable_http_statuses", "respect_retry_after", "retryable_exception_names", "max_total_response_bytes", "pause_on_systemic_failure"}),
        load_yaml(root / "data-quality-rules.yaml", {"schema_version", "policy_version", "null_policy", "rules", "variable_overrides", "spatial_policy"}),
        load_yaml(root / "error-catalog.yaml", {"schema_version", "errors"}),
    )


def _valid_payload(start: date, end: date, *, lat: float = 21.0285, lon: float = 105.8542, include_time_unit: bool = True, variables: dict[str, Any] | None = None) -> bytes:
    stamps = expected_timestamps(start, end)
    vars_cfg = variables or fixture_config()["variables"]
    hourly_units = {name: meta["unit"] for name, meta in vars_cfg.items()}
    if include_time_unit:
        hourly_units["time"] = "iso8601"
    hourly: dict[str, Any] = {"time": stamps}
    for name in vars_cfg:
        hourly[name] = [25.0] * len(stamps)
    body = {
        "latitude": lat,
        "longitude": lon,
        "elevation": 12.0,
        "utc_offset_seconds": 0,
        "timezone": "UTC",
        "model": "era5",
        "hourly_units": hourly_units,
        "hourly": hourly,
    }
    return json.dumps(body).encode("utf-8")


class _StubClient:
    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    def fetch(self, params: dict[str, Any]):
        self.calls.append(dict(params))
        return self.handler(params, len(self.calls))


def _make_captured(body: bytes):
    from src.ingestion.open_meteo import CapturedResponse

    return CapturedResponse(
        body=body,
        status_code=200,
        headers={"Content-Type": "application/json"},
        elapsed_seconds=0.01,
        attempts=[{"attempt": 1, "outcome": "success", "http_status": 200}],
        extracted_at="2026-01-01T00:00:00+00:00",
    )


# --- REV-007: Evidence-based completion gate ---

def _run_phase_a_ok(tmp_path: Path):
    cfg, retry, quality, err_cat = _load_configs()
    storage = LocalRawStorage(tmp_path)
    client = _StubClient(lambda p, _: _make_captured(_valid_payload(date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"]), lat=p["latitude"], lon=p["longitude"])))
    result = run_partition_workflow(config=cfg, phase="smoke_test", client=client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat)
    assert result["completion_gate"]["ready"] is True
    return cfg, storage, result


def test_rev007_completion_gate_rejects_modified_raw_file(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    pid = next(iter(result["partition_evidence"]))
    rel = result["partition_evidence"][pid]["manifest"]["raw_file_relative_path"]
    (storage.root / rel).write_bytes(b'{"tampered": true}')
    gate = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage, expected_config_sha256=result["configuration_sha256"], expected_policy_sha256=result["quality_policy_sha256"])
    assert gate["ready"] is False
    assert "raw_file_checksum_or_size_mismatch_on_disk" in gate["partition_evidence_failures"][pid]


def test_rev007_completion_gate_rejects_deleted_manifest(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    pid = next(iter(result["partition_evidence"]))
    rel = result["partition_evidence"][pid]["manifest"]["raw_file_relative_path"]
    (storage.root / rel).parent.joinpath("manifest.json").unlink()
    gate = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage)
    assert gate["ready"] is False
    assert "manifest_file_missing_on_disk" in gate["partition_evidence_failures"][pid]


def test_rev007_completion_gate_rejects_deleted_lifecycle(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    pid = next(iter(result["partition_evidence"]))
    for lf in (storage.root / "lifecycle").rglob("*.json"):
        lf.unlink()
    gate = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage)
    assert gate["ready"] is False
    assert "lifecycle_missing_or_not_active" in gate["partition_evidence_failures"][pid]


def test_rev007_completion_gate_rejects_policy_hash_mismatch(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    pid = next(iter(result["partition_evidence"]))
    gate = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage, expected_config_sha256=result["configuration_sha256"], expected_policy_sha256="0" * 64)
    assert gate["ready"] is False
    assert "quality_policy_hash_mismatch" in gate["partition_evidence_failures"][pid]


def test_rev007_completion_gate_rejects_snapshot_checkpoint_mismatch(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    pid = next(iter(result["partition_evidence"]))
    result["checkpoint"]["partitions"][pid]["snapshot_id"] = "wrong-snapshot-id"
    gate = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage)
    assert gate["ready"] is False
    assert "snapshot_identity_mismatch" in gate["partition_evidence_failures"][pid]


def test_rev007_completion_gate_rejects_tampered_disk_manifest(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    pid = next(iter(result["partition_evidence"]))
    rel = result["partition_evidence"][pid]["manifest"]["raw_file_relative_path"]
    path = (storage.root / rel).parent / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["batch_id"] = "forged"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    gate = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage)
    assert not gate["ready"]
    assert "disk_manifest_mismatch" in gate["partition_evidence_failures"][pid]


def test_rev007_completion_gate_rejects_tampered_checkpoint_on_disk(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    path = storage.root / "checkpoints" / "open_meteo.json"
    disk = json.loads(path.read_text(encoding="utf-8"))
    disk["partitions"].clear()
    path.write_text(json.dumps(disk), encoding="utf-8")
    gate = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage)
    assert not gate["ready"]
    assert "checkpoint_missing_or_mismatched_on_disk" in gate["partition_evidence_failures"][next(iter(result["partition_evidence"]))]


def test_rev007_completion_gate_rejects_tampered_active_pointer(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    pid = next(iter(result["partition_evidence"]))
    storage.set_active_pointer(pid, "different-snapshot")
    gate = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage)
    assert not gate["ready"]
    assert "active_pointer_mismatch" in gate["partition_evidence_failures"][pid]


def test_rev007_gate_compares_logical_records_in_raw_file(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    pid = next(iter(result["partition_evidence"]))
    evidence = result["partition_evidence"][pid]
    raw_path = storage.root / evidence["manifest"]["raw_file_relative_path"]
    payload = json.loads(raw_path.read_text(encoding="utf-8"))
    payload["hourly"]["time"][0] = "2025-01-01T00:01"
    raw_bytes = json.dumps(payload).encode()
    raw_path.write_bytes(raw_bytes)
    import hashlib
    digest = hashlib.sha256(raw_bytes).hexdigest()
    manifest_path = raw_path.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.update({"raw_sha256": digest, "raw_file_size_bytes": len(raw_bytes)})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    evidence["manifest"].update({"raw_sha256": digest, "raw_file_size_bytes": len(raw_bytes)})
    evidence["raw_sha256"] = digest
    lifecycle_path = storage.root / "lifecycle" / pid / f"{evidence['snapshot_id']}.json"
    lifecycle = json.loads(lifecycle_path.read_text(encoding="utf-8"))
    lifecycle["raw_sha256"] = digest
    lifecycle_path.write_text(json.dumps(lifecycle), encoding="utf-8")
    gate = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage)
    assert not gate["ready"]
    assert "raw_response_logical_records_mismatch" in gate["partition_evidence_failures"][pid]


# --- REV-008: HTTP timeout, worker lifecycle, TLS, Retry-After ---

def test_rev008_timeout_before_headers_and_no_new_worker_while_alive():
    _, retry, _, err_cat = _load_configs()
    policy = {**retry, "execution_deadline_seconds": 0.05, "max_retries": 2}
    release = threading.Event()
    calls = 0

    class _HangingSession:
        def get(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            release.wait(timeout=1.0)
            raise requests.exceptions.ReadTimeout("late")

    client = OpenMeteoClient(ENDPOINT, policy, 1024 * 1024, session=_HangingSession(), error_catalog=err_cat)
    try:
        with pytest.raises(RequestExecutionError) as exc1:
            client.fetch({"latitude": 21.0})
        assert exc1.value.execution_status == "DEFERRED"
        assert exc1.value.error_evidence.get("cleanup_status") == "orphan_worker_alive_socket_cancel_unsupported"
        with pytest.raises(RequestExecutionError) as exc2:
            client.fetch({"latitude": 21.0})
        assert exc2.value.execution_status == "DEFERRED"
        assert calls == 1  # did not spawn a second worker while first was alive
    finally:
        release.set()


def test_rev008_timeout_during_streaming_closes_response():
    _, retry, _, err_cat = _load_configs()
    policy = {**retry, "execution_deadline_seconds": 0.08, "max_retries": 0}
    closed = threading.Event()

    class _SlowStreamResponse:
        status_code = 200
        headers = {"Content-Type": "application/json"}

        def iter_content(self, chunk_size=65536):
            yield b'{"a":'
            time.sleep(0.25)
            yield b"1}"

        def close(self):
            closed.set()

    class _StreamSession:
        def get(self, *args, **kwargs):
            return _SlowStreamResponse()

    client = OpenMeteoClient(ENDPOINT, policy, 1024 * 1024, session=_StreamSession(), error_catalog=err_cat)
    with pytest.raises(RequestExecutionError) as exc:
        client.fetch({"latitude": 21.0})
    assert exc.value.execution_status == "DEFERRED"
    assert closed.is_set()


def test_rev008_tls_error_not_retried():
    _, retry, _, err_cat = _load_configs()
    policy = {**retry, "max_retries": 3, "retryable_exception_names": ["ConnectionError", "ReadTimeout"]}
    calls = 0

    class _TlsSession:
        def get(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            raise requests.exceptions.SSLError("certificate verify failed")

    client = OpenMeteoClient(ENDPOINT, policy, 1024 * 1024, session=_TlsSession(), error_catalog=err_cat)
    with pytest.raises(RequestExecutionError) as exc:
        client.fetch({"latitude": 21.0})
    assert calls == 1
    assert exc.value.error_evidence["error_code"] == "OP_TLS_FAILURE"


def test_rev008_retry_after_floor_and_defer_on_deadline():
    _, retry, _, err_cat = _load_configs()
    policy = {**retry, "execution_deadline_seconds": 0.5, "max_retries": 2, "base_delay_seconds": 0.01}

    class _429Response:
        status_code = 429
        headers = {"Retry-After": "10"}
        def iter_content(self, chunk_size=65536): return iter(())
        def close(self): pass

    class _429Session:
        def get(self, *args, **kwargs):
            return _429Response()

    client = OpenMeteoClient(ENDPOINT, policy, 1024 * 1024, session=_429Session(), error_catalog=err_cat)
    with pytest.raises(RequestExecutionError) as exc:
        client.fetch({"latitude": 21.0})
    assert exc.value.execution_status == "DEFERRED"
    assert exc.value.http_status == 429


# --- REV-009: Fail Fast and DEFERRED ---

def test_rev009_fail_fast_stops_subsequent_requests_on_429(tmp_path: Path):
    cfg, retry, quality, err_cat = _load_configs()
    storage = LocalRawStorage(tmp_path)

    def _handler(params, count):
        raise RequestExecutionError("rate limited", [{"attempt": 1}], {"error_id": "e1", "error_code": "OP_HTTP_429", "severity": "error"}, execution_status="DEFERRED", http_status=429)

    client = _StubClient(_handler)
    result = run_partition_workflow(config=cfg, phase="multi_location_test", client=client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat)
    assert len(client.calls) == 1
    assert result["checkpoint"]["fail_fast_triggered"] is True
    first_pid = next(iter(result["checkpoint"]["partitions"]))
    assert result["checkpoint"]["partitions"][first_pid]["state"] == "DEFERRED"


# --- REV-010: Resume from checkpoint and idempotency ---

def test_rev010_resume_skips_completed_partitions_and_fetches_incomplete(tmp_path: Path):
    cfg, retry, quality, err_cat = _load_configs()
    storage = LocalRawStorage(tmp_path)
    # Run 1: succeed first, fail second with 400 (partition-scoped)
    def _handler1(params, count):
        if count == 1:
            return _make_captured(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]), lat=params["latitude"], lon=params["longitude"]))
        raise RequestExecutionError("bad request", [{"attempt": 1}], {"error_id": "e2", "error_code": "OP_HTTP_CLIENT", "severity": "error"}, execution_status="FAILED", http_status=400)

    c1 = _StubClient(_handler1)
    r1 = run_partition_workflow(config=cfg, phase="multi_location_test", client=c1, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat)
    assert len(c1.calls) == 3

    # Run 2 (resume): should NOT re-fetch partition 1, only fetch failed partitions 2 & 3
    c2 = _StubClient(lambda p, _: _make_captured(_valid_payload(date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"]), lat=p["latitude"], lon=p["longitude"])))
    r2 = run_partition_workflow(config=cfg, phase="multi_location_test", client=c2, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat, mode="resume")
    assert len(c2.calls) == 2
    assert r2["completion_gate"]["ready"] is True


def test_rev010_corrupted_checkpoint_raises_storage_error(tmp_path: Path):
    storage = LocalRawStorage(tmp_path)
    cp_path = tmp_path / "checkpoints" / "open_meteo.json"
    cp_path.parent.mkdir(parents=True, exist_ok=True)
    cp_path.write_text("{corrupted", encoding="utf-8")
    with pytest.raises(StorageError):
        storage.load_checkpoint()


# --- REV-011: Safe snapshot activation & rollback ---

def test_rev011_failed_activation_preserves_previous_active_snapshot(tmp_path: Path, monkeypatch):
    cfg, retry, quality, err_cat = _load_configs()
    storage = LocalRawStorage(tmp_path)
    c1 = _StubClient(lambda p, _: _make_captured(_valid_payload(date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"]), lat=p["latitude"], lon=p["longitude"])))
    r1 = run_partition_workflow(config=cfg, phase="smoke_test", client=c1, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat)
    first_pid = next(iter(r1["partition_evidence"]))
    prev_snap = r1["partition_evidence"][first_pid]["snapshot_id"]

    orig_transition = storage.transition_lifecycle
    def _fail_on_active(pid, snap_id, target, metadata, explicit_approval=False):
        if target == "ACTIVE" and pid == first_pid:
            raise StorageError("simulated disk failure on ACTIVE")
        return orig_transition(pid, snap_id, target, metadata, explicit_approval=explicit_approval)

    monkeypatch.setattr(storage, "transition_lifecycle", _fail_on_active)
    run_partition_workflow(config=cfg, phase="smoke_test", client=c1, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat, mode="refresh")
    active = storage.active_snapshot(first_pid)
    assert active is not None
    assert active["snapshot_id"] == prev_snap
    assert active["state"] == "ACTIVE"


@pytest.mark.parametrize("fault_point", ["new_active", "pointer_swapped", "old_superseded"])
def test_rev011_fault_injection_rolls_back_lifecycle_and_pointer(tmp_path: Path, monkeypatch, fault_point: str):
    cfg, retry, quality, err_cat = _load_configs()
    storage = LocalRawStorage(tmp_path)
    client = _StubClient(lambda p, _: _make_captured(_valid_payload(date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"]), lat=p["latitude"], lon=p["longitude"])))
    first = run_partition_workflow(config=cfg, phase="smoke_test", client=client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat)
    pid = next(iter(first["partition_evidence"]))
    old_id = first["partition_evidence"][pid]["snapshot_id"]
    fired = False
    transition = storage.transition_lifecycle
    set_pointer = storage.set_active_pointer

    def injected_transition(partition, snapshot, target, metadata, explicit_approval=False):
        nonlocal fired
        result = transition(partition, snapshot, target, metadata, explicit_approval=explicit_approval)
        trigger = (fault_point == "new_active" and target == "ACTIVE" and snapshot != old_id) or (fault_point == "old_superseded" and target == "SUPERSEDED")
        if trigger and not fired:
            fired = True
            raise OSError("injected post-transition crash")
        return result

    def injected_pointer(partition, snapshot):
        nonlocal fired
        result = set_pointer(partition, snapshot)
        if fault_point == "pointer_swapped" and snapshot != old_id and not fired:
            fired = True
            raise OSError("injected post-pointer crash")
        return result

    monkeypatch.setattr(storage, "transition_lifecycle", injected_transition)
    monkeypatch.setattr(storage, "set_active_pointer", injected_pointer)
    run_partition_workflow(config=cfg, phase="smoke_test", client=client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat, mode="refresh")
    assert fired
    active = storage.active_snapshot(pid)
    assert active and active["snapshot_id"] == old_id and active["state"] == "ACTIVE"
    assert storage.get_active_pointer(pid) == old_id
    lifecycle = [json.loads(p.read_text(encoding="utf-8")) for p in (storage.root / "lifecycle" / pid).glob("*.json")]
    assert sum(item["state"] == "ACTIVE" for item in lifecycle) == 1


def test_rev011_process_crash_journal_recovers_previous_active_snapshot(tmp_path: Path):
    cfg, retry, quality, err_cat = _load_configs()
    storage = LocalRawStorage(tmp_path)
    client = _StubClient(lambda p, _: _make_captured(_valid_payload(date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"]), lat=p["latitude"], lon=p["longitude"])))
    first = run_partition_workflow(config=cfg, phase="smoke_test", client=client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat)
    pid = next(iter(first["partition_evidence"]))
    old_id = first["partition_evidence"][pid]["snapshot_id"]
    second = run_partition_workflow(config=cfg, phase="smoke_test", client=client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat, mode="refresh")
    new_id = second["checkpoint"]["partitions"][pid]["snapshot_id"]
    journal_path = next((storage.root / "activation_transactions").glob("*.json"))
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    assert journal["phase"] == "COMMITTED"
    journal["phase"] = "POINTER_SWAPPED"
    journal_path.write_text(json.dumps(journal), encoding="utf-8")
    recovered_active = storage.active_snapshot(pid)
    assert recovered_active and recovered_active["snapshot_id"] == old_id
    assert storage.get_active_pointer(pid) == old_id
    assert json.loads((storage.root / "lifecycle" / pid / f"{new_id}.json").read_text(encoding="utf-8"))["state"] == "REJECTED"


# --- REV-012: Response validation & manifest ---

def test_rev012_null_metadata_rejected_by_integrity():
    raw = b'{"ok": true}'
    from src.validation.quality_engine import sha256_bytes
    sha = sha256_bytes(raw)
    manifest = {"raw_sha256": sha, "raw_file_size_bytes": len(raw), "provider": None, "source_id": "open_meteo"}
    res = validate_integrity_and_provenance(raw, sha, manifest, {"provider", "source_id"})
    assert res["checks"]["DQ-012"] == "FAIL"
    assert "provider" in res["errors"][0]["observed"]


def test_rev012_null_hourly_time_returns_structured_error_without_crash():
    _, _, quality, _ = _load_configs()
    cfg, _, _, _ = _load_configs()
    start = date(2025, 1, 1)
    body = json.loads(_valid_payload(start, start))
    body["hourly"]["time"] = None
    res = validate_response(json.dumps(body).encode("utf-8"), start, start, cfg["variables"], quality["null_policy"], expected_units={k: v["unit"] for k, v in cfg["variables"].items()})
    assert res["status"] == "FAIL"
    assert res["checks"]["DQ-003"] == "FAIL"


def test_rev012_hourly_units_with_time_field_accepted():
    cfg, _, quality, _ = _load_configs()
    start = date(2025, 1, 1)
    raw = _valid_payload(start, start, include_time_unit=True)
    res = validate_response(raw, start, start, cfg["variables"], quality["null_policy"], expected_units={k: v["unit"] for k, v in cfg["variables"].items()})
    assert res["checks"]["DQ-002"] == "PASS"
    assert res["checks"]["DQ-008"] == "PASS"


def test_rev012_malformed_hourly_time_is_quarantined_before_gate(tmp_path: Path):
    cfg, retry, quality, err_cat = _load_configs()
    storage = LocalRawStorage(tmp_path)
    def malformed(params, _):
        body = json.loads(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]), lat=params["latitude"], lon=params["longitude"]))
        body["hourly"]["time"] = None
        return _make_captured(json.dumps(body).encode())
    result = run_partition_workflow(config=cfg, phase="smoke_test", client=_StubClient(malformed), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat)
    pid = next(iter(result["checkpoint"]["partitions"]))
    item = result["checkpoint"]["partitions"][pid]
    assert item["state"] == "QUARANTINED"
    assert not result["completion_gate"]["ready"]
    snap = item["snapshot_id"]
    assert storage.get_active_pointer(pid) is None
    lifecycle = json.loads((storage.root / "lifecycle" / pid / f"{snap}.json").read_text(encoding="utf-8"))
    assert lifecycle["state"] == "QUARANTINED"
    assert any(record.get("rule_id") == "DQ-003" for record in result["errors"])
    raw_path = next(storage.root.glob(f"open_meteo/**/batch_id={snap}/response.json"))
    assert json.loads(raw_path.read_text(encoding="utf-8"))["hourly"]["time"] is None


def test_rev012_metadata_field_schema_rejects_wrong_types_and_nonfinite_values():
    from src.validation.quality_engine import sha256_bytes
    raw = b"{}"
    base = {"source_id": "SRC-001", "provider": "Open-Meteo", "http_status": 200, "request_duration_seconds": 0.1}
    assert validate_integrity_and_provenance(raw, sha256_bytes(raw), base, set(base))["checks"]["DQ-012"] == "PASS"
    for key, value in (("provider", ["Open-Meteo"]), ("http_status", True), ("request_duration_seconds", float("nan")), ("request_duration_seconds", float("inf"))):
        bad = dict(base, **{key: value})
        result = validate_integrity_and_provenance(raw, sha256_bytes(raw), bad, set(base))
        assert result["checks"]["DQ-012"] == "FAIL"
        metadata_error = next(error for error in result["errors"] if error["code"] == "DQ_METADATA_MISSING")
        assert key in metadata_error["observed"]


def test_rev009_open_incident_blocks_gate_until_resolved(tmp_path: Path):
    cfg, storage, result = _run_phase_a_ok(tmp_path)
    result["checkpoint"].setdefault("incidents", []).append({"incident_id": "429-incident", "status": "OPEN", "error_code": "OP_HTTP_429"})
    storage.save_checkpoint(result["checkpoint"])
    blocked = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage)
    assert not blocked["ready"]
    result["checkpoint"]["incidents"][0].update({"status": "RESOLVED", "recovery_evidence": {"snapshot_ids": [result["partition_evidence"][next(iter(result["partition_evidence"]))]["snapshot_id"]]}})
    storage.save_checkpoint(result["checkpoint"])
    accepted = completion_gate(cfg, "smoke_test", result["checkpoint"], result["partition_evidence"], result["logical_records"], storage=storage)
    assert accepted["ready"]


def test_rev009_resume_closes_fail_fast_incident_only_with_full_recovery(tmp_path: Path):
    cfg, retry, quality, err_cat = _load_configs()
    storage = LocalRawStorage(tmp_path)
    def limited(_params, _):
        raise RequestExecutionError("limited", [], {"error_id": "429-id", "error_code": "OP_HTTP_429", "severity": "error", "timestamp_utc": "2026-01-01T00:00:00+00:00"}, execution_status="DEFERRED", http_status=429)
    first = run_partition_workflow(config=cfg, phase="multi_location_test", client=_StubClient(limited), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat)
    assert not first["completion_gate"]["ready"]
    incident = first["checkpoint"]["incidents"][0]
    assert incident["status"] == "OPEN"
    assert first["checkpoint"]["partitions"][incident["partition_id"]]["state"] == "DEFERRED"
    recovered = run_partition_workflow(config=cfg, phase="multi_location_test", client=_StubClient(lambda p, _: _make_captured(_valid_payload(date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"]), lat=p["latitude"], lon=p["longitude"]))), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=err_cat, mode="resume")
    assert recovered["completion_gate"]["ready"]
    assert recovered["checkpoint"]["incidents"][0]["status"] == "RESOLVED"
    assert recovered["checkpoint"]["incidents"][0]["recovery_evidence"]["evidence_snapshot_ids"]


@pytest.mark.parametrize("streaming", [False, True])
def test_rev008_caller_deadline_is_hard_even_when_close_blocks(streaming: bool):
    _, retry, _, err_cat = _load_configs()
    policy = {**retry, "execution_deadline_seconds": 0.06, "max_retries": 0}
    class SlowResponse:
        status_code = 200
        headers = {}
        def iter_content(self, chunk_size=65536):
            if streaming:
                yield b"{"
                time.sleep(0.3)
                yield b"}"
            return
        def close(self):
            time.sleep(0.3)
    class Session:
        def get(self, *args, **kwargs):
            if not streaming:
                time.sleep(0.3)
            return SlowResponse()
    client = OpenMeteoClient(ENDPOINT, policy, 1024, session=Session(), error_catalog=err_cat)
    started = time.monotonic()
    with pytest.raises(RequestExecutionError):
        client.fetch({"latitude": 21.0})
    assert time.monotonic() - started < 0.16
