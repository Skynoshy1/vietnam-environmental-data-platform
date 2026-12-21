# Project Backlog

**Project:** Vietnam Environmental & Geospatial Data Platform
**Version:** 1.0
**Current Sprint:** Sprint 0
**Project Owner:** Data Engineer
**Reference:** [Project Baseline v1.0](project-baseline-v1.0.pdf)

---

## 1. Backlog Management Rules

- Every task must have a unique identifier.
- Every task must align with the approved project scope.
- Tasks must have clearly defined deliverables and acceptance criteria.
- A task cannot be marked as Done without verification.
- Blockers and technical decisions must be documented.
- Scope changes must be reviewed before implementation.
- The next sprint cannot begin until the current sprint has passed its acceptance review.

## 2. Task Status Definitions

| Status      | Description                                           |
| ----------- | ----------------------------------------------------- |
| To Do       | Task has not started                                  |
| In Progress | Task is currently being implemented                   |
| In Review   | Implementation is complete and awaiting verification  |
| Blocked     | Task cannot proceed due to an unresolved dependency   |
| Done        | All acceptance criteria have been satisfied           |
| Deferred    | Task has been postponed with documented justification |

## 3. Priority Definitions

| Priority       | Description                                |
| -------------- | ------------------------------------------ |
| P0 — Critical | Required to proceed with the project       |
| P1 — High     | Essential to the current sprint            |
| P2 — Medium   | Important but not immediately blocking     |
| P3 — Low      | Optional improvement or future enhancement |

## 4. Sprint Roadmap

| Sprint   | Objective                                  | Status           |
| -------- | ------------------------------------------ | ---------------- |
| Sprint 0 | Project Planning & Data Discovery          | Done (local MVP) |
| Sprint 1 | Pipeline & Analytics Layer (Parquet/dbt)   | Done (local MVP) |
| Sprint 2 | ETL Pipeline                               | Planned          |
| Sprint 3 | ELT Pipeline                               | Planned          |
| Sprint 4 | Data Integration & Warehouse               | Planned          |
| Sprint 5 | Incremental Processing                     | Planned          |
| Sprint 6 | Orchestration & Automation                 | Planned          |
| Sprint 7 | Data Quality & Observability               | Planned          |
| Sprint 8 | Production Readiness & Incident Management | Planned          |
| Sprint 9 | Data Analytics                             | Future Extension |

---

## 5. Sprint 0 — Project Planning & Data Discovery

### Sprint Goal

Establish the project foundation, verify data source feasibility, understand real-world data structures, and define technical and data quality requirements before developing production data pipelines.

**Estimated Duration:** 3–5 working days

### Sprint Backlog

| Task ID | Task Name                                 | Priority | Status      |
| ------- | ----------------------------------------- | -------- | ----------- |
| DE-001  | Project Initialization                    | P0       | Done        |
| DE-002  | Data Source Registry                      | P0       | Done        |
| DE-003  | Open-Meteo API Validation                 | P0       | Done        |
| DE-004  | Geofabrik Data Validation                 | P0       | Done        |
| DE-005  | Data Profiling                            | P1       | Done        |
| DE-006  | Data Collection Scope & Frequency         | P1       | Done        |
| DE-007  | Spatial & Temporal Integration Validation | P1       | Done        |
| DE-008  | Resource & Cost Assessment                | P1       | Done        |
| DE-009  | Data Contracts & Architecture             | P0       | Done        |
| DE-010  | Sprint 0 Technical Review                 | P0       | Done        |

---

## 6. Detailed Task Specifications

### DE-001 — Project Initialization

**Objective:** Establish a structured and version-controlled project workspace.

**Deliverables:**

- GitHub repository.
- Initial repository structure.
- Project README.
- Project Baseline.
- Project Backlog.
- Git exclusion rules.

**Acceptance Criteria:**

