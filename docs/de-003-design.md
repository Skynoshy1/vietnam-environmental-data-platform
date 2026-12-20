# DE-003 Design: Open-Meteo API Validation

## Document Information

| Field | Value |
|---|---|
| Task | DE-003: Open-Meteo API Validation and local non-commercial MVP closeout |
| Version | 1.2 |
| Prepared | 2026-12-18 |
| Source | SRC-001, Open-Meteo Historical Weather API |
| Scope | Controlled user-run live smoke, monthly and three-location samples; offline implementation/regression tests; no production backfill |
| Source approval | SRC-001 and SRC-002 remain Conditional; public redistribution review remains open |
| Part 2A review status | Historical submission status: In Review; DE-003 is now Done for local non-commercial MVP scope |

## 1. Objective and Scope

Prepare a safe, reproducible framework for validating the approved 2025 hourly ERA5 archive requests for Hanoi, Da Nang and Ho Chi Minh City. Part 1 implements configuration, calendar-aware planning, an API client, raw artifact handling, quality/recovery primitives and offline checks. It does not perform live extraction, historical backfill, full automated testing, or final technical review.

Baseline alignment: FR-02, FR-04, FR-05 and FR-06, plus NFR-01 through NFR-03 and NFR-07. This task is a technical validation foundation, not production readiness.

## 2. Decision and Evidence Register

