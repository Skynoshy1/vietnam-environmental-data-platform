![Vietnam Environmental Data Platform Architecture](docs/assets/pipeline-architecture.png)

# Vietnam Environmental Data Platform

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![DuckDB 1.5.5](https://img.shields.io/badge/DuckDB-1.5.5-FFF000?logo=duckdb&logoColor=black)
![dbt-duckdb 1.11](https://img.shields.io/badge/dbt--duckdb-1.11-FF694B?logo=dbt&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-read--only-009688?logo=fastapi&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-dashboard-FF4B4B?logo=streamlit&logoColor=white)
![Pytest 139 passing](https://img.shields.io/badge/pytest-139%20passing-10B981?logo=pytest&logoColor=white)

An automated weather and urban-context data platform for **Hanoi, Da Nang, and Ho Chi Minh City**. It turns raw Open-Meteo hourly JSON and Geofabrik/OpenStreetMap Vietnam extracts into verified Silver Parquet tables and Gold DuckDB/dbt marts—served through a read-only FastAPI layer and a light-mode Streamlit dashboard. This is a **local non-commercial MVP** (not a hosted public third-party API); clone or pull and run locally.

*Daily 8:00 AM runs execute locally via Windows Task Scheduler → `scripts/run_pipeline.py`; GitHub Actions scheduled workflow stays `--dry-run`.*

---

## Quick Start (30-Second Setup)

> `data/` and `.env` are gitignored—local raw snapshots and generated databases stay on disk.

<details>
<summary><strong>Run Offline Tests (<code>pytest</code>)</strong></summary>

```powershell
pip install -r requirements.txt pytest duckdb pandas
python -m pytest -q
# 139 passed
```
</details>

<details>
<summary><strong>Run Local Pipeline (<code>run_pipeline.py</code>)</strong></summary>

```powershell
# Safe dry-run (default: zero writes, zero API calls)
python scripts/run_pipeline.py --dry-run

# Local execute (~7.55s: Silver Parquet + Gold dbt build PASS 25/25 + JSONL audit log)
python scripts/run_pipeline.py --execute
```
</details>

<details>
<summary><strong>Start Read-Only API (<code>FastAPI</code>)</strong></summary>

```powershell
pip install -r requirements-api.txt
uvicorn api.main:app --reload
# Swagger UI: http://127.0.0.1:8000/docs
```
Optional auth: set `ENV_PLATFORM_API_KEY` to enforce constant-time `X-API-Key` checks (`401` on mismatch).
</details>

<details>
<summary><strong>Open Dashboard (<code>Streamlit</code>)</strong></summary>

```powershell
pip install -r requirements-dashboard.txt
streamlit run dashboard/app.py
# Local URL: http://localhost:8501 (Overview, Urban Context, Data Quality, Pipeline Ops)
```
</details>

---

## Why This Platform Is Built This Way

### #1: Raw Sources Disagree on Format & Coordinates
- **Problem:** Open-Meteo ERA5 (`2,160` hourly records; 0 nulls/dups/gaps) and Geofabrik Vietnam OSM PBF (`51.9M` elements, `320.4 MB`, `7.39s` DuckDB `spatial`) use different schemas, resolutions, and city-center conventions.
- **Fix:** Raw manifests + SHA-256/MD5 checksums + `DQ-011` drift gate (`≤10 km PASS`, `≤20 km WARN`, `>20 km FAIL`). All 3 coordinate sets are preserved distinctly with zero snapping (**HCMC: `10.97 km` Req↔OSM vs. `4.50 km` Grid↔OSM**), and `requested_model` (`era5`) stays separate from `provider_confirmed_model` (`null`).

### #2: Reruns Create Duplicates & Bloat Storage
- **Problem:** Re-ingesting overlapping windows or appending raw JSON duplicates rows and wastes disk space.
- **Fix:** Hive-partitioned Silver Parquet (`36.3 KB`, ~70% smaller than ~`119.9 KB` raw JSON; small-file tradeoff documented vs. DuckDB's `≥100 MB/partition` guideline) + `48h` lookback watermark + idempotent upsert + `dbt-duckdb` `incremental_strategy='delete+insert'` (**`PASS 25/25`** in `0.86s–0.95s`).

### #3: One `.duckdb` File Shouldn't Be Shared Directly
- **Problem:** Handing a raw `.duckdb` file to downstream consumers risks lock contention and exposes internal tables.
- **Fix:** Read-only **FastAPI** service (`/v1/cities`, `/v1/weather/daily` capped at `500` rows, `/v1/ops/health`, optional constant-time `X-API-Key` → `401` on mismatch) + read-only light-mode **Streamlit** dashboard (`Overview`, `Urban Context`, `Data Quality`, `Pipeline Ops`).

### #4: Pipelines Fail Silently
- **Problem:** Unmonitored batch scripts hide timeouts, bad data, or stale watermarks until someone notices missing charts.
- **Fix:** Fail-fast `scripts/run_pipeline.py` with structured JSONL audit logs (`data/audit/pipeline_runs.jsonl`), daily `8:00 AM` Windows Task Scheduler (`VietnamEnvPipeline`), 4-scenario recovery guide in [`docs/runbook.md`](docs/runbook.md), GitHub Actions CI, and **139 offline `pytest` tests**.

---

## Reference & Governance

- [Project Backlog](docs/backlog.md)
- [Data Source Registry](docs/data-source-registry.md)
- [Sprint 0 Closeout](docs/sprint-0-closeout.md)
- [Sprint 1 Architecture & ADR](docs/sprint-1-architecture.md)
- [Operations Runbook](docs/runbook.md)
- [DE-004 Geofabrik Validation](docs/de-004-validation.md)
- [DE-005 Data Profiling](docs/de-005-profiling.md)
- [DE-007 Spatial & Temporal Join Proof](docs/de-007-integration-proof.md)

`SRC-001` (Open-Meteo, `CC BY 4.0`) and `SRC-002` (Geofabrik/OSM, `ODbL 1.0`) remain **Conditional** pending separate review before any public or commercial redistribution.

---

## Author

<a href="https://github.com/Skynoshy1">
  <img src="docs/assets/author.jpg" alt="Skynoshy1" width="84" style="border-radius: 50%;" />
</a>

**[Skynoshy1](https://github.com/Skynoshy1)** — Creator & Data Engineering Maintainer
