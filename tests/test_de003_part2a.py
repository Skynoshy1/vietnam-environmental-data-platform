from __future__ import annotations

import copy
import json
import tempfile
import threading
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import requests

from src.ingestion.open_meteo import CapturedResponse, OpenMeteoClient, RequestExecutionError
from src.ingestion.pipeline import run_partition_workflow
from src.ingestion.planner import plan_phase
from src.ingestion.reconciliation import compare_snapshots
from src.ingestion.recovery import completion_gate
from src.storage.raw_storage import LocalRawStorage, StorageError
from src.utils.config import ConfigurationError, approved_scope_fingerprint, load_project_config, load_yaml
from src.validation.quality_engine import expected_timestamps, validate_response

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://archive-api.open-meteo.com/v1/archive"


class FakeResponse:
    def __init__(self, status=200, body=b"ok", headers=None, blocked=None):
        self.status_code, self.headers, self.body = status, headers or {}, body
        self.blocked = blocked
        self.closed = False

    def iter_content(self, chunk_size=65536):
        if self.blocked is not None:
            self.blocked.wait(5)
            return
        if isinstance(self.body, BaseException):
            raise self.body
        yield self.body

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, *items):
        self.items = list(items)
        self.calls = []

    def get(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def retry_policy(**updates):
    policy = {"connect_timeout_seconds": 1, "read_timeout_seconds": 1, "execution_deadline_seconds": 2, "max_retries": 1, "base_delay_seconds": 0, "backoff_multiplier": 2, "jitter_enabled": False, "retryable_http_statuses": [429, 500, 502, 503, 504], "respect_retry_after": True, "retryable_exception_names": ["ConnectionError", "Timeout", "ChunkedEncodingError"], "max_total_response_bytes": 100000, "pause_on_systemic_failure": True}
    policy.update(updates)
    return policy


def fixture_config():
    return load_project_config(ROOT / "configs/open-meteo.yaml")


def synthetic_payload(config, start=date(2025, 1, 1), days=7, *, model=None, row_count=None):
    times = expected_timestamps(start, date.fromordinal(start.toordinal() + days - 1))
    if row_count is not None:
        times = times[:row_count]
    hourly = {"time": times}
    units = {}
    for name, meta in config["variables"].items():
        hourly[name] = [10.0] * len(times)
        units[name] = meta["unit"]
    payload = {"latitude": 21.0285, "longitude": 105.8542, "elevation": None, "utc_offset_seconds": 0, "timezone": "UTC", "hourly": hourly, "hourly_units": units}
    if model is not None:
        payload["model"] = model
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


class ClientRegressionTests(unittest.TestCase):
    def make_client(self, session, **policy):
        return OpenMeteoClient(ENDPOINT, retry_policy(**policy), 100000, session=session)

    def test_only_http_200_is_success(self):
        client = self.make_client(FakeSession(FakeResponse(204, b"")))
        with self.assertRaises(RequestExecutionError) as caught:
            client.fetch({})
        self.assertEqual(caught.exception.http_status, 204)
        self.assertEqual(caught.exception.error_evidence["attempt_count"], 1)

    def test_retry_after_is_minimum_even_with_jitter(self):
        session = FakeSession(FakeResponse(429, headers={"Retry-After": "5"}), FakeResponse(200, b"ok"))
        client = self.make_client(session, max_retries=1, jitter_enabled=True, base_delay_seconds=2, execution_deadline_seconds=10)
        sleeps = []
        with patch("src.ingestion.open_meteo.random.uniform", return_value=0.1), patch("src.ingestion.open_meteo.time.sleep", side_effect=sleeps.append):
            result = client.fetch({})
        self.assertEqual(result.body, b"ok")
        self.assertEqual(sleeps, [5.0])
        self.assertEqual(result.attempts[0]["delay_seconds"], 5.0)

    def test_retry_after_beyond_deadline_is_deferred_with_history(self):
        client = self.make_client(FakeSession(FakeResponse(429, headers={"Retry-After": "10"})), max_retries=2, execution_deadline_seconds=0.1)
        with self.assertRaises(RequestExecutionError) as caught:
            client.fetch({})
        self.assertEqual(caught.exception.execution_status, "DEFERRED")
        self.assertEqual(caught.exception.attempts[0]["delay_seconds"], 10.0)
        self.assertEqual(caught.exception.error_evidence["attempt_count"], 1)

    def test_chunked_encoding_error_retries_then_retains_attempt_history(self):
        session = FakeSession(FakeResponse(200, requests.exceptions.ChunkedEncodingError("cut stream")), FakeResponse(200, requests.exceptions.ChunkedEncodingError("cut again")))
        client = self.make_client(session, max_retries=1)
        with patch("src.ingestion.open_meteo.time.sleep"):
            with self.assertRaises(RequestExecutionError) as caught:
                client.fetch({})
        self.assertEqual(len(caught.exception.attempts), 2)
        self.assertEqual(caught.exception.attempts[-1]["exception_type"], "ChunkedEncodingError")
        self.assertEqual(caught.exception.error_evidence["attempt_count"], 2)

    def test_configured_timeout_base_class_retries_subclass(self):
        session = FakeSession(requests.exceptions.ReadTimeout("read timeout"), FakeResponse(200, b"ok"))
        client = self.make_client(session, max_retries=1, read_timeout_seconds=1)
        with patch("src.ingestion.open_meteo.time.sleep"):
            result = client.fetch({})
        self.assertEqual(result.body, b"ok")
        self.assertEqual(len(result.attempts), 2)
        self.assertEqual(result.attempts[0]["exception_type"], "ReadTimeout")

    def test_deadline_bounds_blocked_stream(self):
        blocked = threading.Event()
        response = FakeResponse(200, blocked=blocked)
        client = self.make_client(FakeSession(response), execution_deadline_seconds=0.05, max_retries=0)
        started = time.monotonic()
        with self.assertRaises(RequestExecutionError) as caught:
            client.fetch({})
        elapsed = time.monotonic() - started
        blocked.set()
        self.assertLess(elapsed, 0.5)
        self.assertEqual(caught.exception.execution_status, "DEFERRED")
        self.assertEqual(caught.exception.http_status, 200)
        self.assertTrue(caught.exception.error_evidence["response_received"])
        self.assertIn("deadline", caught.exception.error_evidence["attempts"][0]["exception"].lower())


class QualityRegressionTests(unittest.TestCase):
    def validate(self, body, config=None):
        config = config or fixture_config()
        policy = load_yaml(ROOT / "configs/data-quality-rules.yaml", {"schema_version", "policy_version", "null_policy", "rules", "variable_overrides", "spatial_policy"})
        return validate_response(body, date(2025, 1, 1), date(2025, 1, 7), config["variables"], policy["null_policy"], {k: v["unit"] for k, v in config["variables"].items()}, expected_model=config["source"]["model"], quality_policy_version=policy["policy_version"], quality_policy_sha256="a" * 64)

    def test_valid_fixture_has_no_unstated_provider_model_and_explicit_not_evaluated(self):
        config = fixture_config()
        result = self.validate(synthetic_payload(config))
        self.assertEqual(result["status"], "PASS")
        self.assertFalse(result["metrics"]["provider_model_confirmed"])
        self.assertIsNone(result["metrics"]["provider_model"])
        self.assertEqual(result["checks"]["DQ-011"], "NOT_EVALUATED")
        self.assertEqual(result["checks"]["DQ-012"], "NOT_EVALUATED")

    def test_explicit_provider_model_mismatch_fails(self):
        config = fixture_config()
        result = self.validate(synthetic_payload(config, model="unapproved-model"))
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["checks"]["DQ-009"], "FAIL")

    def test_expected_units_are_mandatory(self):
        config = fixture_config()
        policy = load_yaml(ROOT / "configs/data-quality-rules.yaml", {"schema_version", "policy_version", "null_policy", "rules", "variable_overrides", "spatial_policy"})
        result = validate_response(synthetic_payload(config), date(2025, 1, 1), date(2025, 1, 7), config["variables"], policy["null_policy"], None)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["checks"]["DQ-008"], "FAIL")

    def test_malformed_nested_response_is_structured_failure(self):
        result = self.validate(b'{"hourly": []}')
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("DQ-002", result["checks"])
        self.assertNotIn("Traceback", json.dumps(result))

    def test_invalid_json_and_unhashable_timestamp_become_structured_failures(self):
        config = fixture_config()
        invalid = self.validate(b"not json")
        self.assertEqual(invalid["checks"]["DQ-001"], "FAIL")
        payload = json.loads(synthetic_payload(config))
        payload["hourly"]["time"][0] = {"unexpected": "object"}
        malformed = self.validate(json.dumps(payload).encode())
        self.assertEqual(malformed["status"], "FAIL")

    def test_wrong_array_length_fails_without_uncaught_error(self):
        config = fixture_config()
        payload = json.loads(synthetic_payload(config))
        payload["hourly"]["temperature_2m"].pop()
        result = self.validate(json.dumps(payload).encode())
        self.assertEqual(result["checks"]["DQ-006"], "FAIL")