| Decision | Classification | Evidence / caveat |
|---|---|---|
| Public non-commercial `https://archive-api.open-meteo.com/v1/archive`; model `era5`; hourly; JSON; UTC | Approved task configuration | Provider endpoint docs reviewed 2026-12-18; no request made |
| Approved coordinates and eight variables | Approved for technical validation only | Values exactly as supplied in task; not production city boundaries |
| Hourly arrays, `hourly_units`, returned coordinates and UTC metadata | Provider response contract | [Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api); payload behavior remains untested |
| ERA5 global hourly coverage; published range 1940 onward | Provider documentation | [Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api); no point response validated |
| Unit parameters: `temperature_unit=celsius`, `precipitation_unit=mm`, `wind_speed_unit=kmh` | Documented supported request values | Same provider API documentation |
| Free API usage is non-commercial and rate limited; returned data license is CC BY 4.0 | Current service and data governance | [Terms](https://open-meteo.com/en/terms), [license](https://open-meteo.com/en/license); use-case license review remains open |
| Maximum response 16 MiB, overall run deadline 900 s | Provisional local safety policy | Configurable; calibrate with offline fixtures and a later approved live sample |
| Null warning threshold 1% | Provisional quality policy | Configurable; denominator is expected hourly positions per variable |
| Spatial mismatch distance | Pending evidence | Calculate and record distance; no accept/reject threshold is invented |
| Dependency policy | Justified additions | PyYAML parses required YAML configs; Requests provides streaming TLS HTTP client. Neither is installed by this task; declared in `requirements.txt`. |

All eight approved hourly variable names and documented units were checked against the official [Historical Weather API parameter definitions](https://open-meteo.com/en/docs/historical-weather-api): `temperature_2m` (°C), `relative_humidity_2m` (%), `precipitation` (mm), `wind_speed_10m` (km/h), `wind_direction_10m` (°), `surface_pressure` (hPa), `cloud_cover` (%) and `shortwave_radiation` (W/m²). No variable or model has been silently substituted. This is documentation verification only, not technical connectivity validation.

## 3. Approved Request Configuration

| Field | Value |
|---|---|
| Source / provider | SRC-001 / Open-Meteo |
| Endpoint | `https://archive-api.open-meteo.com/v1/archive` |
| Access | Public non-commercial API |
| Model | `era5` |
| Granularity / timezone / format | Hourly / UTC / JSON |
| Historical interval | 2025-01-01 through 2025-12-31 inclusive |
| Locations | LOC-001 Hanoi (21.0285, 105.8542); LOC-002 Da Nang (16.0544, 108.2022); LOC-003 Ho Chi Minh City (10.8231, 106.6297) |
| Hourly variables | The eight names in the preceding decision register |

Provider request parameters use `latitude`, `longitude`, `start_date`, `end_date`, `hourly`, `models`, `timezone`, `temperature_unit`, `wind_speed_unit`, `precipitation_unit`, and `format`. The `models` parameter and unit/timezone parameters are documented by the official API reference. The endpoint's default is JSON; request units are configuration-driven and protected by the approved scope fingerprint. Actual parameter acceptance remains pending live validation.

## 4. Extraction Phases and Expected Counts

Date intervals sent to the API use inclusive ISO dates. The planner computes hours by calendar days; it does not approximate months as 30 days.

| Phase | Requests/partitions | Expected timestamps/records | Expected weather positions |
|---|---:|---:|---:|
| A: Smoke test | 1 | 7 × 24 = 168 | 1,344 |
| B: Multi-location test | 3 | 3 × 30 × 24 = 2,160 | 17,280 |
| C: 2025 backfill | 36 monthly location partitions | 3 × 365 × 24 = 26,280 | 26,280 × 8 = 210,240 |

The 36 Phase C partitions are 12 calendar months per 3 locations. Phase C has 36 planned initial HTTP requests excluding retries and Phase A/B; provider quota accounting can count a request differently, so request count is not represented as quota units. Date plan generation verifies adjacent partitions for gaps and overlaps. The entire 2025 date interval contains 365 days; monthly boundaries are computed with the calendar module.

## 5. Storage, Partitioning and Artifact Contract

Raw files are local and excluded by the repository `data/` ignore rule. Proposed layout:

```text
data/raw/open_meteo/historical/location=LOC-XXX/year=2025/month=MM/batch_id=<unique>/
  response.json
  manifest.json
data/raw/lifecycle/<logical_partition_id>/<snapshot_id>.json
data/raw/checkpoints/open_meteo.json
data/quarantine/open_meteo/...
data/runtime/open_meteo/...
```

The snapshot hash is SHA-256 over the concatenated byte chunks yielded by the HTTP client's `iter_content` after HTTP transfer/content decoding, before JSON parsing, normalization or reserialization. A byte length and hash are verified before atomic promotion from a same-parent temporary staging directory. Existing snapshot destinations are rejected; partial staging artifacts are moved to quarantine where possible. Local filesystem rename and fsync safeguards do not provide database ACID guarantees. Runtime reports and logs are separate from raw responses.

Path targets are resolved and checked beneath the configured storage root. Batch IDs must be unique; overwrites fail. Manifest and lifecycle state are separate files. A snapshot can be PENDING, ACTIVE, SUPERSEDED, QUARANTINED or REJECTED; selection of a downstream dataset version is explicit. No retention deletion occurs in DE-003.

Every successful response manifest records: manifest schema version; source/provider; batch and logical partition IDs; location ID; requested and available returned coordinates; requested model and provider-confirmed model status; exact request parameters and date range; granularity/timezone; returned units; extraction UTC time; duration; HTTP status; attempt/retry history; expected/actual/unique/missing/duplicate timestamps; per-variable null counts and ratios; execution and quality statuses; quality policy version/config hash; raw relative path, size and SHA-256; license and source reference; error references. Unknown/unreturned metadata is null or explicitly unavailable, never fabricated. Requested model is distinguished from provider-confirmed model if the response does not identify a model.

Config hash: SHA-256 of canonical JSON encoding of the parsed Open-Meteo YAML mapping (`sort_keys`, compact separators, UTF-8, no ASCII escaping). It identifies the policy/config used, not source data. Logical partition, attempt/batch ID, raw byte identity and selected dataset version remain distinct. Weather-content comparison hashes timestamps and the eight configured arrays, excluding volatile response envelope metadata. Different raw hash alone does not establish changed weather values; changed content preserves both snapshots and requires explicit selection.

## 6. Data Quality Rules

| Rule | Check | Policy |
|---|---|---|
| DQ-001 | Valid UTF-8 JSON | Fail if decoding or JSON parsing fails |
| DQ-002 | Required envelope, hourly, units and schema | Required keys validated; unexpected schema recorded |
| DQ-003 | Exact expected timestamp set | Compare expected hourly timestamp set, not only count |
| DQ-004 | Unique timestamps | Any duplicate fails |
| DQ-005 | Null detection per variable | 0 = PASS; (0, 1%] = WARNING; >1% = FAIL; expected hourly positions denominator |
| DQ-006 | All eight array lengths | Each must match timestamps; absent arrays reported separately |
| DQ-007 | Numeric values and configured ranges | No booleans/strings; physical constraints only where approved in YAML |
| DQ-008 | Units | Compare actual `hourly_units` values to expected configuration |
| DQ-009 | Temporal consistency/timezone | Expected UTC timestamps and UTC offset 0 |
| DQ-010 | Raw file integrity | Recompute byte length and SHA-256 and compare manifest |
| DQ-011 | Spatial coordinates | Haversine with R=6371.0088 km; <=10.0 PASS, >10.0 and <=20.0 WARNING (accepted, retain spatial warning), >20.0 FAIL and block activation; preserve requested and returned coordinates |
| DQ-012 | Provenance metadata | Required metadata fields must exist; missing metadata fails |

Quality statuses are PASS, WARNING, FAIL or NOT_EVALUATED. Null arrays/missing timestamps are separately visible from null values. If prerequisite schema checks fail, dependent checks are NOT_EVALUATED with a reason. Safe independent checks collect multiple errors. No raw repair, null imputation or coordinate snapping occurs. Policy version and canonical config hash accompany each validation; a policy change creates a traceable new validation result.

## 7. Data Quality Error Catalog

Stable DQ codes: `DQ_JSON_INVALID`, `DQ_FIELDS_MISSING`, `DQ_TIMESTAMP_MISSING`, `DQ_TIMESTAMP_DUPLICATE`, `DQ_NULL_VALUES`, `DQ_ARRAY_LENGTH`, `DQ_NUMERIC_TYPE`, `DQ_VALUE_RANGE`, `DQ_UNIT_MISMATCH`, `DQ_TIMEZONE_INVALID`, `DQ_CHECKSUM_MISMATCH`, `DQ_SPATIAL_INVALID`, `DQ_METADATA_MISSING`, `DQ_SCHEMA_UNEXPECTED`. Errors carry rule, severity, source/batch/partition, timestamp, affected field, expected/observed values, retry eligibility, scope, evidence, root-cause status and recommended resolution as available. Error severity is separate from batch quality status. Root cause defaults to UNDETERMINED.

## 8. Operational Error Catalog

Stable operational codes: `OP_DNS_FAILURE`, `OP_CONNECT_TIMEOUT`, `OP_READ_TIMEOUT`, `OP_CONNECTION_RESET`, `OP_EMPTY_RESPONSE`, `OP_HTTP_429`, `OP_HTTP_CLIENT`, `OP_HTTP_SERVER`, `OP_TLS_FAILURE`, `OP_DISK_SPACE`, `OP_FILE_WRITE`, `OP_APPLICATION`. Structured error records include error ID/code/name/type/category, severity, source/batch/partition, UTC timestamp, field, HTTP status, exception type, attempt count, retry eligibility, impact scope, evidence, root cause (`UNDETERMINED` until known), resolution state and recommended action. Symptoms do not establish provider fault.

## 9. Retry, Timeouts and Diagnostics

Provisional config: connect 10 seconds, read 60 seconds, 3 retries after first attempt, exponential delays 2/4/8 seconds with jitter, total orchestration deadline 900 seconds, maximum response 16 MiB. The client runs the blocking request/stream in a daemon worker and bounds the caller wait by the remaining monotonic deadline. It closes an available response when the deadline expires. A worker blocked below the Requests/socket layer may take additional OS/network time to unwind; it cannot return a late response to the caller. No retry is allowed for invalid configuration/request, 4xx other than 429, TLS certificate failure, or disk/file validation failure. 429 and configured transient 5xx respect `Retry-After`; if the wait exceeds deadline, defer instead of retrying early. Attempts and delays are retained.

On no response: status is null, `response_received=false`, quality is NOT_EVALUATED, checkpoint is preserved, observed exception and retry exhaustion are recorded. Diagnostics classify available DNS/connect/TLS/read evidence, request endpoint/history and provider status evidence without extra uncontrolled requests. Source-level pause is available in policy; a full circuit breaker is deferred.

## 10. Checkpoints, Recovery and Idempotency

Checkpoint every logical partition with state COMPLETED, FAILED, PENDING, QUARANTINED or DEFERRED, batch IDs, snapshot IDs, validation status and timestamps. Fail Fast in Phases A/B for mandatory failures. Historical backfill allows conditional recovery only for confirmed local impact with known scope; systemic/unknown-scope failure fails fast. Continue independent partitions only when safe; never silently skip. Resume missing/failed/pending/deferred partitions; preserve completed unaffected partitions; quarantined partitions require remediation. Replay uses the logical partition key and a new unique attempt/batch ID, with no overwrite of raw snapshot. Selected data must not have duplicate logical records.

Lifecycle transitions are audited and validated. A newer snapshot with changed or indeterminate weather content stays PENDING and the checkpoint is DEFERRED until explicit selection approval. When weather content is identical, the prior ACTIVE snapshot may be superseded safely. Missing raw hashes never establish byte identity.

## 11. Reconciliation and Completion Gate

The gate regenerates expected work from the approved configuration and phase, then reconciles partitions, states, exact hourly timestamp sets, accepted snapshots, unique records, quality statuses, provenance and integrity. Historical-backfill readiness is fail-closed unless all 36 partitions and 26,280 expected unique location/timestamp records are represented; phase A/B gates use their own approved plan. No unexpected records may exist, mandatory checks must pass (policy warnings are allowed), every manifest/checksum must validate, and blocking incidents must be resolved. Execution success alone is not readiness. Missing evidence produces `ready=false`.

## 12. Planned Test Scenarios and Current Verification Results

| ID | Scenario | Verification evidence planned | Current offline result |
|---|---|---|---|
| TC-001 | Valid API response | Mock JSON passes required checks | PASS: `OfflineIntegrationTests.test_composed_success_and_failed_synthetic_fixture` (synthetic integration) |
| TC-002 | Invalid JSON | DQ-001 fail, dependent checks not evaluated | PASS: `QualityRegressionTests.test_invalid_json_and_unhashable_timestamp_become_structured_failures` |
| TC-003 | Duplicate timestamps | DQ-004 identifies duplicates | PASS: `test_tc003_duplicate_timestamps_fail_uniqueness` |
| TC-004 | Missing timestamps | DQ-003 reports exact missing set | PASS: `test_tc004_missing_timestamp_reports_exact_shortfall` |
| TC-005 | Null values within threshold | Per-variable warning at or below 1% | PASS: `test_tc005_null_below_policy_threshold_is_warning` |
| TC-006 | Null values exceeding threshold | Per-variable fail above 1% | PASS: `test_tc006_null_above_policy_threshold_fails` |
| TC-007 | Invalid relative humidity | DQ-007 range failure | PASS: `test_tc007_humidity_outside_physical_range_fails` |
| TC-008 | Unit mismatch | DQ-008 mismatch evidence | PASS: `test_tc008_unit_mismatch_fails` |
| TC-009 | Checksum mismatch | PASS: `test_tc009_checksum_mismatch_quarantines_and_blocks_completion` |
| TC-010 | API timeout | Retry bounded and attempt logged | PASS: `ClientRegressionTests.test_configured_timeout_base_class_retries_subclass` |
| TC-011 | HTTP 429 and Retry-After | Delay honored or deferred by deadline | PASS: `ClientRegressionTests.test_retry_after_is_minimum_even_with_jitter`; deadline defer covered separately |
| TC-012 | HTTP 400 without retry | Single attempt; permanent error | PASS: `test_tc012_http_400_is_not_retried` |
| TC-013 | Confirmed local partition failure | Other independent safe partitions may continue | PASS: `test_tc013_partition_local_failure_does_not_stop_independent_partitions` |
| TC-014 | Systemic failure | Fail Fast; no additional partitions run | PASS: `test_rev009_fail_fast_stops_subsequent_requests_on_429` |
| TC-015 | Idempotent partition replay | No duplicate selected logical records | PASS: `test_tc015_replay_one_partition_keeps_records_unique_and_gate_ready` |
| TC-016 | Changed snapshot content | Both versions retained; explicit selection required | PASS: `OfflineIntegrationTests.test_changed_weather_snapshot_stays_pending_until_explicit_selection` |
| TC-017 | Incomplete 35-of-36 dataset | Completion Gate fails with one missing partition | PASS: `GateRegressionTests.test_missing_one_of_36_partitions_fails_gate` |
| TC-018 | Complete and valid 36-of-36 dataset | Gate passes only with all evidence and 26,280 records | PASS: `test_tc018_full_36_partition_acceptance_with_synthetic_data` (synthetic only) |
| TC-019 | Configuration-driven threshold change | New config hash and traceable validation result | PASS: `OfflineIntegrationTests.test_quality_policy_hash_is_traceable_and_changes_with_policy` |
| TC-020 | Interrupted file write | No active batch; partial artifact quarantined | PASS: `test_tc020_interrupted_snapshot_promotion_never_becomes_acceptable` |
| TC-021 | DNS resolution failure | PASS: `test_tc021_dns_failure_is_classified_retried_and_preserves_evidence` |
| TC-022 | Connection timeout | Connect phase recorded, retry budget honored | PASS: ConnectTimeout case in `test_tc023_connect_and_read_timeouts_retry_without_live_network` |
| TC-023 | Read timeout | Read phase recorded, retry budget honored | PASS: ReadTimeout case in `test_tc023_connect_and_read_timeouts_retry_without_live_network` |
| TC-024 | Empty response | OP_EMPTY_RESPONSE, quality NOT_EVALUATED | PASS: `test_tc024_empty_http_200_body_has_empty_response_classification` |
| TC-025 | Persistent provider unavailability | Bounded exhaustion and source pause | PASS: `test_tc025_persistent_503_exhausts_retry_budget_and_fails_fast` |
| TC-026 | Provider recovery | Resume from checkpoint without replaying unaffected accepted work | PASS: `test_tc026_provider_recovery_preserves_completed_partition` |
| TC-027 | Checkpoint recovery without gaps or logical duplicates | Reconcile partition and timestamp sets | PASS: `test_tc027_missing_checkpoint_partition_is_refetched_without_gaps_or_duplicates` |
| TC-028 | Overall execution deadline exceeded | Stop/defer; do not exceed configured retry budget | PASS: `test_rev008_caller_deadline_is_hard_even_when_close_blocks` and `ClientRegressionTests.test_deadline_bounds_blocked_stream` |

## 13. Acceptance Criteria Traceability

The approved prompt gives the AC ID ranges and category groups but not a separate numbered verbatim AC list. The rows below decompose the requirements in Sections 6-19 into the 34 requested IDs. Status cells distinguish Part 1 offline checks, Part 2A regression evidence, pending work and blocked criteria.

| ID | Requirement description (Part 1 decomposition) | Implementation | Planned verification / evidence | Status |
|---|---|---|---|---|
| AC-001 | Load source identity, endpoint, locations, model and variables from config | `src/utils/config.py` | Config validation and dry-run | OFFLINE TEST PASSED - config scope regression tests |
| AC-002 | Reject malformed, incomplete, unknown or unsupported config | `src/utils/config.py` | Invalid fixture checks in Part 2 | OFFLINE TEST PASSED - config validation regression tests |
| AC-003 | Generate calendar-aware hourly request plans | `src/ingestion/planner.py` | Offline planner output | OFFLINE CHECK PASSED - Part 1 planner dry-run |
| AC-004 | Prevent gaps/overlaps and represent 36 partitions/26,280 rows | `planner.py` | Offline assertions for counts/boundaries | OFFLINE CHECK PASSED - Part 1 calendar partition checks |
| AC-005 | Provide API client abstraction with bounded response | `src/ingestion/open_meteo.py` | Mocked transport in Part 2 | OFFLINE TEST PASSED - mocked HTTP capture |
| AC-006 | Capture attempts, response status, duration and errors | `open_meteo.py`, `src/utils/errors.py` | Mock response/error cases | OFFLINE TEST PASSED - retry attempt/error history |
| AC-007 | Preserve exact client response bytes and raw metadata | `src/storage/raw_storage.py` | Fixture hash and byte comparison | OFFLINE TEST PASSED - synthetic raw persistence and hash |
| AC-008 | Generate full reproducibility manifest | Design contract; manifest persistence primitive | Manifest schema and sample fixture in Part 2 | OFFLINE TEST PASSED - integrated manifest generation and validation |
| AC-009 | Store immutable snapshots atomically with size/hash verification | `raw_storage.py` | Temp filesystem tests | OFFLINE TEST PASSED - synthetic immutable snapshot workflow |
| AC-010 | Prevent traversal, overwrite and unsafe artifacts | `raw_storage.py` | Adversarial path/write tests | IMPLEMENTED - NOT TESTED |
| AC-011 | Validate JSON and schema (DQ-001/002) | `quality_engine.py` | TC-001/002 and schema fixtures | OFFLINE TEST PASSED - synthetic valid/malformed payloads |
| AC-012 | Compare expected timestamp set, uniqueness and UTC (DQ-003/004/009) | `quality_engine.py` | TC-003/004 and timezone fixtures | OFFLINE TEST PASSED - exact planned timestamp set gate |
| AC-013 | Detect nulls with expected-position denominator and provisional thresholds | `quality_engine.py`, YAML | TC-005/006 and threshold-change fixture | IMPLEMENTED - NOT TESTED |
| AC-014 | Validate all eight arrays, numeric types and approved physical constraints | `quality_engine.py`, YAML | TC-007 and array/value fixtures | OFFLINE TEST PASSED - malformed arrays and model mismatch |
| AC-015 | Validate units, checksum and required provenance (DQ-008/010/012) | `quality_engine.py` | Unit/hash/metadata fixtures | OFFLINE TEST PASSED - mandatory units and manifest integrity |
| AC-016 | Enforce approved spatial discrepancy thresholds (DQ-011) | `spatial_difference_km`, `configs/data-quality-rules.yaml`, `quality_engine.py` | `test_dq011_approved_spatial_distance_statuses`; `test_dq011_failure_quarantines_snapshot_and_blocks_gate` | OFFLINE TEST PASSED - PASS/WARNING/FAIL boundaries and gate rejection |
| AC-017 | Separate quality from operational errors and use stable codes | `error-catalog.yaml`, `errors.py` | Catalog uniqueness and error fixtures | IMPLEMENTED - NOT TESTED |
| AC-018 | Collect safe independent errors and mark dependent checks not evaluated | `quality_engine.py` | Multi-error/prerequisite failure fixtures | OFFLINE TEST PASSED - NOT_EVALUATED and structured malformed response |
| AC-019 | Use bounded retries, jitter, Retry-After and retry eligibility | `retry-policy.yaml`, `open_meteo.py` | TC-010/011/012 | OFFLINE TEST PASSED - Retry-After, jitter floor and ChunkedEncodingError |
| AC-020 | Enforce connect/read timeout configuration and total deadline | `open_meteo.py` | TC-022/023/028 | OFFLINE TEST PASSED - blocked stream bounded by deadline; see residual risk |
| AC-021 | Record attempts, delays, status-null and no-response evidence | `open_meteo.py`, `errors.py` | No-response fixtures | OFFLINE TEST PASSED - failed attempts retained with structured evidence |
| AC-022 | Pause source/Fail Fast on systemic or unknown-scope incidents | `recovery.py`, retry YAML | TC-013/014/025 | IMPLEMENTED - NOT TESTED |
| AC-023 | Persist checkpoints per partition and resume safe work | `raw_storage.py`, `recovery.py` | TC-027 | OFFLINE TEST PASSED - integration checkpoint persistence |
| AC-024 | Preserve accepted partitions and never silently skip failed work | `recovery.py` | TC-013/026/027 | IMPLEMENTED - NOT TESTED |
| AC-025 | Maintain lifecycle states and explicit version selection | `raw_storage.py`, `reconciliation.py` | TC-015/016 | OFFLINE TEST PASSED - audited lifecycle and activation guards |
| AC-026 | Reconcile partitions, timestamps, rows, quality and evidence | `reconciliation.py`, `recovery.py` | TC-017/018/027 | OFFLINE TEST PASSED - exact records and complete evidence gate |
| AC-027 | Provide safe dry-run default and reject accidental network execution | `scripts/validate_open_meteo.py` | Run CLI and inspect network_accessed=false | OFFLINE CHECK PASSED - Part 1 dry-run and live guard |
| AC-028 | Keep TLS verification enabled and avoid credentials in logs | `open_meteo.py` | Inspect session request settings/log output | IMPLEMENTED - NOT TESTED |
| AC-029 | Bound payload and execution resource use | `open_meteo.py`, YAML | Oversize/deadline fixtures | IMPLEMENTED - NOT TESTED |
| AC-030 | Handle DNS/connect/TLS/read/empty response diagnostics | `open_meteo.py`, catalog | TC-021 to TC-024 | PARTIAL OFFLINE TEST - blocked stream and chunked body; other diagnostics pending |
| AC-031 | Handle insufficient disk and failed/partial writes without activation | `raw_storage.py`, catalog | TC-020 and disk-failure fixture | IMPLEMENTED - NOT TESTED |
| AC-032 | Recover from provider failure and resume checkpoints | `recovery.py` | TC-025/026/027 | IMPLEMENTED - NOT TESTED |
| AC-033 | Completion Gate fails closed unless every full-year acceptance condition is met | `recovery.py` | TC-017/018 | OFFLINE TEST PASSED - missing partition/evidence/record failures |
| AC-034 | Keep Part 2-4 pending; preserve evidence and no readiness claim | Backlog and this design | Review final report | IMPLEMENTED - NOT TESTED |

## 14. Operational Error Catalog and Residual Risk

Residual limitations: smoke, monthly pilot and three-location sample results are recorded in Sections 18, 20 and 22. They verify local non-commercial MVP samples, not a full-year backfill, all provider behavior, or repeat workload. The reported fractional call cost is compared with current published limits in the DE-003 closeout below and the source registry; the estimate is not quota assurance. The HTTP caller deadline is hard; timeout cleanup is requested asynchronously, and a blocked daemon worker may remain until the OS/network layer unwinds. The DQ-011 threshold is approved and implemented as recorded in Section 22 and the source registry. Filesystem changes across lifecycle, pointer, manifest and checkpoint files do not provide database ACID, but an activation journal supports rollback/recovery and the gate rejects inconsistent evidence. The 16 MiB cap and 900-second deadline are provisional.

## 15. Part Gates and Pending Work

- **Part 2A:** corrective actions and regression evidence are recorded in this document; historical coverage limitations remain in the scenario traceability.
- **Part 3:** user-run smoke, monthly pilot and three-location results are recorded in Sections 18, 20 and 22. Official Free/Open-Access terms and limits were rechecked for closeout; the cost comparison is an estimate, not full-year workload proof.
- **DE-003 closeout:** Done for the local non-commercial MVP validation scope. It does not approve production use, a full-year backfill, or public redistribution. Keep source records Conditional and preserve raw evidence locally.

DE-003 is **Done** for its local non-commercial MVP scope. SRC-001 and SRC-002 remain **Conditional**. `provider_confirmed_model` remained `null` on every reported live run; requested ERA5 was not confirmed by provider response metadata. Public redistribution and combined CC BY 4.0/ODbL review remain pending. Any full-year/repeated workload requires a separate assessment.


## Part 2B — Operational Hardening & Regression Evidence

- **Historical review status:** At the Part 2B review snapshot, `DE-003` was `In Progress`, `SRC-001` and `SRC-002` were `Conditional`, and no live calls had been made in that review branch. Later user-run evidence and final local-MVP closeout are recorded in Sections 18, 20, 22 and 23.
- **Offline Test Suite at Part 2B review**: 45/45 passed via `python -m pytest -q`. Subsequent corrective regressions are listed below with their current evidence; this historical count is not the current suite count.
- **Dry-Run & CLI Safety**: `smoke_test` (1 partition, 168 records), `multi_location_test` (3 partitions, 2,160 records), and `historical_backfill` (36 partitions, 26,280 records) all passed with `network_accessed: false`; `--execute-live` remains blocked.
- **Known Limitations**:
  - **HTTP Cancellation**: Python `requests` / OS sockets do not support safe mid-flight socket cancellation from another thread; `OpenMeteoClient` closes the response if available, marks `cleanup_status`, and refuses to spawn new worker threads while an orphaned worker is still alive.
  - **Multi-file Filesystem Atomicity**: `LocalRawStorage` uses atomic `os.replace` for `checkpoints/open_meteo.json` and `active_pointers/<partition>.json`, plus append-only `audit/<partition>.jsonl`, but multi-file updates across `response.json`, `manifest.json`, and `lifecycle/` are not an ACID database transaction.

## 16. Independent Review Findings ? Corrective Regression Evidence

| Finding | Regression evidence | Result |
|---|---|---|
| REV-001: on-disk completion evidence | `tests/test_de003_part2b.py::test_rev007_completion_gate_rejects_tampered_disk_manifest`, `..._checkpoint_on_disk`, `..._active_pointer`, and raw/manifest/lifecycle tamper tests | PASS ? gate compares persisted manifest, raw SHA-256/size, checkpoint, raw logical records, lifecycle provenance, and active pointer |
| REV-002: activation rollback | `tests/test_de003_part2b.py::test_rev011_fault_injection_rolls_back_lifecycle_and_pointer` and `..._process_crash_journal_recovers_previous_active_snapshot` (new ACTIVE, pointer swap, old supersede, restart recovery) | PASS ? restores previous lifecycle and pointer; asserts one ACTIVE and `active_snapshot()` |
| REV-003: malformed response quarantine | `tests/test_de003_part2b.py::test_rev012_malformed_hourly_time_is_quarantined_before_gate` | PASS ? raw response retained, structured DQ-003 error recorded, snapshot quarantined and gate rejected |
| REV-004: systemic incident resume | `tests/test_de003_part2b.py::test_rev009_open_incident_blocks_gate_until_resolved` and `..._resume_closes_fail_fast_incident_only_with_full_recovery` | PASS ? OPEN blocks; resume resolves only after all partitions have accepted disk-backed evidence |
| REV-005: caller deadline | `tests/test_de003_part2b.py::test_rev008_caller_deadline_is_hard_even_when_close_blocks` | PASS ? pre-header and stream cases return within measured hard deadline tolerance; cleanup is asynchronous |
| REV-006: metadata field schema | `tests/test_de003_part2b.py::test_rev012_metadata_field_schema_rejects_wrong_types_and_nonfinite_values` | PASS ? scalar type, boolean-as-number, NaN and infinity rejection; valid scalar controls pass |

At the DE-003 Part 2B corrective review commit, the offline suite comprised 59 tests. The original TC-003?TC-009, TC-012?TC-015, TC-018, TC-020?TC-027 remain NOT EXECUTED as individually specified scenarios (some failure classes now have narrower regression coverage above). TC-001, TC-002, TC-010, TC-011, TC-016, TC-017 and TC-019 have existing test evidence; TC-028 is additionally covered by explicit caller elapsed-time assertions. No full 36-partition acceptance run or live/provider validation was performed.

## 17. Missing TC Scenario Verification (Branch `test/de-003-missing-scenarios`)

Source commit: `15b5984a1b5eb96cf6cc3ab3f6ee41be636df786` (`origin/main`). The added tests use synthetic responses, fake sessions, and temporary local storage only. Initial full-suite run exposed the two findings below (77 passed, 2 failed); after the minimal corrections, final full-suite result is 79 passed, 0 failed.

| TC | Regression test | Result and evidence |
|---|---|---|
| TC-003 | `test_tc003_duplicate_timestamps_fail_uniqueness` | PASS ? DQ-003 and DQ-004 fail for duplicated timestamp fixture. |
| TC-004 | `test_tc004_missing_timestamp_reports_exact_shortfall` | PASS ? exact missing timestamp and count reported. |
| TC-005 | `test_tc005_null_below_policy_threshold_is_warning` | PASS ? 1/168 null ratio produces WARNING. |
| TC-006 | `test_tc006_null_above_policy_threshold_fails` | PASS ? 2/168 exceeds configured threshold and fails. |
| TC-007 | `test_tc007_humidity_outside_physical_range_fails` | PASS ? humidity 100.1 fails DQ-007. |
| TC-008 | `test_tc008_unit_mismatch_fails` | PASS ? wrong temperature unit fails DQ-008. |
| TC-009 | Checksum mismatch | PASS after fix - persisted `response.json` is reread and verified; mismatch emits DQ-010, quarantines the partition, leaves no active pointer, and the gate rejects it. The initial failing run confirmed the lifecycle/checkpoint activation defect described above. |
| TC-012 | `test_tc012_http_400_is_not_retried` | PASS ? HTTP 400 returns after one attempt with retry eligibility false. |
| TC-013 | `test_tc013_partition_local_failure_does_not_stop_independent_partitions` | PASS ? both other locations are attempted and accepted; incomplete dataset gate stays false. |
| TC-014 | `test_rev009_fail_fast_stops_subsequent_requests_on_429` | PASS ? existing regression stops after systemic 429. |
| TC-015 | `test_tc015_replay_one_partition_keeps_records_unique_and_gate_ready` | PASS ? selected replay runs once; 2,160 logical records remain unique and gate passes. |
| TC-018 | `test_tc018_full_36_partition_acceptance_with_synthetic_data` | PASS ? 36 partitions and 26,280 unique records pass the disk-backed gate using synthetic fixtures only. |
| TC-020 | `test_tc020_interrupted_snapshot_promotion_never_becomes_acceptable` | PASS ? injected atomic-promotion interruption leaves no ACTIVE snapshot or pointer; failed stage is quarantined and gate rejects. |
| TC-021 | DNS resolution failure | PASS after fix - nested `socket.gaierror` is classified as `OP_DNS_FAILURE`; both retry attempts remain in structured evidence. The initial failing run confirmed the misclassification finding. |
| TC-022/023 | `test_tc023_connect_and_read_timeouts_retry_without_live_network` | PASS ? both ConnectTimeout and ReadTimeout retry once and capture HTTP 200. |
| TC-024 | `test_tc024_empty_http_200_body_has_empty_response_classification` | PASS ? empty HTTP 200 is classified `OP_EMPTY_RESPONSE`; one attempt with zero retries. |
| TC-025 | `test_tc025_persistent_503_exhausts_retry_budget_and_fails_fast` | PASS ? three attempts exhaust retry budget, fail-fast prevents subsequent partitions, completion remains false. |
| TC-026 | `test_tc026_provider_recovery_preserves_completed_partition` | PASS ? resume preserves prior completed location, fetches two remaining locations, and passes gate. |
| TC-027 | `test_tc027_missing_checkpoint_partition_is_refetched_without_gaps_or_duplicates` | PASS ? missing partition is refetched; exact 2,160-record set has no gaps or duplicates and gate passes. |

The two findings identified during the initial run were corrected and their regression tests now pass. TC-018 remains synthetic acceptance coverage, not provider validation. No live API or external dataset was used.

## 18. Part 3 Controlled Live Runner and Smoke Result

The CLI remains dry-run by default. Live execution requires both `--execute-live` and an explicit allowed phase; a changed configuration, an unapproved policy hash, or a plan outside its exact scope is rejected before constructing the HTTP client. The runner uses the configured Open-Meteo endpoint, existing retry policy, the tighter configured execution deadline, configured maximum response size, local raw storage, quality/provenance checks, persisted manifest/checkpoint, quarantine and the disk-backed Completion Gate. Output summarizes status and error IDs/codes without printing response bodies, request payloads or exception text. If the final gate rejects after activation, the committed activation journal is used to roll back lifecycle/pointer state and the checkpoint is marked FAILED.

### 18.1 Authorized LOC-001 Smoke Result

| Field | Observed result |
|---|---|
| Requested scope | LOC-001 / Hanoi, 2025-01-01 through 2025-01-07; one partition |
| Timestamp coverage | 168 / 168 unique hourly timestamps |
| Completion Gate | ACCEPTED |
| Batch / partition | `1860d815-c51c-4ace-9a3d-7064bacbe8a9` / `LOC-001-20250101-20250107` |
| Raw checksum | SHA-256 `cf25eb7be640ab3df60dbe3121dba01cec3ebf2d84835ed69886554187ca76d0`; locally recomputed and matched manifest |
| Lifecycle / pointer | `ACTIVE`; pointer identifies the same batch |
| Checkpoint | `COMPLETED` / quality `PASS` |
| Model | Requested `ERA5`; provider-confirmed model was absent from the response |
| Coordinates | Requested (21.0285, 105.8542); returned (21.0, 105.75) |

The raw response remains in the local ignored data store and is not included in this branch. The batch metadata, checkpoint, lifecycle and pointer were inspected locally. The run's Completion Gate result is recorded from the authorized run output; no live request was made during this branch's implementation or testing.

The requested-to-returned coordinate distance is approximately **11.27 km**, calculated with the Haversine great-circle formula:

`d = 2 * R * asin(sqrt(sin(dlat/2)^2 + cos(lat1) * cos(lat2) * sin(dlon/2)^2))`, where `lat1`, `lon1`, `lat2` and `lon2` are radians, `dlat = lat2 - lat1`, `dlon = lon2 - lon1`, and `R = 6371.0088 km` (mean Earth radius). The approved grid-offset policy reflects the supplied rationale that ERA5 coordinates use a 0.25° × 0.25° grid with a nearest-node offset of about 19.0–19.5 km in Vietnam: distances <=10.0 km PASS; >10.0 and <=20.0 km WARNING and accepted with the warning retained; >20.0 km FAIL and blocks activation. Requested and returned coordinates remain unchanged in the manifest.

After independent review and authorization, the exact command from the repository root is:

```powershell
python scripts/validate_open_meteo.py --execute-live --phase smoke_test
```

At the time this implementation branch was tested, no live request was made in that branch; broader Part 3 technical acceptance, observed monthly behavior, quota behavior and source licensing review were pending. Subsequent user-run evidence and current local-MVP closeout are recorded in Sections 20, 22 and 23.

### Part 3 Review Finding Traceability (Offline Only)

| Finding | Regression test | Evidence |
|---|---|---|
| Reject unapproved retry, quality and error-catalog policies in live mode before constructing a client | `tests/test_de003_part3_runner.py::test_live_rejects_custom_auxiliary_configuration_before_client_creation` (four parameter cases) | Changes to `max_retries`, null warning threshold, enabled quality rule and HTTP 429 severity each return sanitized `REJECTED_CONFIGURATION`; injected client and storage factories are forbidden and `network_accessed` is false. `test_dry_run_still_accepts_custom_auxiliary_configuration` preserves dry-run overrides. |
| Keep unexpected live exceptions out of console output while persisting safe error/checkpoint evidence and rolling back activation | `tests/test_de003_part3_runner.py::test_live_unexpected_exception_is_sanitized_and_persisted`; `test_checkpoint_write_failure_after_activation_rolls_back_snapshot` | Synthetic exception message includes a private URL/token marker; stdout/stderr contain neither marker nor traceback. Error type/status and OPEN incident are recorded; activation rollback is checked after checkpoint failure. No real network is used. |

These tests exercise the runner with injected clients and local temporary storage only. Live auxiliary policy hashes are pinned to the canonical parsed contents of the reviewed repository files; changing those files intentionally requires code review and hash update before live execution can be enabled. At that review snapshot, technical acceptance, live provider behavior, quota behavior and licensing review remained pending; later evidence and local-MVP closeout are recorded in Section 23.

## 20. Monthly Pilot Result (User Reported)

The following live-run result was supplied by the user. The command they ran was `python scripts/validate_open_meteo.py --execute-live --phase monthly_pilot`.

| Field | Reported result |
|---|---|
| Phase / partition | `monthly_pilot` / `LOC-001-2025-01` |
| Location and dates | Hanoi / 2025-01-01 through 2025-01-31 |
| Expected / actual timestamps | 744 / 744 |
| Completion Gate | `ACCEPTED`; no missing, unexpected, duplicate or malformed records; no blocking incidents |
| Partition state | `COMPLETED` |
| Batch ID / attempts | `c0dccc7a-142d-4929-9be7-5e8018ad028d` / 1 |
| Raw checksum | SHA-256 matched the manifest |
| Lifecycle / active pointer | `ACTIVE`; pointer matched the manifest |
| Checkpoint / quality | `COMPLETED` / `PASS` |
| Model | Requested `ERA5`; `provider_confirmed_model` was empty, so the provider did not confirm ERA5 |
| Request timezone | `UTC` |

No raw response is included or modified by this documentation update. The result is user-reported evidence; it is distinct from the smoke-run artifact inspected earlier. A successful single partition does not establish the quota or workload suitability of a larger extraction.

The earlier smoke result recorded in Section 18 showed requested coordinates (21.0285, 105.8542) and returned grid coordinates (21.0, 105.75), approximately **11.27 km** apart by the Haversine calculation documented there. Under the approved DQ-011 policy, this distance is WARNING and accepted with the offset recorded.

At the time this monthly-pilot section was first recorded, broader workload suitability, official quota verification and release licensing review remained open. The later user-reported multi-location evidence is in Section 22; current closeout and official limits are summarized in Section 23. SRC-001/SRC-002 remain **Conditional**.

## 21. Multi-Location Live Phase Support (Offline Regression Evidence)

The runner accepts `--execute-live --phase multi_location_test` only for the approved configuration: LOC-001 / Hanoi, LOC-002 / Da Nang and LOC-003 / Ho Chi Minh City; 2025-01-01 through 2025-01-30; one 720-timestamp partition per location; 2,160 total logical timestamps. Existing explicitly gated `smoke_test` and `monthly_pilot` scopes remain available. `historical_backfill` and phases outside these three remain blocked before client creation. The existing repository-config hash and scope fingerprint lock model, variables, request units, timezone, locations, dates and quality settings. Pinned SHA-256 checks reject modified retry, quality-rule or error-catalog files before client construction. Dry-run remains the default.

The pipeline validates and writes each partition independently. The whole-plan Completion Gate can accept only when all three partitions have complete records, quality evidence, disk-backed manifest/checksum, ACTIVE lifecycle, matching pointer and COMPLETED checkpoint. If a partition fails or is quarantined, any newly activated snapshots from that run are rolled back before the runner returns. Existing resume/replay logic is covered offline for unique 2,160-record results and does not activate a failed replay snapshot; a previously valid active version may be retained when a replay is quarantined.

| Regression evidence | What it verifies |
|---|---|
| `test_multi_location_dry_run_is_three_partitions_and_2160_timestamps` | Three exact partitions and no client construction/network in dry-run. |
| `test_multi_location_changed_project_scope_rejected_before_client` and `test_multi_location_auxiliary_policy_override_rejected_before_client` | Location, date, model, variables, units, timezone, quality, retry and catalog overrides are rejected before client construction. |
| `test_multi_location_success_gate_and_per_partition_evidence` | Synthetic success across all three locations; exact gate counts and per-partition request parameters, extraction start/end, requested/returned coordinates, model provenance, manifest, checksum, lifecycle, pointer and checkpoint. The provider-confirmed model remains empty when absent from the synthetic response. |
| `test_multi_location_retry_is_recorded_in_partition_manifest` | An injected offline HTTP session returns a retryable 503 then 200 for one location; the gate accepts only after recovery and that partition manifest records both attempts. |
| `test_multi_location_partial_failure_rolls_back_other_accepted_partitions` | One location's HTTP failure prevents global acceptance and rolls back the other two partitions. |
| `test_multi_location_quarantine_rejects_global_gate_and_rolls_back_good_locations` | One malformed location is quarantined; global gate rejects and other newly accepted snapshots roll back. |
| `test_multi_location_replay_and_resume_keep_exact_records_and_no_failed_activation`, `test_multi_location_failed_replay_quarantines_new_snapshot_and_preserves_only_prior_valid_active` | Replay/resume keep exactly 2,160 unique logical records; failed replay remains quarantined and does not replace the prior valid active snapshot. |

These implementation tests use synthetic responses and temporary storage only and are distinct from the user-reported live result below. They do not establish provider quotas or overall workload suitability. DQ-011 uses the approved threshold above. SRC-001 and SRC-002 remain Conditional. Current DE-003 closeout is recorded in Section 23.

## 22. Multi-Location Live Result (User Reported)

The following evidence was supplied by the user as the result of a live `multi_location_test` for 2025-01-01 through 2025-01-30. The raw response files remain local and are not included or modified in this branch. This section records supplied evidence; no API request was made during this change.

| Field | LOC-001 / Hanoi | LOC-002 / Da Nang | LOC-003 / Ho Chi Minh City |
|---|---|---|---|
| Requested → returned coordinates | (21.0285, 105.8542) → (21.0, 105.75) | (16.0544, 108.2022) → (16.0, 108.25) | (10.8231, 106.6297) → (10.75, 106.75) |
| Haversine DQ-011 | 11.27 km / WARNING | 7.92 km / PASS | 15.45 km / WARNING |
| Duration / raw size | 1.21 s / 39,749 bytes | 0.38 s / 40,045 bytes | 0.27 s / 40,124 bytes |
| Batch ID | `1eeca5ad-2cc4-4dda-9d66-9d3989af061d` | `332f6246-02d8-4742-9b4b-e9bd7afe657e` | `2b08325d-8733-4630-ae4c-d2969efb5c39` |
| Raw SHA-256 | `a86c6adbd5598d20490dcf3be89ee0e098ba549c064d89088e7e783b10644dc7` | `9397bc92afed0998e39d2c4314caadea650fb0bf281535d92b98d7a8d9fd5555` | `7f87afd6b55e93197b66f688d7bae5c01facd2d2f6754c7fb639db62718abb23` |

| Overall field | User-reported value |
|---|---|
| Run / gate | `LIVE_MULTI_LOCATION_TEST` / `ACCEPTED` |
| Partitions / logical records | 3/3 `COMPLETED` / 2,160/2,160 |
| Missing / unexpected / duplicate / malformed / blocking incidents | 0 / 0 / 0 / 0 / 0 |
| Per-partition timestamps | 720/720 each |
| Nulls | 0 across all 8 variables |
| Attempts / retries; HTTP | 1 / 0 each; HTTP 200 |
| Reported `data_quality_status` | `PASS` for each; spatial DQ-011 statuses are separately listed above |
| Requested / provider-confirmed model | `era5` / `null` (provider did not confirm the model) |
| License / timezones | `CC-BY-4.0`; UTC requested, response `GMT` |
| Extraction and request evidence | `extraction_started_at_utc`, `extraction_completed_at_utc`, and `request_parameters` populated |

The user also reported `X-RateLimit-*` headers: cost 1.7142857 per 30-day single-city request, limit 600.0, window 60 seconds, and remaining values 598.2857 → 596.5714 → 594.8571 (about 5.14 units total). A simple estimate at the same per-partition cost for 36 monthly partitions is about 61.71 units and 1.37 MB raw JSON. The estimate is not full-year workload validation; official published limits and the local-MVP closeout are summarized below. Public redistribution licensing remains pending. DE-003 is **Done** for the local non-commercial MVP; SRC-001 and SRC-002 remain **Conditional**.

## 23. DE-003 Closeout: Published Limits, Terms and Scope

The official Open-Meteo [Pricing](https://open-meteo.com/en/pricing) and [Terms of Use](https://open-meteo.com/en/terms) pages were reviewed on 2026-12-20. Free/Open-Access limits are 600 calls/minute, 5,000/hour, 10,000/day and 300,000/month; Historical Weather API is listed as available in Free/Open-Access. The free API is strictly non-commercial, with personal learning and qualifying non-profit/educational uses given as examples. Limits are applied per IP address and application, and the provider reserves the right to block misuse. Paid plans provide a commercial-use license and customer endpoint, with different API availability by plan. These terms do not imply a paid subscription is required for this project's local non-commercial MVP.

The user-reported observed cost was `1.7142857` units for each 30-day single-city request. At the same cost, 36 monthly partitions are estimated at `61.71` units and about `1.37 MB` of raw JSON. That is approximately 10.3% of the minute limit, 1.2% of the hourly limit, 0.6% of the daily limit and 0.02% of the monthly limit. This comparison assumes observed units map to provider quota accounting as expected; it is a planning estimate, not a full-year workload or quota guarantee. Retries and other applications sharing the IP/application add usage.

The API service terms and data license are separate. Returned data is under [CC BY 4.0](https://open-meteo.com/en/license), which requires appropriate attribution and indication of modifications. Local, non-commercial MVP validation is closed. Any future public release, especially a combined Open-Meteo/OSM dataset, needs a separate release-time check of CC BY 4.0 attribution/modification duties and OSM [ODbL](https://opendatacommons.org/licenses/odbl/1-0/) obligations. `provider_confirmed_model` was `null` on every reported live run; the request for ERA5 must not be described as provider confirmation. DE-003 is **Done** for the local non-commercial MVP only; SRC-001 and SRC-002 remain **Conditional**.
