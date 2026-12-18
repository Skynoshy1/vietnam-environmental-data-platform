"""Offline tests for the explicitly gated DE-003 Part 3 smoke runner."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from scripts.validate_open_meteo import main
from src.ingestion.open_meteo import RequestExecutionError
from src.storage.raw_storage import LocalRawStorage
from tests.test_de003_part2b import _StubClient, _load_configs, _make_captured, _valid_payload


def _success_client():
    return _StubClient(lambda params, _: _make_captured(_valid_payload(
        date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"]),
        lat=float(params["latitude"]), lon=float(params["longitude"]),
    )))


def _run_live(tmp_path: Path, client, *, storage_class=LocalRawStorage):
    def client_factory(endpoint, retry, max_response_bytes, *, error_catalog):
        assert endpoint == "https://archive-api.open-meteo.com/v1/archive"
        assert max_response_bytes > 0
        return client

    return main(
        ["--execute-live", "--phase", "smoke_test"],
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


@pytest.mark.parametrize("phase", ["multi_location_test", "historical_backfill"])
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
    stderr = capsys.readouterr().err
    assert result == 2
    assert '"network_accessed": true' in stderr
    storage = CheckpointFailureStorage(tmp_path)
    pid = "LOC-001-20250101-20250107"
    assert storage.active_snapshot(pid) is None
    assert storage.get_active_pointer(pid) is None
    lifecycle = [json.loads(path.read_text(encoding="utf-8")) for path in (tmp_path / "lifecycle" / pid).glob("*.json")]
    assert lifecycle and all(item["state"] == "REJECTED" for item in lifecycle)


def test_execute_live_and_dry_run_flags_cannot_be_combined():
    with pytest.raises(SystemExit) as exc:
        main(["--execute-live", "--dry-run", "--phase", "smoke_test"])
    assert exc.value.code == 2