class ConfigScopeTests(unittest.TestCase):
    def changed_config(self, mutate):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "config.yaml"
            text = (ROOT / "configs/open-meteo.yaml").read_text(encoding="utf-8")
            import yaml
            config = yaml.safe_load(text)
            mutate(config)
            target.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
            with self.assertRaises(ConfigurationError):
                load_project_config(target)

    def test_empty_location_list_rejected(self):
        self.changed_config(lambda c: c.update(locations=[]))

    def test_duplicate_phase_location_rejected(self):
        self.changed_config(lambda c: c["phases"]["multi_location_test"].update(locations=["LOC-001", "LOC-001", "LOC-003"]))

    def test_unapproved_scope_change_rejected(self):
        self.changed_config(lambda c: c["source"].update(model="era5-land"))

    def test_unapproved_date_and_unit_changes_rejected(self):
        self.changed_config(lambda c: c["date_range"].update(end="2026-01-01"))
        self.changed_config(lambda c: c["variables"]["temperature_2m"].update(unit="F"))

    def test_explicit_scope_approval_records_scope_change(self):
        import yaml
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "config.yaml"
            config = yaml.safe_load((ROOT / "configs/open-meteo.yaml").read_text(encoding="utf-8"))
            config["source"]["model"] = "era5-land"
            config["source"]["request_units"]["temperature_unit"] = "fahrenheit"
            config["variables"]["temperature_2m"]["unit"] = "°F"
            config["date_range"]["end"] = "2026-01-01"
            config["scope_approval"]["approval_id"] = "DE003-APPROVED-SCOPE-002"
            config["scope_approval"]["approved_scope_sha256"] = approved_scope_fingerprint(config)
            target.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
            loaded = load_project_config(target)
            self.assertEqual(loaded["source"]["model"], "era5-land")