- [X] GitHub repository created.
- [X] Repository cloned successfully.
- [X] Initial directory structure established.
- [X] Project Baseline stored in the documentation directory.
- [X] README contains the project overview and scope.
- [X] Project Backlog created and reviewed against the Project Baseline and README.
- [X] Local datasets and secrets excluded through `.gitignore`.
- [X] Initial commit pushed successfully.
- [X] Latest documentation changes committed and pushed.

**Status:** Done

### DE-002 — Data Source Registry

**Objective:** Establish a centralized registry of authorized data sources.

**Deliverable:** `docs/data-source-registry.md`

**Acceptance Criteria:**

- [X] Identify the two primary sources in scope (Open-Meteo and Geofabrik / OpenStreetMap); proposed sources outside DE-002 remain in backlog.
- [X] Document official source URLs and endpoints/download locations.
- [X] Document documented data formats and available dataset types.
- [X] Review and distinguish data licenses, API/download service terms, redistribution duties, and commercial-use permissions; source-specific derivative use remains pending legal review.
- [X] Document published access requirements, plan/rate limits, and known cost conditions.
- [X] Document documented geographic and historical coverage and limitations.
- [X] Record documented update cadence/latency and distinguish it from observed performance.
- [X] Classify both sources as Conditional with explicit rationale and advancement conditions.
- [X] Document unresolved licensing, technical, quality, and operational questions.
- [ ] Technically validate API connectivity, sample responses, file download/readability, and checksums (DE-003 / DE-004).
- [ ] Obtain use-case-specific license review for public distribution of combined derivatives.

**Status:** Done

### DE-003 — Open-Meteo API Validation

**Objective:** Verify that real weather data can be successfully retrieved.

**Deliverables:**

- API validation script.
- Raw JSON sample.
- API validation report.

**Acceptance Criteria:**

- [X] Successfully connect to the official API (verified by the accepted LOC-001 smoke and monthly-pilot runs).
- [X] Retrieve sample weather data for the three selected Vietnamese locations (user-reported 3/3 accepted multi-location run).
- [X] Retrieve sample historical weather data (LOC-001 January 2025 monthly pilot).
- [X] Preserve the original API response in local ignored storage; raw data is not committed.
- [X] Record request parameters and extraction timestamps (populated in all reported multi-location manifests).
- [X] Verify response structure, units, and timezone information (monthly-pilot quality PASS; request timezone UTC).
- [X] Test basic timeout and error handling with the offline regression suite; provider-side failure behavior beyond the reported requests remains unverified.
- [X] Document API limits, free non-commercial terms, CC BY 4.0 duties, and the remaining public redistribution review.

**Implementation Notes (Parts 1–3):** DE-003 is closed for the local non-commercial MVP scope. The user-reported live `multi_location_test` for 2025-01-01 through 2025-01-30 had Completion Gate `ACCEPTED`, 3/3 partitions `COMPLETED`, 2,160/2,160 logical records, and zero missing, unexpected, duplicate, malformed or blocking incidents. LOC-001/Hanoi: 11.27 km DQ-011 WARNING, batch `1eeca5ad-2cc4-4dda-9d66-9d3989af061d`, raw SHA-256 `a86c6adbd5598d20490dcf3be89ee0e098ba549c064d89088e7e783b10644dc7`; LOC-002/Da Nang: 7.92 km PASS, batch `332f6246-02d8-4742-9b4b-e9bd7afe657e`, raw SHA-256 `9397bc92afed0998e39d2c4314caadea650fb0bf281535d92b98d7a8d9fd5555`; LOC-003/Ho Chi Minh City: 15.45 km WARNING, batch `2b08325d-8733-4630-ae4c-d2969efb5c39`, raw SHA-256 `7f87afd6b55e93197b66f688d7bae5c01facd2d2f6754c7fb639db62718abb23`. Each reported 720/720 timestamps, zero nulls across eight variables, one attempt/no retries, HTTP 200, and `data_quality_status=PASS`; requested model `era5`, provider-confirmed model `null`; CC-BY-4.0; UTC requested and GMT returned. Extraction timestamps and request parameters were populated. DQ-011 uses Haversine R=6371.0088 km: <=10 km PASS, >10 and <=20 km WARNING/accepted, >20 km FAIL/block activation. Official Free/Open-Access limits and service/data terms are documented in the source registry. Reported rate-limit headers imply about 5.14 units across these three requests; a 36-partition estimate is about 61.71 units and 1.37 MB, but this remains a planning estimate. Retry traffic and other applications sharing the IP add usage. Raw response files remain local and out of Git. `provider_confirmed_model` was null on all live runs and ERA5 must not be described as provider-confirmed. DE-003 is Done for local non-commercial MVP; SRC-001 and SRC-002 remain Conditional. Any public release, especially a combined weather/OSM derivative, requires a separate release-time license review.

