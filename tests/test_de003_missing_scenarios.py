"""Offline regression coverage for remaining DE-003 planned TC scenarios."""
from __future__ import annotations

import json
import socket
from datetime import date
from pathlib import Path

import pytest
import requests

from src.ingestion.open_meteo import OpenMeteoClient, RequestExecutionError
from src.ingestion.pipeline import run_partition_workflow
from src.storage.raw_storage import LocalRawStorage
from src.validation.quality_engine import expected_timestamps, validate_integrity_and_provenance, validate_response
from tests.test_de003_part2b import ENDPOINT, _StubClient, _load_configs, _make_captured, _valid_payload


def _validate(body: bytes, start: date = date(2025, 1, 1), days: int = 7):
    config, _, quality, _ = _load_configs()
    end = date.fromordinal(start.toordinal() + days - 1)
    return validate_response(
        body, start, end, config["variables"], quality["null_policy"],
        expected_units={key: value["unit"] for key, value in config["variables"].items()},
        expected_model=config["source"]["model"],
    )


def _synthetic_client():
    return _StubClient(lambda params, _: _make_captured(_valid_payload(
        date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]),
        lat=params["latitude"], lon=params["longitude"],
    )))


def test_tc003_duplicate_timestamps_fail_uniqueness():
    body = json.loads(_valid_payload(date(2025, 1, 1), date(2025, 1, 7)))
    body["hourly"]["time"][1] = body["hourly"]["time"][0]
    result = _validate(json.dumps(body).encode())
    assert result["checks"]["DQ-003"] == "FAIL"
    assert result["checks"]["DQ-004"] == "FAIL"
    assert result["status"] == "FAIL"


def test_tc004_missing_timestamp_reports_exact_shortfall():
    body = json.loads(_valid_payload(date(2025, 1, 1), date(2025, 1, 7)))
    missing = body["hourly"]["time"].pop(83)
    result = _validate(json.dumps(body).encode())
    assert result["checks"]["DQ-003"] == "FAIL"
    error = next(item for item in result["errors"] if item["rule_id"] == "DQ-003")
    assert missing in error["missing_examples"]
    assert result["metrics"]["missing_timestamp_count"] == 1


def test_tc005_null_below_policy_threshold_is_warning():
    body = json.loads(_valid_payload(date(2025, 1, 1), date(2025, 1, 7)))
    body["hourly"]["temperature_2m"][0] = None
    result = _validate(json.dumps(body).encode())
    assert result["metrics"]["null_ratios"]["temperature_2m"] == pytest.approx(1 / 168)
    assert result["checks"]["DQ-005"] == "WARNING"
    assert result["status"] == "WARNING"


def test_tc006_null_above_policy_threshold_fails():
    body = json.loads(_valid_payload(date(2025, 1, 1), date(2025, 1, 7)))
    body["hourly"]["temperature_2m"][0:2] = [None, None]
    result = _validate(json.dumps(body).encode())
    assert result["metrics"]["null_ratios"]["temperature_2m"] == pytest.approx(2 / 168)
    assert result["checks"]["DQ-005"] == "FAIL"
    assert result["status"] == "FAIL"


def test_tc007_humidity_outside_physical_range_fails():
    body = json.loads(_valid_payload(date(2025, 1, 1), date(2025, 1, 7)))
    body["hourly"]["relative_humidity_2m"][20] = 100.1
    result = _validate(json.dumps(body).encode())
    assert result["checks"]["DQ-007"] == "FAIL"
    assert any(item.get("field") == "relative_humidity_2m" and item.get("code") == "DQ_VALUE_RANGE" for item in result["errors"])


def test_tc008_unit_mismatch_fails():
    body = json.loads(_valid_payload(date(2025, 1, 1), date(2025, 1, 7)))
    body["hourly_units"]["temperature_2m"] = "°F"
    result = _validate(json.dumps(body).encode())
    assert result["checks"]["DQ-008"] == "FAIL"
    assert any(item.get("field") == "temperature_2m" and item.get("code") == "DQ_UNIT_MISMATCH" for item in result["errors"])