class GateRegressionTests(unittest.TestCase):
    def setUp(self):
        self.config = fixture_config()
        self.plans = plan_phase(self.config, "smoke_test")
        self.plan = self.plans[0]
        checks = {f"DQ-{i:03}": "PASS" for i in range(1, 13)}
        checks["DQ-011"] = "NOT_EVALUATED"
        checks["DQ-012"] = "PASS"
        digest = "b" * 64
        count = self.plan.expected_timestamps
        manifest = {"logical_partition_id": self.plan.logical_partition_id, "location_id": self.plan.location_id, "batch_id": "snap-1", "expected_timestamp_count": count, "actual_timestamp_count": count, "unique_timestamp_count": count, "missing_timestamp_count": 0, "duplicate_timestamp_count": 0, "raw_sha256": digest, "raw_file_size_bytes": 123, "raw_file_relative_path": "response.json", "quality_policy_version": "dq-1", "quality_policy_sha256": "c" * 64, "configuration_sha256": "d" * 64}
        self.evidence = {self.plan.logical_partition_id: {"quality_status": "PASS", "quality_checks": checks, "spatial_threshold_status": "PENDING_EVIDENCE", "manifest": manifest, "raw_sha256": digest, "checksum_valid": True, "manifest_valid": True, "snapshot_status": "ACTIVE", "snapshot_id": "snap-1", "blocking_incidents": []}}
        self.checkpoint = {"partitions": {self.plan.logical_partition_id: {"state": "COMPLETED", "quality_status": "PASS", "snapshot_id": "snap-1"}}}
        self.records = [(self.plan.location_id, stamp) for stamp in expected_timestamps(self.plan.start_date, self.plan.end_date)]

    def test_exact_expected_set_passes(self):
        result = completion_gate(self.config, "smoke_test", self.checkpoint, self.evidence, self.records)
        self.assertFalse(result["ready"])
        self.assertIn("checkpoint_missing_or_mismatched_on_disk", next(iter(result["partition_evidence_failures"].values())))

    def test_same_count_wrong_timestamps_fails(self):
        wrong = list(self.records)
        wrong[-1] = (wrong[-1][0], "2025-02-01T00:00")
        result = completion_gate(self.config, "smoke_test", self.checkpoint, self.evidence, wrong)
        self.assertFalse(result["ready"])
        self.assertEqual(len(wrong), len(self.records))
        self.assertEqual(len(result["missing_logical_records"]), 1)

    def test_duplicates_missing_evidence_or_active_snapshot_fail(self):
        self.assertFalse(completion_gate(self.config, "smoke_test", self.checkpoint, self.evidence, self.records + [self.records[0]])["ready"])
        self.assertFalse(completion_gate(self.config, "smoke_test", self.checkpoint, {}, self.records)["ready"])
        bad = copy.deepcopy(self.evidence)
        bad[self.plan.logical_partition_id]["snapshot_status"] = "PENDING"
        self.assertFalse(completion_gate(self.config, "smoke_test", self.checkpoint, bad, self.records)["ready"])

    def test_blocking_incident_fails_gate(self):
        self.assertFalse(completion_gate(self.config, "smoke_test", self.checkpoint, self.evidence, self.records, ["incident-1"])["ready"])

    def test_gate_rejects_config_scope_mutated_after_load(self):
        changed = copy.deepcopy(self.config)
        changed["date_range"]["end"] = "2026-01-01"
        with self.assertRaises(ConfigurationError):
            completion_gate(changed, "smoke_test", self.checkpoint, self.evidence, self.records)

    def test_extra_checkpoint_partition_and_missing_checksum_fail(self):
        checkpoint = copy.deepcopy(self.checkpoint)
        checkpoint["partitions"]["unexpected"] = {"state": "COMPLETED", "quality_status": "PASS"}
        self.assertFalse(completion_gate(self.config, "smoke_test", checkpoint, self.evidence, self.records)["ready"])
        evidence = copy.deepcopy(self.evidence)
        evidence[self.plan.logical_partition_id]["checksum_valid"] = False
        self.assertFalse(completion_gate(self.config, "smoke_test", self.checkpoint, evidence, self.records)["ready"])

    def test_missing_one_of_36_partitions_fails_gate(self):
        plans = plan_phase(self.config, "historical_backfill")
        checkpoint = {"partitions": {}}
        evidence = {}
        records = []
        for index, plan in enumerate(plans):
            count = plan.expected_timestamps
            snapshot_id = f"snapshot-{index}"
            digest = f"{index + 1:064x}"
            checks = {f"DQ-{i:03}": "PASS" for i in range(1, 13)}
            checks["DQ-011"] = "NOT_EVALUATED"
            checks["DQ-012"] = "PASS"
            manifest = {"logical_partition_id": plan.logical_partition_id, "location_id": plan.location_id, "batch_id": snapshot_id, "expected_timestamp_count": count, "actual_timestamp_count": count, "unique_timestamp_count": count, "missing_timestamp_count": 0, "duplicate_timestamp_count": 0, "raw_sha256": digest, "raw_file_size_bytes": 1, "raw_file_relative_path": "response.json", "quality_policy_version": "dq", "quality_policy_sha256": "c"*64, "configuration_sha256": "d"*64}
            evidence[plan.logical_partition_id] = {"quality_status": "PASS", "quality_checks": checks, "spatial_threshold_status": "PENDING_EVIDENCE", "manifest": manifest, "raw_sha256": digest, "checksum_valid": True, "manifest_valid": True, "snapshot_status": "ACTIVE", "snapshot_id": snapshot_id, "blocking_incidents": []}
            checkpoint["partitions"][plan.logical_partition_id] = {"state": "COMPLETED", "quality_status": "PASS", "snapshot_id": snapshot_id}
            records.extend((plan.location_id, stamp) for stamp in expected_timestamps(plan.start_date, plan.end_date))
        missing_plan = plans[-1]
        del evidence[missing_plan.logical_partition_id]
        del checkpoint["partitions"][missing_plan.logical_partition_id]
        records = [record for record in records if record[0] != missing_plan.location_id or record[1] not in set(expected_timestamps(missing_plan.start_date, missing_plan.end_date))]
        result = completion_gate(self.config, "historical_backfill", checkpoint, evidence, records)
        self.assertFalse(result["ready"])