**Status:** Done (local non-commercial MVP scope; no production or public redistribution approval implied)

### DE-004 — Geofabrik Data Validation

**Objective:** Verify the accessibility and integrity of Vietnamese geospatial datasets.

**Deliverables:**

- Raw geospatial data sample.
- File integrity validation results.
- Geospatial source validation report.

**Acceptance Criteria:**

- [X] Identify a suitable Vietnam dataset (regional Vietnam OSM PBF snapshot).
- [X] Download the selected dataset from the official source (user-run; raw file remains local and Git-ignored).
- [X] Record file metadata and source URL in `docs/de-004-validation.md`.
- [X] Verify file integrity using the published MD5 sidecar; independently record local SHA-256.
- [X] Confirm that the dataset can be opened and inspected through read-only DuckDB `spatial` / `ST_ReadOSM()`.
- [X] Record OSM element categories and node-coordinate extent; detailed per-layer geometry/CRS profiling is carried to DE-005/DE-007.
- [X] Inspect sample geographical attributes and UTF-8 name decoding (`place=city`).
- [X] Document data coverage and limitations, including the distinction between the OSM city-center node and configured Open-Meteo point.

**Status:** Done (local non-commercial MVP snapshot access, checksum, and readability validation; raw sample remains local; no public redistribution approval implied)

### DE-005 — Data Profiling

**Objective:** Understand the structure, characteristics, and quality of real-world source data.

**Deliverable:** `docs/data-profiling-report.md`

**Acceptance Criteria:**

- [ ] Identify dataset schemas and data types.
- [ ] Calculate record counts.
- [ ] Identify missing and invalid values.
- [ ] Identify potential duplicate records.
- [ ] Inspect numerical ranges and distributions.
- [ ] Identify measurement units.
- [ ] Identify candidate primary and natural keys.
- [ ] Identify timestamp and geographical inconsistencies.
- [ ] Document potential data quality issues.

**Status:** To Do

### DE-006 — Data Collection Scope & Frequency

**Objective:** Define a manageable and justified data collection strategy.

**Deliverable:** `docs/data-collection-plan.md`

**Acceptance Criteria:**

- [ ] Confirm initial geographical coverage.
- [ ] Define weather sampling locations.
- [ ] Select required weather variables.
- [ ] Select required geospatial features.
- [ ] Define the initial historical data period.
- [ ] Define collection and synchronization frequencies.
- [ ] Estimate expected data volume.
- [ ] Verify compliance with source rate limits.
- [ ] Justify collection decisions based on project requirements.

**Status:** To Do

### DE-007 — Spatial & Temporal Integration Validation

**Objective:** Verify that environmental and geospatial datasets can be meaningfully integrated.

**Deliverables:**

- Integration proof of concept.
- Spatial and temporal validation report.

**Acceptance Criteria:**

- [ ] Identify spatial integration keys.
- [ ] Identify temporal integration keys.
- [ ] Define dataset grain.
- [ ] Validate coordinate reference systems.
- [ ] Define timezone normalization rules.
- [ ] Perform a sample spatial join.
- [ ] Inspect unmatched and ambiguous records.
- [ ] Check for unintended record duplication.
- [ ] Document integration limitations.

**Status:** To Do

### DE-008 — Resource & Cost Assessment

