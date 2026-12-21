# Vietnam Environmental & Geospatial Data Platform

An automated weather and urban-context data platform for **Hanoi, Da Nang, and Ho Chi Minh City** that transforms raw Open-Meteo hourly data and Geofabrik/OpenStreetMap Vietnam extracts into verified Silver Parquet tables and Gold DuckDB/dbt marts — serving an interactive **Streamlit dashboard** and a **read-only FastAPI service**. This is a **local non-commercial MVP** (not a hosted public third-party API); clone the repo and run locally.

![Vietnam Environmental Data Platform Architecture](docs/assets/pipeline-architecture.png)
*Bronze → Silver Parquet → Gold dbt-duckdb → FastAPI / Streamlit. Daily 8:00 AM scheduling runs locally via Windows Task Scheduler → `scripts/run_pipeline.py`; GitHub Actions scheduled workflow stays `--dry-run`.*

## Verified Highlights
- **Source Scale & Profiling:** **2,160** hourly Open-Meteo records (0 gaps, duplicates, nulls, or range anomalies; `era5` requested, `provider_confirmed_model: null`) and **51.9M** OSM elements (`320.4 MB` PBF) profiled in **7.39s** with DuckDB `spatial`.
- **Silver Parquet & Incremental Logic:** `36.3 KB` compressed weather Parquet (~70% smaller than ~`119.9 KB` raw JSON) with a **48h lookback watermark** and idempotent upsert on `(location_id, timestamp_utc)`.
- **Gold `dbt-duckdb` Layer:** staging views, incremental `delete+insert` daily weather mart, and city environment summary mart — **`PASS 25/25`** (`0` warnings/errors).
- **Local Orchestration:** single-command `scripts/run_pipeline.py --execute` (**`7.55s`**, JSONL audit log at `data/audit/pipeline_runs.jsonl`, daily `8:00 AM` Windows Task Scheduler).
- **Quality, Governance & CI:** **139 offline `pytest` tests**, `data/` and `.env` excluded from Git, all 3 coordinate sets preserved distinctly (no snapping), and `SRC-001` (`CC BY 4.0`) / `SRC-002` (`ODbL 1.0`) kept **`Conditional`**.

## Quick Start (Clone & Run Locally)

> Note: `data/` is gitignored. Provide local raw snapshots under `data/raw/` before running `--execute`.

```powershell
# 1. Offline tests
python -m pytest -q

# 2. Pipeline dry-run (default, zero writes / zero API calls) & local execute
python scripts/run_pipeline.py --dry-run
python scripts/run_pipeline.py --execute

# 3. Read-only FastAPI service -> http://127.0.0.1:8000/docs
pip install -r requirements-api.txt
uvicorn api.main:app --reload

# 4. Read-only Streamlit dashboard -> http://localhost:8501
pip install -r requirements-dashboard.txt
streamlit run dashboard/app.py
```

## Documentation
- [Project Backlog](docs/backlog.md)
- [Data Source Registry](docs/data-source-registry.md)
- [Sprint 0 Closeout (`DE-006`/`008`/`009`/`010`)](docs/sprint-0-closeout.md)
- [Sprint 1 Architecture & ADR](docs/sprint-1-architecture.md)
- [Operations Runbook (`DE-018`)](docs/runbook.md)

## Author

<a href="https://github.com/Skynoshy1">
  <img src="docs/assets/author.jpg" alt="Skynoshy1" width="96" style="border-radius: 50%;" />
</a>

**[Skynoshy1](https://github.com/Skynoshy1)** — Creator & Data Engineering Maintainer