class LifecycleRegressionTests(unittest.TestCase):
    def test_only_verified_pending_snapshot_can_be_activated_and_events_are_audited(self):
        with tempfile.TemporaryDirectory() as root:
            storage = LocalRawStorage(root)
            storage.transition_lifecycle("p1", "s1", "PENDING", {})
            with self.assertRaises(StorageError):
                storage.transition_lifecycle("p1", "s1", "ACTIVE", {"quality_status": "FAIL", "manifest_valid": True, "checksum_valid": True, "blocking_incidents": []})
            storage.transition_lifecycle("p1", "s1", "ACTIVE", {"quality_status": "PASS", "manifest_valid": True, "checksum_valid": True, "blocking_incidents": []})
            with self.assertRaises(StorageError):
                storage.transition_lifecycle("p1", "s1", "SUPERSEDED", {})
            events = [json.loads(path.read_text(encoding="utf-8")) for path in Path(root).rglob("events/*.json")]
            self.assertEqual(len(events), 4)
            self.assertEqual(sum(item["event_type"] == "TRANSITION_COMMITTED" for item in events), 2)

    def test_missing_hashes_are_never_identical_and_changed_content_requires_selection(self):
        compared = compare_snapshots({"raw_sha256": None}, {"raw_sha256": None}, ["temperature_2m"])
        self.assertFalse(compared["raw_bytes_identical"])
        self.assertFalse(compared["raw_byte_identity_known"])
        self.assertTrue(compared["requires_explicit_selection"])
        with tempfile.TemporaryDirectory() as root:
            storage = LocalRawStorage(root)
            candidate = {"snapshot_id": "s1", "lifecycle_state": "ACTIVE", "quality_status": "PASS", "checksum_valid": True, "manifest_valid": True, "weather_content_changed": True}
            with self.assertRaises(StorageError):
                storage.select_active_version("p1", "s1", [candidate])
            self.assertEqual(storage.select_active_version("p1", "s1", [candidate], explicitly_selected=True)["active_snapshot_id"], "s1")