def test_tc009_checksum_mismatch_quarantines_and_blocks_completion(tmp_path: Path, monkeypatch):
    config, retry, quality, catalog = _load_configs()
    storage = LocalRawStorage(tmp_path)
    persist = storage.persist

    def tamper_after_persist(relative_dir, body, manifest):
        result = persist(relative_dir, body, manifest)
        (Path(result["snapshot_path"]) / "response.json").write_bytes(b'{"tampered":true}')
        return result

    monkeypatch.setattr(storage, "persist", tamper_after_persist)
    result = run_partition_workflow(config=config, phase="smoke_test", client=_synthetic_client(), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog)
    pid, item = next(iter(result["checkpoint"]["partitions"].items()))
    assert result["completion_gate"]["ready"] is False
    assert item["state"] == "QUARANTINED"
    assert any(error.get("rule_id") == "DQ-010" for error in result["errors"])
    assert storage.get_active_pointer(pid) is None
    assert not result["completion_gate"]["ready"]
    assert "DQ_CHECKSUM_MISMATCH" in {entry.get("error_code") for entry in result["errors"]}


def test_tc018_full_36_partition_acceptance_with_synthetic_data(tmp_path: Path):
    config, retry, quality, catalog = _load_configs()
    result = run_partition_workflow(config=config, phase="historical_backfill", client=_synthetic_client(), storage=LocalRawStorage(tmp_path), retry_policy=retry, quality_policy=quality, error_catalog=catalog)
    assert len(result["checkpoint"]["partitions"]) == 36
    assert len(result["logical_records"]) == 26_280
    assert len(set(result["logical_records"])) == 26_280
    assert result["completion_gate"]["ready"] is True


def test_tc020_interrupted_snapshot_promotion_never_becomes_acceptable(tmp_path: Path, monkeypatch):
    import src.storage.raw_storage as raw_storage_module

    config, retry, quality, catalog = _load_configs()
    storage = LocalRawStorage(tmp_path)
    real_replace = raw_storage_module.os.replace
    interrupted = False

    def fail_final_promotion(source, destination):
        nonlocal interrupted
        source_path, destination_path = Path(source), Path(destination)
        if not interrupted and source_path.name.startswith(".stage-") and destination_path.parent != storage.root / "quarantine":
            interrupted = True
            raise OSError("injected interruption during snapshot promotion")
        return real_replace(source, destination)

    monkeypatch.setattr(raw_storage_module.os, "replace", fail_final_promotion)
    result = run_partition_workflow(config=config, phase="smoke_test", client=_synthetic_client(), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog)
    assert interrupted
    pid, checkpoint_item = next(iter(result["checkpoint"]["partitions"].items()))
    assert checkpoint_item["state"] == "FAILED"
    assert storage.active_snapshot(pid) is None
    assert storage.get_active_pointer(pid) is None
    assert list((storage.root / "quarantine").glob("*"))
    assert not result["completion_gate"]["ready"]


def test_tc021_dns_failure_is_classified_retried_and_preserves_evidence():
    _, retry, _, catalog = _load_configs()
    policy = {**retry, "max_retries": 1, "execution_deadline_seconds": 2, "base_delay_seconds": 0, "retryable_exception_names": ["ConnectionError", "Timeout"]}
    dns_error = requests.exceptions.ConnectionError(socket.gaierror(-3, "temporary name resolution failure"))

    class Session:
        def __init__(self):
            self.calls = 0
        def get(self, *args, **kwargs):
            self.calls += 1
            raise dns_error

    session = Session()
    client = OpenMeteoClient(ENDPOINT, policy, 1024, session=session, error_catalog=catalog)
    with pytest.raises(RequestExecutionError) as caught:
        client.fetch({"latitude": 21.0})
    assert session.calls == 2
    assert caught.value.execution_status == "FAILED"
    assert caught.value.error_evidence["error_code"] == "OP_DNS_FAILURE"
    assert caught.value.error_evidence["attempt_count"] == 2
    assert caught.value.error_evidence["retry_eligibility"] is True