**Objective:** Evaluate the resources required to develop and operate the initial platform.

**Deliverable:** `docs/resource-assessment.md`

**Acceptance Criteria:**

- [ ] Document available development hardware.
- [ ] Estimate raw data storage requirements.
- [ ] Estimate processed data storage requirements.
- [ ] Measure sample processing time.
- [ ] Measure approximate CPU and memory consumption.
- [ ] Assess local database requirements.
- [ ] Estimate data source and infrastructure costs.
- [ ] Identify potential resource bottlenecks.

**Status:** To Do

### DE-009 — Data Contracts & Architecture

**Objective:** Establish agreed technical and data quality standards before pipeline implementation.

**Deliverables:**

- Data contracts.
- Data dictionary.
- Initial architecture diagram.
- Data quality specification.

**Acceptance Criteria:**

- [ ] Define expected source and target schemas.
- [ ] Define required and optional fields.
- [ ] Define measurement unit standards.
- [ ] Define timestamp and coordinate standards.
- [ ] Define uniqueness and completeness requirements.
- [ ] Define invalid record handling rules.
- [ ] Define raw data preservation requirements.
- [ ] Define data lineage and metadata requirements.
- [ ] Identify ETL and ELT responsibilities.
- [ ] Review and approve the initial architecture.

**Status:** To Do

### DE-010 — Sprint 0 Technical Review

**Objective:** Confirm that the project is technically ready to enter the implementation phase.

**Deliverable:** `docs/sprint-0-review.md`

**Acceptance Criteria:**

- [ ] Review all Sprint 0 deliverables.
- [ ] Verify acceptance criteria for each completed task.
- [ ] Confirm accessibility of primary data sources.
- [ ] Confirm licensing and usage requirements.
- [ ] Review identified risks and blockers.
- [ ] Review project scope and technical decisions.
- [ ] Resolve critical outstanding issues.
- [ ] Confirm Sprint 1 readiness.
- [ ] Approve the Sprint 0 completion decision.

**Status:** To Do

---

## 7. Future Sprint Backlog

Detailed tasks will be defined during the planning stage of each sprint.

| Sprint   | Planned Deliverables                                                            |
| -------- | ------------------------------------------------------------------------------- |
| Sprint 1 | Source connectors, raw storage, ingestion metadata, integrity checks            |
| Sprint 2 | ETL pipeline, transformation rules, quarantine mechanism                        |
| Sprint 3 | ELT pipeline, raw database, dbt models, SQL transformations                     |
| Sprint 4 | Integrated warehouse, fact tables, dimension tables, data marts                 |
| Sprint 5 | Incremental loading, idempotency, backfill, data versioning                     |
| Sprint 6 | Airflow workflows, scheduling, dependencies, retry policies                     |
| Sprint 7 | Data quality tests, monitoring dashboards, alerts, observability                |
| Sprint 8 | Incident simulations, recovery procedures, deployment, performance optimization |
| Sprint 9 | Exploratory analysis, analytical metrics, visualizations, business intelligence |

---

## 8. Risk and Blocker Log

| ID     | Description                                                   | Related Task | Status | Resolution                               |
| ------ | ------------------------------------------------------------- | ------------ | ------ | ---------------------------------------- |
| BL-001 | DE-003 local non-commercial MVP validation and documented quota estimate | DE-003       | Resolved | Three-location live run accepted and official Free/Open-Access limits compared with the planned workload; public redistribution and combined CC BY 4.0/ODbL review remain tracked under SRC-001/SRC-002 |
| BL-002 | Geofabrik Vietnam PBF access, checksum and basic readability | DE-004       | Resolved | User-run MD5 matched the official sidecar; local SHA-256 and read-only DuckDB `ST_ReadOSM()` validation are recorded in `docs/de-004-validation.md`; detailed layer profiling continues in DE-005/DE-007 |
| BL-003 | Final data collection scope has not been approved             | DE-006       | Open   | Review profiling and resource assessment |
| BL-004 | Spatial and temporal integration feasibility remains untested | DE-007       | Open   | Perform integration proof of concept     |

