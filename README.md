# Vietnam Environmental & Geospatial Data Platform

## 1. Project Overview

The Vietnam Environmental & Geospatial Data Platform is an end-to-end data engineering project designed to collect, process, integrate, and deliver reliable environmental and geospatial data across Vietnam.

The platform aims to transform fragmented and heterogeneous data from multiple public sources into a centralized, standardized, and analysis-ready data environment.

The primary focus is on building reliable, maintainable, and scalable data pipelines rather than developing predictive models or complex analytical applications.

## 2. Problem Statement

Environmental and geospatial data in Vietnam are available from various independent sources. However, working with these datasets presents several challenges:

- Data is distributed across multiple platforms and providers.
- Data formats, measurement units, and coordinate reference systems are inconsistent.
- Different sources have different update frequencies.
- Data may contain missing, duplicated, outdated, or invalid records.
- Data integration and preparation require significant manual effort.
- Data quality, freshness, and provenance can be difficult to monitor.

This project aims to address these challenges by establishing a centralized data platform that provides reliable and reusable datasets for downstream analysis.

## 3. Project Objectives

- Collect real-world data from verified and authorized public sources.
- Design and implement both ETL and ELT pipelines.
- Preserve raw data and maintain data provenance.
- Standardize environmental and geospatial datasets.
- Integrate heterogeneous data through spatial and temporal relationships.
- Implement automated data quality validation.
- Support incremental processing, historical data management, and backfilling.
- Establish pipeline monitoring, error handling, and recovery mechanisms.
- Provide analysis-ready datasets for downstream users.
- Develop practical data engineering and operational skills.

## 4. Target Users

The platform is intended to support:

- Data Analysts
- Data Scientists
- Environmental Researchers
- Urban Planning Professionals
- Agricultural Researchers
- Renewable Energy Researchers

The initial use case focuses on environmental and geospatial analysis within Vietnam.

## 5. Project Scope

### In Scope

- Environmental and geospatial data within Vietnam.
- Data ingestion through official APIs and authorized bulk downloads.
- Historical and periodically updated datasets.
- Raw data preservation and metadata management.
- ETL and ELT pipeline development.
- Data cleaning, transformation, and standardization.
- Spatial and temporal data integration.
- Data Lake and Data Warehouse development.
- Data quality validation and monitoring.
- Workflow orchestration and automation.
- Incremental loading, backfilling, and failure recovery.
- Data documentation and governance.
- Data serving through SQL and supported export formats.

### Out of Scope

- Data collection outside Vietnam.
- Unauthorized web scraping.
- Private or confidential organizational data.
- AI-based weather forecasting.
- Natural disaster prediction and emergency warning systems.
- Advanced satellite image processing during the initial implementation.
- Complex business intelligence dashboards during the initial data engineering phase.
- Real-time streaming infrastructure without a justified requirement.
- Commercial production deployment during the initial development phase.

## 6. Data Sources

| Data Source               | Data Category               | Collection Method        | Status                                        |
| ------------------------- | --------------------------- | ------------------------ | --------------------------------------------- |
| Open-Meteo                | Weather and climate         | REST API                 | Primary source — technical validation pending |
| Geofabrik / OpenStreetMap | Geospatial data             | Bulk download            | Primary source — technical validation pending |
| WorldPop                  | Population distribution     | Bulk download            | Planned                                       |
| OpenAQ                    | Air quality                 | REST API                 | Conditional                                   |
| NASA FIRMS                | Satellite thermal anomalies | REST API / Bulk download | Conditional                                   |
| Copernicus                | Earth observation           | API / Bulk download      | Future extension                              |

All data sources must undergo licensing, accessibility, coverage, and technical validation before being integrated into the platform.

### Official Source Documentation