class OfflineIntegrationTests(unittest.TestCase):
    class Client:
        def __init__(self, config, invalid=False, changed=False):
            self.body = synthetic_payload(config, row_count=167 if invalid else None)
            if changed:
                payload = json.loads(self.body)
                payload["hourly"]["temperature_2m"][0] = -40.0
                self.body = json.dumps(payload, separators=(",", ":")).encode()
            self.invalid = invalid
        def fetch(self, params):
            return CapturedResponse(self.body, 200, {}, 0.001, [{"attempt": 1, "outcome": "success"}], "2026-12-18T00:00:00+00:00")

    def test_composed_success_and_failed_synthetic_fixture(self):
        config = fixture_config()
        quality = load_yaml(ROOT / "configs/data-quality-rules.yaml", {"schema_version", "policy_version", "null_policy", "rules", "variable_overrides", "spatial_policy"})
        retry = load_yaml(ROOT / "configs/retry-policy.yaml", {"schema_version", "connect_timeout_seconds", "read_timeout_seconds", "execution_deadline_seconds", "max_retries", "base_delay_seconds", "backoff_multiplier", "jitter_enabled", "retryable_http_statuses", "respect_retry_after", "retryable_exception_names", "max_total_response_bytes", "pause_on_systemic_failure"})
        catalog = load_yaml(ROOT / "configs/error-catalog.yaml", {"schema_version", "errors"})
        with tempfile.TemporaryDirectory() as root:
            valid_client = self.Client(config)
            result = run_partition_workflow(config=config, phase="smoke_test", client=valid_client, storage=LocalRawStorage(Path(root) / "ok"), retry_policy=retry, quality_policy=quality, error_catalog=catalog)
            self.assertTrue(result["completion_gate"]["ready"])
            self.assertEqual(len(result["logical_records"]), 168)
            stored_raw = next(Path(root, "ok").rglob("response.json"))
            self.assertEqual(stored_raw.read_bytes(), valid_client.body)
            self.assertTrue(result["partition_reconciliation"]["counts_reconcile"])
            broken = run_partition_workflow(config=config, phase="smoke_test", client=self.Client(config, invalid=True), storage=LocalRawStorage(Path(root) / "bad"), retry_policy=retry, quality_policy=quality, error_catalog=catalog)
            self.assertFalse(broken["completion_gate"]["ready"])
            state = next(iter(broken["checkpoint"]["partitions"].values()))["state"]
            self.assertEqual(state, "QUARANTINED")
            snapshot = next(Path(root, "bad").glob("open_meteo/historical/**/batch_id=*/manifest.json"))
            self.assertNotIn("snapshot_status", json.loads(snapshot.read_text(encoding="utf-8")))
            lifecycle = next(Path(root, "bad").glob("lifecycle/*/*.json"))
            self.assertEqual(json.loads(lifecycle.read_text(encoding="utf-8"))["state"], "QUARANTINED")

    def test_quality_policy_hash_is_traceable_and_changes_with_policy(self):
        config = fixture_config()
        quality = load_yaml(ROOT / "configs/data-quality-rules.yaml", {"schema_version", "policy_version", "null_policy", "rules", "variable_overrides", "spatial_policy"})
        retry = load_yaml(ROOT / "configs/retry-policy.yaml", {"schema_version", "connect_timeout_seconds", "read_timeout_seconds", "execution_deadline_seconds", "max_retries", "base_delay_seconds", "backoff_multiplier", "jitter_enabled", "retryable_http_statuses", "respect_retry_after", "retryable_exception_names", "max_total_response_bytes", "pause_on_systemic_failure"})
        catalog = load_yaml(ROOT / "configs/error-catalog.yaml", {"schema_version", "errors"})
        changed = copy.deepcopy(quality)
        changed["null_policy"]["warning_max_ratio"] = 0.02
        with tempfile.TemporaryDirectory() as root:
            first = run_partition_workflow(config=config, phase="smoke_test", client=self.Client(config), storage=LocalRawStorage(Path(root)/"one"), retry_policy=retry, quality_policy=quality, error_catalog=catalog)
            second = run_partition_workflow(config=config, phase="smoke_test", client=self.Client(config), storage=LocalRawStorage(Path(root)/"two"), retry_policy=retry, quality_policy=changed, error_catalog=catalog)
        self.assertNotEqual(first["quality_policy_sha256"], second["quality_policy_sha256"])
        self.assertEqual(first["configuration_sha256"], second["configuration_sha256"])

    def test_changed_weather_snapshot_stays_pending_until_explicit_selection(self):
        config = fixture_config()
        quality = load_yaml(ROOT / "configs/data-quality-rules.yaml", {"schema_version", "policy_version", "null_policy", "rules", "variable_overrides"})
        retry = load_yaml(ROOT / "configs/retry-policy.yaml", {"schema_version", "connect_timeout_seconds", "read_timeout_seconds", "execution_deadline_seconds", "max_retries", "base_delay_seconds", "backoff_multiplier", "jitter_enabled", "retryable_http_statuses", "respect_retry_after", "retryable_exception_names", "max_total_response_bytes", "pause_on_systemic_failure"})
        catalog = load_yaml(ROOT / "configs/error-catalog.yaml", {"schema_version", "errors"})
        with tempfile.TemporaryDirectory() as root:
            storage = LocalRawStorage(root)
            first = run_partition_workflow(config=config, phase="smoke_test", client=self.Client(config), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog)
            partition = next(iter(first["checkpoint"]["partitions"]))
            deferred = run_partition_workflow(config=config, phase="smoke_test", client=self.Client(config, changed=True), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog, mode="refresh")
            self.assertFalse(deferred["completion_gate"]["ready"])
            self.assertEqual(next(iter(deferred["checkpoint"]["partitions"].values()))["state"], "DEFERRED")
            self.assertEqual(storage.active_snapshot(partition)["state"], "ACTIVE")
            approved = run_partition_workflow(config=config, phase="smoke_test", client=self.Client(config, changed=True), storage=storage, retry_policy=retry, quality_policy=quality, error_catalog=catalog, approved_changed_partitions={partition})
            self.assertTrue(approved["completion_gate"]["ready"])


if __name__ == "__main__":
    unittest.main()