## 9. Technical Decision Log

| ID      | Decision                                                     | Status   |
| ------- | ------------------------------------------------------------ | -------- |
| ADR-001 | Limit project geographical scope to Vietnam                  | Approved |
| ADR-002 | Prioritize Data Engineering before Data Analytics            | Approved |
| ADR-003 | Preserve original raw data                                   | Approved |
| ADR-004 | Select Open-Meteo and Geofabrik as initial candidate sources | Proposed |
| ADR-005 | Use PostgreSQL and PostGIS as the initial database stack     | Proposed |
| ADR-006 | Begin with local development before cloud deployment         | Proposed |

## 10. Definition of Done

A task is considered Done only when:

- [ ] All required deliverables have been produced.
- [ ] All mandatory acceptance criteria have been satisfied.
- [ ] Implementation results have been independently verified.
- [ ] Relevant tests have passed.
- [ ] Documentation has been updated.
- [ ] Known limitations have been recorded.
- [ ] No unresolved critical blocker remains.
- [ ] Relevant changes have been committed to version control.
- [ ] The task has passed technical review.

## 11. Change Log

| Version | Description                                              |
| ------- | -------------------------------------------------------- |
| 1.0     | Initial project backlog and Sprint 0 task specifications |
| 1.1     | Record DE-003 smoke/monthly evidence and guarded multi-location offline implementation |
| 1.2     | Close DE-003 for local non-commercial MVP; record official limits and remaining redistribution conditions |
| 1.3     | Close DE-004 local PBF checksum/readability validation; retain SRC-002 as Conditional |
| 1.4     | Close DE-005 and DE-007 for local MVP scope (`docs/de-005-profiling.md`, `docs/de-007-integration-proof.md`); retain SRC-001/SRC-002 as Conditional |
| 1.5     | Close Sprint 0 (DE-006, DE-008, DE-009, DE-010) for local non-commercial MVP scope (`docs/sprint-0-closeout.md`); retain SRC-001/SRC-002 as Conditional |
| 1.6     | Sprint 1 local MVP (`DE-011` Silver Parquet + watermark/upsert, `DE-012` dbt-duckdb staging/incremental marts, `DE-013` GitHub Actions CI + dry-run cron, `DE-014` ADR/README refresh); retain SRC-001/SRC-002 as Conditional |

---

### Sprint 1 Tasks (Local Non-Commercial MVP)

| Task ID | Task Name | Status |
|---|---|---|
| `DE-011` | Silver Parquet + watermark/48h lookback upsert helper (`scripts/build_silver_parquet.py`, `src/processing/incremental.py`) | Done |
| `DE-012` | `dbt-duckdb` staging & incremental marts (`dbt_project/`, `delete+insert`, `schema.yml` tests) | Done |
| `DE-013` | GitHub Actions CI & scheduled `--dry-run` workflow template (`.github/workflows/`) | Done |
| `DE-014` | Sprint 1 architecture ADR & README refresh (`docs/sprint-1-architecture.md`, `README.md`) | Done |
| `DE-015` | Read-only Streamlit monitoring dashboard (`dashboard/data_loader.py`, `dashboard/app.py`, `tests/test_dashboard_loader.py`) | Done |
| `DE-016` | Single-command local pipeline orchestrator & JSONL run log (`scripts/run_pipeline.py`, `tests/test_run_pipeline.py`) | Done |
| `DE-017` | Read-only FastAPI serving API (`api/main.py`, `requirements-api.txt`, `tests/test_api.py`) | Done |
| `DE-018` | Operations runbook (`docs/runbook.md`) | Done |
| `DE-019` | Product positioning & API launch docs (`README.md`, `docs/backlog.md`) | Done |

---

**Current Sprint:** Sprint 1 (Done — local non-commercial MVP scope)

**Next Phase:** Sprint 2 — Extended Backfill / Analytics & Portfolio Polish