def test_tc012_http_400_is_not_retried():
    _, retry, _, catalog = _load_configs()
    policy = {**retry, "max_retries": 4, "execution_deadline_seconds": 2}

    class Response:
        status_code = 400
        headers = {}
        def iter_content(self, chunk_size=65536):
            return iter(())
        def close(self):
            pass

    class Session:
        calls = 0
        def get(self, *args, **kwargs):
            self.calls += 1
            return Response()

    session = Session()
    with pytest.raises(RequestExecutionError) as caught:
        OpenMeteoClient(ENDPOINT, policy, 1024, session=session, error_catalog=catalog).fetch({})
    assert session.calls == 1
    assert caught.value.http_status == 400
    assert caught.value.error_evidence["attempt_count"] == 1
    assert caught.value.error_evidence["retry_eligibility"] is False


def test_tc013_partition_local_failure_does_not_stop_independent_partitions(tmp_path: Path):
    config, retry, quality, catalog = _load_configs()
    calls: list[str] = []

    def handler(params, _):
        calls.append(params["latitude"])
        if params["latitude"] == config["locations"][1]["latitude"]:
            raise RequestExecutionError("bad request", [{"attempt": 1}], {"error_id": "bad-400", "error_code": "OP_HTTP_CLIENT", "severity": "error"}, execution_status="FAILED", http_status=400)
        return _make_captured(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]), lat=params["latitude"], lon=params["longitude"]))

    result = run_partition_workflow(config=config, phase="multi_location_test", client=_StubClient(handler), storage=LocalRawStorage(tmp_path), retry_policy=retry, quality_policy=quality, error_catalog=catalog)
    assert len(calls) == 3
    assert sum(item["state"] == "COMPLETED" for item in result["checkpoint"]["partitions"].values()) == 2
    assert sum(item["state"] == "FAILED" for item in result["checkpoint"]["partitions"].values()) == 1
    assert not result["completion_gate"]["ready"]


def test_tc015_replay_one_partition_keeps_records_unique_and_gate_ready(tmp_path: Path):
    config, retry, quality, catalog = _load_configs()
    storage = LocalRawStorage(tmp_path)
    first = run_partition_workflow(config=config, phase="multi_location_test", client=_synthetic_client(), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog)
    selected = next(iter(first["checkpoint"]["partitions"]))
    replay_client = _synthetic_client()
    replay = run_partition_workflow(config=config, phase="multi_location_test", client=replay_client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog, mode="replay", replay_partitions={selected})
    assert len(replay_client.calls) == 1
    assert len(replay["logical_records"]) == 2_160
    assert len(set(replay["logical_records"])) == 2_160
    assert replay["completion_gate"]["ready"]


@pytest.mark.parametrize("failure", [requests.exceptions.ConnectTimeout("connect timeout"), requests.exceptions.ReadTimeout("read timeout")])
def test_tc023_connect_and_read_timeouts_retry_without_live_network(failure):
    _, retry, _, catalog = _load_configs()
    policy = {**retry, "max_retries": 1, "execution_deadline_seconds": 2, "base_delay_seconds": 0, "retryable_exception_names": ["ConnectionError", "Timeout"]}
    payload = _valid_payload(date(2025, 1, 1), date(2025, 1, 1))

    class Response:
        status_code = 200
        headers = {}
        def iter_content(self, chunk_size=65536):
            yield payload
        def close(self):
            pass

    class Session:
        def __init__(self):
            self.items = [failure, Response()]
        def get(self, *args, **kwargs):
            item = self.items.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item

    captured = OpenMeteoClient(ENDPOINT, policy, 1024 * 1024, session=Session(), error_catalog=catalog).fetch({})
    assert len(captured.attempts) == 2
    assert captured.attempts[0]["exception_type"] == type(failure).__name__
    assert captured.status_code == 200


def test_tc024_empty_http_200_body_has_empty_response_classification():
    _, retry, _, catalog = _load_configs()
    policy = {**retry, "max_retries": 0, "execution_deadline_seconds": 2}

    class Response:
        status_code = 200
        headers = {}
        def iter_content(self, chunk_size=65536):
            return iter(())
        def close(self):
            pass

    class Session:
        def get(self, *args, **kwargs):
            return Response()

    with pytest.raises(RequestExecutionError) as caught:
        OpenMeteoClient(ENDPOINT, policy, 1024, session=Session(), error_catalog=catalog).fetch({})
    assert caught.value.error_evidence["error_code"] == "OP_EMPTY_RESPONSE"
    assert caught.value.error_evidence["attempt_count"] == 1


