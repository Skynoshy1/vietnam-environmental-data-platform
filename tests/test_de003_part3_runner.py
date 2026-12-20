"""Offline tests for the explicitly gated DE-003 Part 3 smoke runner."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from scripts.validate_open_meteo import _live_summary, main, run_live_smoke
from src.ingestion.open_meteo import OpenMeteoClient, RequestExecutionError
from src.ingestion.pipeline import run_partition_workflow
from src.storage.raw_storage import LocalRawStorage
from tests.test_de003_part2a import FakeResponse
from tests.test_de003_part2b import _StubClient, _load_configs, _make_captured, _valid_payload
from src.validation.quality_engine import validate_response


def _success_client():
    return _StubClient(lambda params, _: _make_captured(_valid_payload(
        date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]),
        lat=float(params["latitude"]), lon=float(params["longitude"]),
    )))


def _run_live(tmp_path: Path, client, *, storage_class=LocalRawStorage, phase="smoke_test", extra_args=None):
    if phase != "multi_location_test":
        config, retry, quality, catalog = _load_configs()
        result = run_live_smoke(
            config=config, phase=phase, client=client, storage=storage_class(tmp_path),
            retry_policy=retry, quality_policy=quality, error_catalog=catalog,
        )
        print(json.dumps(_live_summary(result), indent=2))
        return 0 if result["completion_gate"].get("ready") else 1

    def client_factory(endpoint, retry, max_response_bytes, *, error_catalog):
        assert endpoint == "https://archive-api.open-meteo.com/v1/archive"
        assert max_response_bytes > 0
        return client

    return main(
        ["--execute-live", "--phase", phase, *(extra_args or [])],
        client_factory=client_factory,
        storage_factory=lambda _root: storage_class(tmp_path),
    )


def test_default_smoke_run_is_dry_and_never_builds_client(capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("client factory must not be used without --execute-live")

    result = main(["--phase", "smoke_test"], client_factory=forbidden, storage_factory=forbidden)
    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["mode"] == "DRY_RUN"
    assert output["network_accessed"] is False
    assert output["partition_count"] == 1
    assert output["expected_records"] == 168


@pytest.mark.parametrize("phase", ["historical_backfill"])
def test_live_flag_rejects_non_smoke_phase_before_client_construction(phase):
    def forbidden(*args, **kwargs):
        raise AssertionError("client must not be constructed for a forbidden phase")

    with pytest.raises(SystemExit) as exc:
        main(["--execute-live", "--phase", phase], client_factory=forbidden, storage_factory=forbidden)
    assert exc.value.code == 2


def test_live_smoke_success_uses_exactly_one_approved_partition(tmp_path: Path, capsys):
    client = _success_client()
    result = _run_live(tmp_path, client)
    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert len(client.calls) == 1
    assert client.calls[0]["latitude"] == 21.0285
    assert client.calls[0]["longitude"] == 105.8542
    assert client.calls[0]["start_date"] == "2025-01-01"
    assert client.calls[0]["end_date"] == "2025-01-07"
    assert output["network_accessed"] is True
    assert output["partition_count"] == 1
    assert output["expected_timestamps"] == 168
    assert output["execution_status"] == "ACCEPTED"
    storage = LocalRawStorage(tmp_path)
    pid = next(iter(output["partition_states"]))
    assert storage.active_snapshot(pid)["state"] == "ACTIVE"


@pytest.mark.parametrize(
    ("error_code", "http_status", "execution_status"),
    [
        ("OP_HTTP_CLIENT", 400, "FAILED"),
        ("OP_DNS_FAILURE", None, "DEFERRED"),
        ("OP_READ_TIMEOUT", None, "DEFERRED"),
    ],
)
def test_live_smoke_http_dns_timeout_errors_are_checkpointed_without_activation(tmp_path: Path, capsys, error_code: str, http_status: int | None, execution_status: str):
    error = RequestExecutionError(
        "synthetic transport failure",
        [{"attempt": 1, "outcome": "exception", "exception_type": error_code}],
        {"error_id": f"offline-{error_code}", "error_code": error_code, "severity": "error", "execution_status": execution_status, "attempt_count": 1},
        execution_status=execution_status,
        http_status=http_status,
    )
    client = _StubClient(lambda _params, _: (_ for _ in ()).throw(error))
    result = _run_live(tmp_path, client)
    stdout = capsys.readouterr().out
    output = json.loads(stdout)
    assert result == 1
    assert output["execution_status"] == "REJECTED"
    assert output["errors"][0]["error_code"] == error_code
    assert len(output["errors"][0]) > 0
    assert "synthetic transport failure" not in stdout
    state = next(iter(output["partition_states"].values()))
    assert state == execution_status
    storage = LocalRawStorage(tmp_path)
    pid = next(iter(output["partition_states"]))
    checkpoint_item = storage.load_checkpoint()["partitions"][pid]
    assert checkpoint_item["attempts"][0]["exception_type"] == error_code
    assert checkpoint_item["error_evidence"]["error_id"] == f"offline-{error_code}"
    assert storage.active_snapshot(pid) is None
    assert storage.get_active_pointer(pid) is None


def test_live_smoke_invalid_response_is_quarantined_and_rejected(tmp_path: Path, capsys):
    def malformed(params, _):
        payload = json.loads(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])))
        payload["hourly"]["time"] = None
        return _make_captured(json.dumps(payload).encode())

    client = _StubClient(malformed)
    result = _run_live(tmp_path, client)
    output = json.loads(capsys.readouterr().out)
    assert result == 1
    assert output["execution_status"] == "REJECTED"
    pid, state = next(iter(output["partition_states"].items()))
    assert state == "QUARANTINED"
    storage = LocalRawStorage(tmp_path)
    assert storage.active_snapshot(pid) is None
    assert storage.get_active_pointer(pid) is None
    checkpoint = storage.load_checkpoint()
    assert checkpoint["partitions"][pid]["state"] == "QUARANTINED"


def test_final_gate_rejection_rolls_back_snapshot_and_checkpoint(tmp_path: Path, capsys):
    class GateRejectingStorage(LocalRawStorage):
        def get_active_pointer(self, logical_partition_id: str) -> str | None:
            return "deliberately-mismatched-pointer"

    result = _run_live(tmp_path, _success_client(), storage_class=GateRejectingStorage)
    output = json.loads(capsys.readouterr().out)
    assert result == 1
    assert output["execution_status"] == "REJECTED"
    pid = next(iter(output["partition_states"]))
    assert output["partition_states"][pid] == "FAILED"
    storage = GateRejectingStorage(tmp_path)
    assert storage.active_snapshot(pid) is None
    assert storage.get_active_pointer(pid) == "deliberately-mismatched-pointer"
    checkpoint = storage.load_checkpoint()
    assert checkpoint["partitions"][pid]["state"] == "FAILED"


def test_checkpoint_write_failure_after_activation_rolls_back_snapshot(tmp_path: Path, capsys):
    class CheckpointFailureStorage(LocalRawStorage):
        def save_checkpoint(self, checkpoint):
            if checkpoint.get("partitions") and all(item.get("state") == "COMPLETED" for item in checkpoint["partitions"].values()):
                raise OSError("synthetic checkpoint write failure")
            return super().save_checkpoint(checkpoint)

    result = _run_live(tmp_path, _success_client(), storage_class=CheckpointFailureStorage)
    captured = capsys.readouterr()
    assert result == 1
    assert '"execution_status": "REJECTED"' in captured.out
    assert '"exception_type": "OSError"' in captured.out
    assert "Traceback" not in captured.out + captured.err
    storage = CheckpointFailureStorage(tmp_path)
    pid = "LOC-001-20250101-20250107"
    assert storage.active_snapshot(pid) is None
    assert storage.get_active_pointer(pid) is None
    assert storage.load_checkpoint()["partitions"][pid]["state"] == "FAILED"
    lifecycle = [json.loads(path.read_text(encoding="utf-8")) for path in (tmp_path / "lifecycle" / pid).glob("*.json")]
    assert lifecycle and all(item["state"] == "REJECTED" for item in lifecycle)


def test_execute_live_and_dry_run_flags_cannot_be_combined():
    with pytest.raises(SystemExit) as exc:
        main(["--execute-live", "--dry-run", "--phase", "smoke_test"])
    assert exc.value.code == 2


def test_monthly_pilot_dry_run_plans_one_partition_and_744_timestamps(capsys):
    result = main(["--phase", "monthly_pilot"])
    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["network_accessed"] is False
    assert output["partition_count"] == 1
    assert output["expected_records"] == 744
    assert output["plans"][0]["location_id"] == "LOC-001"
    assert output["plans"][0]["start_date"] == "2025-01-01"
    assert output["plans"][0]["end_date"] == "2025-01-31"
    assert output["plans"][0]["partition_id"] == "LOC-001-2025-01"


def test_multi_location_live_scope_guard_runs_before_client_creation(tmp_path: Path, capsys):
    from src.utils.config import approved_scope_fingerprint

    config_path = tmp_path / "changed.yaml"
    config = yaml.safe_load((Path(__file__).resolve().parents[1] / "configs/open-meteo.yaml").read_text(encoding="utf-8"))
    config["phases"]["multi_location_test"].update(locations=["LOC-001", "LOC-002"], expected_records=1440)
    config["scope_approval"]["approved_scope_sha256"] = approved_scope_fingerprint(config)
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("changed multi-location scope must be rejected before client construction")

    result = main(["--execute-live", "--phase", "multi_location_test", "--config", str(config_path)], client_factory=forbidden, storage_factory=forbidden)
    assert result == 2
    assert json.loads(capsys.readouterr().err)["network_accessed"] is False


def test_multi_location_rejects_modified_approved_project_config(tmp_path: Path):
    from src.utils.config import approved_scope_fingerprint

    config = yaml.safe_load((Path(__file__).resolve().parents[1] / "configs/open-meteo.yaml").read_text(encoding="utf-8"))
    config["source"]["model"] = "era5_land"
    config["scope_approval"]["approved_scope_sha256"] = approved_scope_fingerprint(config)
    config_path = tmp_path / "different-approved-config.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("alternate config must be rejected before client construction")

    result = main(["--execute-live", "--phase", "multi_location_test", "--config", str(config_path)], client_factory=forbidden, storage_factory=forbidden)
    assert result == 2


def test_monthly_pilot_offline_full_acceptance_activates_only_with_gate(tmp_path: Path, capsys):
    client = _success_client()
    result = _run_live(tmp_path, client, phase="monthly_pilot")
    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert len(client.calls) == 1
    assert output["execution_status"] == "ACCEPTED"
    assert output["partition_count"] == 1
    assert output["expected_timestamps"] == 744
    pid = "LOC-001-2025-01"
    storage = LocalRawStorage(tmp_path)
    assert storage.active_snapshot(pid)["state"] == "ACTIVE"
    assert storage.load_checkpoint()["partitions"][pid]["quality_status"] == "PASS"


def test_monthly_pilot_quarantines_malformed_payload_and_gate_rejects(tmp_path: Path, capsys):
    def malformed(params, _):
        payload = json.loads(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])))
        payload["hourly"]["time"] = None
        return _make_captured(json.dumps(payload).encode())

    result = _run_live(tmp_path, _StubClient(malformed), phase="monthly_pilot")
    output = json.loads(capsys.readouterr().out)
    assert result == 1
    assert output["execution_status"] == "REJECTED"
    assert output["completion_gate"]["ready"] is False
    pid = "LOC-001-2025-01"
    storage = LocalRawStorage(tmp_path)
    assert storage.active_snapshot(pid) is None
    assert storage.get_active_pointer(pid) is None
    assert storage.load_checkpoint()["partitions"][pid]["state"] == "QUARANTINED"


def test_monthly_pilot_completion_gate_rejection_rolls_back_activation(tmp_path: Path, capsys):
    class GateRejectingStorage(LocalRawStorage):
        def get_active_pointer(self, logical_partition_id: str) -> str | None:
            return "deliberately-mismatched-pointer"

    result = _run_live(tmp_path, _success_client(), storage_class=GateRejectingStorage, phase="monthly_pilot")
    output = json.loads(capsys.readouterr().out)
    assert result == 1
    assert output["completion_gate"]["ready"] is False
    pid = "LOC-001-2025-01"
    storage = GateRejectingStorage(tmp_path)
    assert storage.active_snapshot(pid) is None
    assert storage.load_checkpoint()["partitions"][pid]["state"] == "FAILED"


def test_monthly_pilot_checkpoint_failure_rolls_back_activation(tmp_path: Path, capsys):
    class CheckpointFailureStorage(LocalRawStorage):
        def save_checkpoint(self, checkpoint):
            if checkpoint.get("partitions") and all(item.get("state") == "COMPLETED" for item in checkpoint["partitions"].values()):
                raise OSError("synthetic checkpoint failure")
            return super().save_checkpoint(checkpoint)

    result = _run_live(tmp_path, _success_client(), storage_class=CheckpointFailureStorage, phase="monthly_pilot")
    output = capsys.readouterr().out
    assert result == 1
    assert '"execution_status": "REJECTED"' in output
    pid = "LOC-001-2025-01"
    storage = CheckpointFailureStorage(tmp_path)
    assert storage.active_snapshot(pid) is None
    assert storage.get_active_pointer(pid) is None
    assert storage.load_checkpoint()["partitions"][pid]["state"] == "FAILED"


def test_multi_location_dry_run_is_three_partitions_and_2160_timestamps(capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("dry-run must not construct an HTTP client")

    result = main(["--phase", "multi_location_test"], client_factory=forbidden, storage_factory=forbidden)
    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["network_accessed"] is False
    assert output["partition_count"] == 3
    assert output["expected_records"] == 2160
    assert [item["location_id"] for item in output["plans"]] == ["LOC-001", "LOC-002", "LOC-003"]
    assert all(item["start_date"] == "2025-01-01" and item["end_date"] == "2025-01-30" and item["expected_timestamps"] == 720 for item in output["plans"])


@pytest.mark.parametrize("change", ["location", "dates", "model", "variables", "units", "timezone", "quality_config"])
def test_multi_location_changed_project_scope_rejected_before_client(tmp_path: Path, change: str):
    from src.utils.config import approved_scope_fingerprint

    config = yaml.safe_load((Path(__file__).resolve().parents[1] / "configs/open-meteo.yaml").read_text(encoding="utf-8"))
    if change == "location":
        config["locations"][1]["longitude"] = 108.3
    elif change == "dates":
        config["phases"]["multi_location_test"].update(start="2025-01-02", days=30)
    elif change == "model":
        config["source"]["model"] = "era5-land"
    elif change == "variables":
        config["variables"]["relative_humidity_2m"]["physical_max"] = 99
    elif change == "units":
        config["source"]["request_units"]["precipitation_unit"] = "inch"
        config["variables"]["precipitation"]["unit"] = "inch"
    elif change == "timezone":
        config["source"]["timezone"] = "Asia/Ho_Chi_Minh"
    else:
        config["quality"]["policy_version"] = "dq-modified"
    config["scope_approval"]["approved_scope_sha256"] = approved_scope_fingerprint(config)
    config_path = tmp_path / f"changed-{change}.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError(f"{change} change must be rejected before client construction")

    result = main(["--execute-live", "--phase", "multi_location_test", "--config", str(config_path)], client_factory=forbidden, storage_factory=forbidden)
    assert result == 2


@pytest.mark.parametrize("override", ["retry", "quality", "catalog"])
def test_multi_location_auxiliary_policy_override_rejected_before_client(tmp_path: Path, override: str):
    files = {"retry": "retry-policy.yaml", "quality": "data-quality-rules.yaml", "catalog": "error-catalog.yaml"}
    options = {"retry": "--retry-policy", "quality": "--quality-rules", "catalog": "--error-catalog"}
    path = Path(__file__).resolve().parents[1] / "configs" / files[override]
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if override == "retry":
        value["max_retries"] += 1
    elif override == "quality":
        value["null_policy"]["warning_max_ratio"] = 0.02
    else:
        value["errors"]["OP_HTTP_429"]["severity"] = "critical"
    custom = tmp_path / files[override]
    custom.write_text(yaml.safe_dump(value, sort_keys=False), encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("unapproved auxiliary policy must be rejected before client construction")

    result = main(["--execute-live", "--phase", "multi_location_test", options[override], str(custom)], client_factory=forbidden, storage_factory=forbidden)
    assert result == 2


def test_multi_location_success_gate_and_per_partition_evidence(tmp_path: Path, capsys):
    returned_grid = {
        21.0285: (21.0, 105.75),
        16.0544: (16.0, 108.25),
        10.8231: (10.75, 106.75),
    }

    def handler(params, _):
        grid_latitude, grid_longitude = returned_grid[float(params["latitude"])]
        payload = json.loads(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]), lat=grid_latitude, lon=grid_longitude))
        payload.pop("model", None)
        return _make_captured(json.dumps(payload).encode())

    client = _StubClient(handler)
    result = _run_live(tmp_path, client, phase="multi_location_test")
    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert len(client.calls) == 3
    assert output["mode"] == "LIVE_MULTI_LOCATION_TEST"
    assert output["execution_status"] == "ACCEPTED"
    assert output["completion_gate"]["expected_partition_count"] == 3
    assert output["completion_gate"]["accepted_partition_count"] == 3
    assert output["completion_gate"]["expected_logical_records"] == 2160
    assert output["completion_gate"]["actual_logical_records"] == 2160
    assert not output["completion_gate"]["missing_logical_records"]
    assert not output["completion_gate"]["unexpected_logical_records"]
    assert not output["completion_gate"]["duplicate_logical_records"]
    assert not output["completion_gate"]["malformed_logical_record_count"]
    assert not output["completion_gate"]["blocking_incidents"]

    storage = LocalRawStorage(tmp_path)
    coordinates = {
        "LOC-001": {"latitude": 21.0285, "longitude": 105.8542},
        "LOC-002": {"latitude": 16.0544, "longitude": 108.2022},
        "LOC-003": {"latitude": 10.8231, "longitude": 106.6297},
    }
    grid_coordinates = {
        "LOC-001": {"latitude": 21.0, "longitude": 105.75},
        "LOC-002": {"latitude": 16.0, "longitude": 108.25},
        "LOC-003": {"latitude": 10.75, "longitude": 106.75},
    }
    for location_id, partition_id in zip(("LOC-001", "LOC-002", "LOC-003"), output["partition_states"]):
        assert partition_id.startswith(location_id)
        active = storage.active_snapshot(partition_id)
        assert active and active["state"] == "ACTIVE"
        assert storage.get_active_pointer(partition_id) == active["snapshot_id"]
        checkpoint = storage.load_checkpoint()["partitions"][partition_id]
        expected_quality = "PASS" if location_id == "LOC-002" else "WARNING"
        assert checkpoint["state"] == "COMPLETED" and checkpoint["quality_status"] == expected_quality
        manifest_path = Path(active["snapshot_path"]) / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["logical_partition_id"] == partition_id
        assert manifest["location_id"] == location_id
        assert manifest["requested_start_date"] == "2025-01-01"
        assert manifest["requested_end_date"] == "2025-01-30"
        assert manifest["expected_timestamp_count"] == manifest["actual_timestamp_count"] == manifest["unique_timestamp_count"] == 720
        assert manifest["attempt_count"] == 1
        assert manifest["request_parameters"]["timezone"] == "UTC"
        assert manifest["request_parameters"]["models"] == "era5"
        assert float(manifest["request_parameters"]["latitude"]) == coordinates[location_id]["latitude"]
        assert float(manifest["request_parameters"]["longitude"]) == coordinates[location_id]["longitude"]
        assert set(manifest["request_parameters"]) == {"latitude", "longitude", "start_date", "end_date", "hourly", "models", "timezone", "temperature_unit", "wind_speed_unit", "precipitation_unit", "format"}
        assert manifest["requested_coordinates"] == coordinates[location_id]
        assert manifest["returned_coordinates"] is not None
        assert manifest["returned_coordinates"] == grid_coordinates[location_id]
        assert manifest["requested_model"] == "era5"
        assert manifest["provider_confirmed_model"] is None
        assert manifest["extracted_at_utc"]
        assert manifest["extraction_started_at_utc"]
        assert manifest["extraction_completed_at_utc"] == manifest["extracted_at_utc"]
        assert manifest["raw_sha256"] == active["raw_sha256"]
        assert manifest["spatial_quality_status"] == ("PASS" if location_id == "LOC-002" else "WARNING")
        assert manifest["spatial_threshold_status"] == "APPROVED_THRESHOLD"


@pytest.mark.parametrize(("returned", "expected"), [
    ((16.0, 108.25), "PASS"), ((21.0, 105.75), "WARNING"),
    ((10.75, 106.75), "WARNING"), ((0.0, 0.0), "FAIL"),
])
def test_dq011_approved_spatial_distance_statuses(returned, expected):
    config, _, quality_policy, _ = _load_configs()
    start = date(2025, 1, 1)
    payload = json.loads(_valid_payload(start, start, lat=returned[0], lon=returned[1]))
    requested = (16.0544, 108.2022) if returned == (16.0, 108.25) else (21.0285, 105.8542) if returned == (21.0, 105.75) else (10.8231, 106.6297) if returned == (10.75, 106.75) else (21.0285, 105.8542)
    result = validate_response(
        json.dumps(payload).encode(), start, start, config["variables"], quality_policy["null_policy"],
        {key: item["unit"] for key, item in config["variables"].items()},
        requested_coordinates=requested, expected_model="era5",
        spatial_policy=quality_policy["spatial_policy"],
    )
    assert result["checks"]["DQ-011"] == expected
    assert result["metrics"]["spatial_threshold_status"] == "APPROVED_THRESHOLD"
    assert (result["status"] == "FAIL") is (expected == "FAIL")


def test_dq011_failure_quarantines_snapshot_and_blocks_gate(tmp_path: Path, capsys):
    def handler(params, _):
        payload = _valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]), lat=0.0, lon=0.0)
        return _make_captured(payload)

    result = _run_live(tmp_path, _StubClient(handler), phase="multi_location_test")
    output = json.loads(capsys.readouterr().out)
    assert result == 1
    assert output["completion_gate"]["ready"] is False
    storage = LocalRawStorage(tmp_path)
    for partition_id in output["partition_states"]:
        active = storage.active_snapshot(partition_id)
        assert active is None
        states = list((tmp_path / "lifecycle" / partition_id).glob("*.json"))
        assert any(json.loads(path.read_text(encoding="utf-8"))["state"] == "QUARANTINED" for path in states)


def test_multi_location_retry_is_recorded_in_partition_manifest(tmp_path: Path, capsys, monkeypatch):
    config, retry, _, catalog = _load_configs()
    monkeypatch.setattr("src.ingestion.open_meteo.random.uniform", lambda _low, _high: 0.0)
    monkeypatch.setattr("src.ingestion.open_meteo.time.sleep", lambda _seconds: None)

    class Session:
        def __init__(self):
            self.calls = []
            self.location_attempts = {}

        def get(self, endpoint, *, params, **kwargs):
            self.calls.append(dict(params))
            location = float(params["latitude"])
            self.location_attempts[location] = self.location_attempts.get(location, 0) + 1
            if location == 16.0544 and self.location_attempts[location] == 1:
                return FakeResponse(503, b"synthetic retryable response")
            payload = _valid_payload(
                date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]),
                lat=float(params["latitude"]), lon=float(params["longitude"]),
            )
            return FakeResponse(200, payload, {"Content-Type": "application/json"})

    session = Session()
    client = OpenMeteoClient(config["source"]["endpoint"], retry, config["limits"]["max_response_bytes"], session=session, error_catalog=catalog)
    result = _run_live(tmp_path, client, phase="multi_location_test")
    output = json.loads(capsys.readouterr().out)
    assert result == 0
    assert output["completion_gate"]["ready"] is True
    assert len(session.calls) == 4
    storage = LocalRawStorage(tmp_path)
    active = storage.active_snapshot("LOC-002-20250101-20250130")
    manifest = json.loads((Path(active["snapshot_path"]) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["attempt_count"] == 2
    assert manifest["retry_count"] == 1
    assert [attempt["attempt"] for attempt in manifest["attempts"]] == [1, 2]
    assert [attempt["http_status"] for attempt in manifest["attempts"]] == [503, 200]


def test_multi_location_partial_failure_rolls_back_other_accepted_partitions(tmp_path: Path, capsys):
    failure = RequestExecutionError(
        "synthetic HTTP 400",
        [{"attempt": 1, "outcome": "response", "http_status": 400}],
        {"error_id": "offline-400", "error_code": "OP_HTTP_CLIENT", "severity": "error", "execution_status": "FAILED", "attempt_count": 1},
        execution_status="FAILED", http_status=400,
    )

    def handler(params, _):
        if float(params["latitude"]) == 16.0544:
            raise failure
        return _make_captured(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]), lat=float(params["latitude"]), lon=float(params["longitude"])))

    client = _StubClient(handler)
    result = _run_live(tmp_path, client, phase="multi_location_test")
    output = json.loads(capsys.readouterr().out)
    assert result == 1 and len(client.calls) == 3
    assert output["execution_status"] == "REJECTED"
    assert output["completion_gate"]["ready"] is False
    assert output["completion_gate"]["actual_logical_records"] == 1440
    storage = LocalRawStorage(tmp_path)
    checkpoint = storage.load_checkpoint()
    assert checkpoint["partitions"]["LOC-002-20250101-20250130"]["state"] == "FAILED"
    for partition_id in output["partition_states"]:
        assert storage.active_snapshot(partition_id) is None
        assert storage.get_active_pointer(partition_id) is None
        assert checkpoint["partitions"][partition_id]["state"] != "COMPLETED"


def test_multi_location_quarantine_rejects_global_gate_and_rolls_back_good_locations(tmp_path: Path, capsys):
    def handler(params, _):
        payload = json.loads(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]), lat=float(params["latitude"]), lon=float(params["longitude"])))
        if float(params["latitude"]) == 16.0544:
            payload["hourly"]["time"] = None
        return _make_captured(json.dumps(payload).encode())

    result = _run_live(tmp_path, _StubClient(handler), phase="multi_location_test")
    output = json.loads(capsys.readouterr().out)
    assert result == 1
    assert output["completion_gate"]["ready"] is False
    storage = LocalRawStorage(tmp_path)
    checkpoint = storage.load_checkpoint()
    assert checkpoint["partitions"]["LOC-002-20250101-20250130"]["state"] == "QUARANTINED"
    for partition_id in output["partition_states"]:
        assert storage.active_snapshot(partition_id) is None
        assert storage.get_active_pointer(partition_id) is None
        assert checkpoint["partitions"][partition_id]["state"] != "COMPLETED"


def test_multi_location_replay_and_resume_keep_exact_records_and_no_failed_activation(tmp_path: Path):
    config, retry, quality, catalog = _load_configs()
    storage = LocalRawStorage(tmp_path)
    first = run_partition_workflow(config=config, phase="multi_location_test", client=_success_client(), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog)
    assert first["completion_gate"]["ready"] is True
    selected = "LOC-002-20250101-20250130"
    replay_client = _success_client()
    replay = run_partition_workflow(config=config, phase="multi_location_test", client=replay_client, storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog, mode="replay", replay_partitions={selected})
    assert len(replay_client.calls) == 1
    assert len(replay["logical_records"]) == len(set(replay["logical_records"])) == 2160
    assert replay["completion_gate"]["ready"] is True
    resumed = run_partition_workflow(config=config, phase="multi_location_test", client=_success_client(), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog, mode="resume")
    assert len(resumed["logical_records"]) == len(set(resumed["logical_records"])) == 2160
    assert resumed["completion_gate"]["ready"] is True
    for partition_id in resumed["checkpoint"]["partitions"]:
        assert storage.active_snapshot(partition_id)["state"] == "ACTIVE"


def test_multi_location_failed_replay_quarantines_new_snapshot_and_preserves_only_prior_valid_active(tmp_path: Path):
    config, retry, quality, catalog = _load_configs()
    storage = LocalRawStorage(tmp_path)
    first = run_partition_workflow(config=config, phase="multi_location_test", client=_success_client(), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog)
    selected = "LOC-002-20250101-20250130"
    old_snapshot = storage.active_snapshot(selected)["snapshot_id"]

    def malformed(params, _):
        payload = json.loads(_valid_payload(date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]), lat=float(params["latitude"]), lon=float(params["longitude"])))
        payload["hourly"]["time"] = None
        return _make_captured(json.dumps(payload).encode())

    replay = run_partition_workflow(config=config, phase="multi_location_test", client=_StubClient(malformed), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog, mode="replay", replay_partitions={selected})
    assert replay["completion_gate"]["ready"] is False
    assert replay["checkpoint"]["partitions"][selected]["state"] == "QUARANTINED"
    active = storage.active_snapshot(selected)
    assert active and active["snapshot_id"] == old_snapshot and active["state"] == "ACTIVE"
    assert storage.get_active_pointer(selected) == old_snapshot
    lifecycle = [json.loads(path.read_text(encoding="utf-8")) for path in (tmp_path / "lifecycle" / selected).glob("*.json")]
    assert any(item["state"] == "QUARANTINED" and item["snapshot_id"] != old_snapshot for item in lifecycle)
    assert not any(item["state"] == "ACTIVE" and item["snapshot_id"] != old_snapshot for item in lifecycle)


@pytest.mark.parametrize("override", ["max_retries", "null_threshold", "disable_quality_rule", "error_severity"])
def test_live_rejects_custom_auxiliary_configuration_before_client_creation(tmp_path: Path, capsys, override: str):
    names = {
        "max_retries": "retry-policy.yaml",
        "null_threshold": "data-quality-rules.yaml",
        "disable_quality_rule": "data-quality-rules.yaml",
        "error_severity": "error-catalog.yaml",
    }
    filename = names[override]
    source = Path(__file__).resolve().parents[1] / "configs" / filename
    customized = yaml.safe_load(source.read_text(encoding="utf-8"))
    if override == "max_retries":
        customized["max_retries"] = 4
        option = "--retry-policy"
    elif override == "null_threshold":
        customized["null_policy"]["warning_max_ratio"] = 0.02
        option = "--quality-rules"
    elif override == "disable_quality_rule":
        customized["rules"][0]["enabled"] = False
        option = "--quality-rules"
    else:
        customized["errors"]["OP_HTTP_429"]["severity"] = "critical"
        option = "--error-catalog"
    custom_path = tmp_path / filename
    custom_path.write_text(yaml.safe_dump(customized, sort_keys=False), encoding="utf-8")

    def forbidden(*args, **kwargs):
        raise AssertionError("client/storage factory must not be created for unapproved live policy")

    result = main(
        ["--execute-live", "--phase", "multi_location_test", option, str(custom_path)],
        client_factory=forbidden, storage_factory=forbidden,
    )
    captured = capsys.readouterr()
    assert result == 2
    rejection = json.loads(captured.err)
    assert rejection["network_accessed"] is False
    assert rejection["execution_status"] == "REJECTED_CONFIGURATION"


def test_dry_run_still_accepts_custom_auxiliary_configuration(tmp_path: Path, capsys):
    source = Path(__file__).resolve().parents[1] / "configs" / "retry-policy.yaml"
    customized = yaml.safe_load(source.read_text(encoding="utf-8"))
    customized["max_retries"] = 4
    custom_path = tmp_path / "retry-policy.yaml"
    custom_path.write_text(yaml.safe_dump(customized, sort_keys=False), encoding="utf-8")
    result = main(["--phase", "smoke_test", "--retry-policy", str(custom_path)])
    assert result == 0
    assert json.loads(capsys.readouterr().out)["network_accessed"] is False


def test_live_unexpected_exception_is_sanitized_and_persisted(tmp_path: Path, capsys):
    secret = "SENSITIVE_PAYLOAD https://private.invalid/?token=supersecret"
    client = _StubClient(lambda _params, _: (_ for _ in ()).throw(RuntimeError(secret)))
    result = _run_live(tmp_path, client)
    captured = capsys.readouterr()
    assert result == 1
    assert secret not in captured.out + captured.err
    assert "Traceback" not in captured.out + captured.err
    summary = json.loads(captured.out)
    error = summary["errors"][0]
    assert summary["execution_status"] == "REJECTED"
    assert error["exception_type"] == "RuntimeError"
    assert error["error_code"] == "OP_APPLICATION"
    pid = "LOC-001-20250101-20250107"
    storage = LocalRawStorage(tmp_path)
    checkpoint = storage.load_checkpoint()
    item = checkpoint["partitions"][pid]
    assert item["state"] == "FAILED"
    assert item["error_evidence"]["exception_type"] == "RuntimeError"
    assert secret not in json.dumps(item)
    assert checkpoint["incidents"][-1]["status"] == "OPEN"
    assert storage.active_snapshot(pid) is None