- [Open-Meteo](https://open-meteo.com/en/docs)
- [Geofabrik Vietnam](https://download.geofabrik.de/asia/vietnam/)
- [OpenStreetMap Licensing](https://www.openstreetmap.org/copyright)
- [WorldPop](https://www.worldpop.org/)
- [OpenAQ](https://docs.openaq.org/)
- [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/)
- [Copernicus Data Space](https://dataspace.copernicus.eu/)

## 7. Proposed System Architecture

The platform is designed around the following conceptual data flow:

**Data Sources → Data Ingestion → Raw Storage → ETL / ELT → Data Quality Validation → Data Warehouse → Data Serving**

The architecture consists of the following layers:

| Layer            | Responsibility                                        |
| ---------------- | ----------------------------------------------------- |
| Source Layer     | External environmental and geospatial data providers  |
| Ingestion Layer  | Data extraction, retries, and metadata collection     |
| Bronze Layer     | Raw data preservation and source traceability         |
| Silver Layer     | Cleaned, standardized, and validated datasets         |
| Gold Layer       | Integrated and analysis-ready datasets                |
| Serving Layer    | SQL queries, data exports, and downstream consumption |
| Operations Layer | Orchestration, monitoring, logging, and recovery      |

The final architecture will be validated during Sprint 0.

## 8. Proposed Technology Stack

| Component              | Technology                  |
| ---------------------- | --------------------------- |
| Programming Language   | Python                      |
| Query Language         | SQL                         |
| Database               | PostgreSQL                  |
| Geospatial Database    | PostGIS                     |
| Data Processing        | Pandas, GeoPandas           |
| Data Transformation    | dbt                         |
| Object Storage         | MinIO                       |
| Workflow Orchestration | Apache Airflow              |
| Data Testing           | Pytest, dbt Tests           |
| Monitoring             | Grafana                     |
| Containerization       | Docker                      |
| Version Control        | Git and GitHub              |
| CI/CD                  | GitHub Actions              |
| Data Visualization     | Power BI — future extension |

Technologies will be introduced progressively according to project requirements. The proposed stack is subject to technical validation and may change through documented architectural decisions.

## 9. Repository Structure

| Directory / File | Purpose                                        |
| ---------------- | ---------------------------------------------- |
| `docs/`          | Project documentation and technical decisions  |
| `src/`           | Data ingestion and processing source code      |
| `data/`          | Local datasets excluded from version control   |
| `tests/`         | Automated tests and data validation            |
| `scripts/`       | Development and operational scripts            |
| `configs/`       | Pipeline and system configuration              |
| `.env.example`   | Environment variable template                  |
| `.gitignore`     | Version control exclusion rules                |
| `README.md`      | Project overview and documentation entry point |

The repository structure will evolve as new components are introduced.

## 10. Development Roadmap

| Sprint   | Focus                                      | Status           |
| -------- | ------------------------------------------ | ---------------- |
| Sprint 0 | Project Planning & Data Discovery          | In Progress      |
| Sprint 1 | Data Ingestion                             | Planned          |
| Sprint 2 | ETL Pipeline                               | Planned          |
| Sprint 3 | ELT Pipeline                               | Planned          |
| Sprint 4 | Data Integration & Warehouse               | Planned          |
| Sprint 5 | Incremental Processing                     | Planned          |
| Sprint 6 | Orchestration & Automation                 | Planned          |
| Sprint 7 | Data Quality & Observability               | Planned          |
| Sprint 8 | Production Readiness & Incident Management | Planned          |
| Sprint 9 | Data Analytics                             | Future Extension |

Each sprint must satisfy its defined acceptance criteria before progressing to the next stage.

## 11. Engineering Principles

- Preserve original raw data.
- Never silently discard invalid records.
- Validate data quality independently of pipeline execution status.
- Maintain data lineage and source attribution.
- Design pipelines to support safe and repeatable execution.
- Protect credentials and sensitive configuration.
- Document transformation rules and architectural decisions.
- Introduce technologies only when justified by project requirements.
- Prioritize reliability, maintainability, and operational visibility.
- Control scope changes through documented review and approval.

## 12. Data Governance and Licensing

The project respects the terms of use, licensing requirements, and access limitations of all external data providers.

Raw datasets are not committed to the GitHub repository. Source attribution and licensing metadata must be maintained throughout the data lifecycle.

Public redistribution of processed datasets will require a review of applicable source licenses.

The source code license has not yet been finalized.

## 13. Project Documentation

The Project Baseline defines the official project objectives, requirements, scope, architecture, risks, and acceptance criteria.

- [Project Baseline v1.0](docs/project-baseline-v1.0.pdf)
- [Project Backlog](docs/backlog.md)

All implementation activities should align with the approved project baseline.

## 14. Current Project Status & Verified Results (Portfolio Overview)

**Sprint 0 (Planning & Discovery):** **Done** (local non-commercial MVP scope, `$0` cloud spend)
**Sprint 1 (Pipeline & Analytics Layer):** **Done** (local Bronze → Silver Parquet → Gold `dbt-duckdb` + CI templates)

```mermaid
flowchart LR
    A["Bronze: data/raw/<br/>Open-Meteo JSON + OSM PBF"] --> B["scripts/build_silver_parquet.py<br/>--dry-run default / --execute"]
    B --> C["Silver: data/silver/<br/>Parquet (year=2025) + watermark"]
    C --> D["dbt-duckdb<br/>staging views + delete+insert marts"]
    D --> E["Gold: data/gold/<br/>env_platform.duckdb"]
```

### Tech Stack (MVP Verified)
- **Language & Testing:** Python `3.13.0`, `pytest` (offline suite)
- **Data Engine:** DuckDB `1.5.5` + `spatial` (`ST_ReadOSM()`)
- **Transformations:** `dbt-core` `1.12.4` + `dbt-duckdb` `1.11.0`
- **Orchestration / CI:** GitHub Actions (`ci.yml` offline checks + `scheduled-incremental.yml` dry-run template)

### Live vs Local vs Template Distinction
- **Sprint 0 live-verified snapshots:** 3 Vietnam cities (`LOC-001` Hanoi, `LOC-002` Da Nang, `LOC-003` HCMC), `2025-01-01` to `2025-01-30` — **2,160 / 2,160** hourly records, **0 gaps, 0 duplicates, 0 nulls, 0 range anomalies** (`provider_confirmed_model: null`, `era5` requested); Geofabrik PBF `335,960,322` bytes (**51,935,894** elements) profiled in **7.39s**.
- **Sprint 1 local executions:** Silver Parquet written under `data/silver/` (gitignored) with `48h` lookback watermark helper; `dbt-duckdb` builds `mart_city_weather_daily` (`delete+insert`) and `mart_city_environment_summary` under `data/gold/env_platform.duckdb`.
- **Dry-run & CI templates:** `.github/workflows/ci.yml` runs offline syntax/tests/diff checks; `.github/workflows/scheduled-incremental.yml` runs strictly offline dry-run verification (no live API calls or secrets).

### Run the Dashboard (Local Read-Only MVP)
```bash
pip install -r requirements-dashboard.txt
streamlit run dashboard/app.py
```
Reads `data/gold/env_platform.duckdb` in `read_only=True` mode (override with `ENV_PLATFORM_DB_PATH`).

### Automated Local Pipeline (`DE-016`)
```bash
# Safe dry-run plan (default, zero writes / zero API calls)
python scripts/run_pipeline.py --dry-run

# Local execute (builds Silver Parquet + Gold dbt + appends data/audit/pipeline_runs.jsonl)
python scripts/run_pipeline.py --execute
```
Windows Task Scheduler example (weekly local run; live scheduled fetches stay local so `data/` and `Conditional` sources are never pushed to GitHub):
```powershell
schtasks /Create /SC WEEKLY /D MON /ST 08:00 /TN "VietnamEnvPipeline" /TR "python C:\path\to\repo\scripts\run_pipeline.py --execute"
```

### Key Documents
- [Sprint 1 Architecture & ADR](docs/sprint-1-architecture.md)
- [Sprint 0 Closeout (`DE-006`/`008`/`009`/`010`)](docs/sprint-0-closeout.md)
- [DE-005 Data Profiling](docs/de-005-profiling.md)
- [DE-007 Spatial & Temporal Join Proof](docs/de-007-integration-proof.md)
- [DE-004 Geofabrik Validation](docs/de-004-validation.md)

`SRC-001` (CC BY 4.0) and `SRC-002` (ODbL 1.0) remain **Conditional** pending separate release-time review before any public redistribution of combined derivatives.

## 15. Future Development

Once the core data platform is operational, its standardized datasets may support:

- Historical climate trend analysis.
- Urban environmental analysis.
- Air quality analysis.
- Population and environmental exposure analysis.
- Renewable energy potential analysis.
- Interactive analytical dashboards.

These extensions will be considered after the core data engineering requirements have been satisfied.

---

**Project Type:** Personal Data Engineering Portfolio Project

**Geographical Scope:** Vietnam

**Project Status:** In Development

**Development Approach:** Start Small, Design for Scale.