def test_tc025_persistent_503_exhausts_retry_budget_and_fails_fast(tmp_path: Path):
    config, retry, quality, catalog = _load_configs()
    policy = {**retry, "max_retries": 2, "execution_deadline_seconds": 2, "base_delay_seconds": 0}

    class Response:
        status_code = 503
        headers = {}
        def iter_content(self, chunk_size=65536):
            return iter(())
        def close(self):
            pass

    class Session:
        calls = 0
        def get(self, *args, **kwargs):
            self.calls += 1
            return Response()

    session = Session()
    client = OpenMeteoClient(ENDPOINT, policy, 1024, session=session, error_catalog=catalog)
    result = run_partition_workflow(config=config, phase="multi_location_test", client=client, storage=LocalRawStorage(tmp_path), retry_policy=policy, quality_policy=quality, error_catalog=catalog)
    assert session.calls == 3
    assert len(result["checkpoint"]["partitions"]) == 1
    assert result["checkpoint"]["fail_fast_triggered"] is True
    assert next(iter(result["checkpoint"]["partitions"].values()))["state"] == "FAILED"
    assert not result["completion_gate"]["ready"]


def test_tc026_provider_recovery_preserves_completed_partition(tmp_path: Path):
    config, retry, quality, catalog = _load_configs()
    storage = LocalRawStorage(tmp_path)

    def first_attempt(params, count):
        if count == 2:
            raise RequestExecutionError("provider unavailable", [{"attempt": 1}], {"error_id": "503", "error_code": "OP_HTTP_SERVER", "severity": "error"}, execution_status="FAILED", http_status=503)
        return _make_captured(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]), lat=params["latitude"], lon=params["longitude"]))

    first_client = _StubClient(first_attempt)
    first = run_partition_workflow(config=config, phase="multi_location_test", client=first_client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog)
    assert first["checkpoint"]["fail_fast_triggered"]
    accepted_before = next(iter(first["partition_evidence"]))

    resumed_client = _synthetic_client()
    resumed = run_partition_workflow(config=config, phase="multi_location_test", client=resumed_client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog, mode="resume")
    assert len(resumed_client.calls) == 2
    assert accepted_before in resumed["partition_evidence"]
    assert resumed["completion_gate"]["ready"]


def test_tc027_missing_checkpoint_partition_is_refetched_without_gaps_or_duplicates(tmp_path: Path):
    config, retry, quality, catalog = _load_configs()
    storage = LocalRawStorage(tmp_path)
    first = run_partition_workflow(config=config, phase="multi_location_test", client=_synthetic_client(), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog)
    missing_id = next(iter(first["checkpoint"]["partitions"]))
    checkpoint = storage.load_checkpoint()
    del checkpoint["partitions"][missing_id]
    storage.save_checkpoint(checkpoint)

    client = _synthetic_client()
    resumed = run_partition_workflow(config=config, phase="multi_location_test", client=client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog, mode="resume")
    expected = {(location, stamp) for location in (item["location_id"] for item in config["locations"]) for stamp in expected_timestamps(date(2025, 1, 1), date(2025, 1, 30))}
    assert len(client.calls) == 1
    assert set(resumed["logical_records"]) == expected
    assert len(resumed["logical_records"]) == len(expected) == 2_160
    assert resumed["completion_gate"]["ready"]


def test_integrity_mismatch_is_not_passed_by_integrity_validator():
    body = b'{"raw": "original"}'
    result = validate_integrity_and_provenance(body, "0" * 64, {"raw_sha256": "0" * 64, "raw_file_size_bytes": len(body)}, set())
    assert result["checks"]["DQ-010"] == "FAIL"
    assert result["errors"][0]["code"] == "DQ_CHECKSUM_MISMATCH"
