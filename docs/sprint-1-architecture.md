# Sprint 1 Architecture — Pipeline & Analytics Layer (Local MVP)

## Environment Verified
| Component | Version |
|---|---|
| Python | `3.13.0` |
| DuckDB | `1.5.5` |
| `dbt-core` | `1.12.4` |
| `dbt-duckdb` | `1.11.0` |

## 1. End-to-End Local Flow

```text
Bronze (data/raw/, gitignored, immutable)
  ├─ Open-Meteo JSON + manifests + active_pointers (SRC-001, Conditional)
  └─ Geofabrik Vietnam OSM PBF + de005_de007_summary.json (SRC-002, Conditional)
        │
        ▼  scripts/build_silver_parquet.py (--dry-run default / --execute)
Silver (data/silver/, gitignored, Parquet)
  ├─ weather_hourly/year=2025/data.parquet   (2,160 rows, coarse Hive partition)
  ├─ locations.parquet                       (3 rows, distinct req/grid/osm coords)
  ├─ osm_city_features.parquet               (3 rows, ≤5km / ≤10km nearby nodes)
  └─ _state/weather_watermark.json           (watermark + 48h lookback window)
        │
        ▼  dbt build --project-dir dbt_project --profiles-dir dbt_project
Gold (data/gold/env_platform.duckdb, gitignored)
  ├─ stg_weather_hourly (view)
  ├─ stg_locations (view)
  ├─ stg_osm_city_features (view)
  ├─ mart_city_weather_daily (incremental, delete+insert, 2-day/48h lookback)
  └─ mart_city_environment_summary (table, weather + OSM context join)
```

### Incremental Watermark & Idempotency
- **Helper module:** `src/processing/incremental.py`
- **Unique key:** `(location_id, timestamp_utc)` in Silver, `(location_id, weather_date)` in Gold daily mart.
- **Lookback window:** default `48h` (`lookback_days: 2` in dbt) so late-arriving or revised observations inside the window cleanly overwrite prior values without creating duplicate rows on rerun.
- **Coordinate & model integrity:** `req_lat/lon`, `grid_lat/lon`, and `osm_lat/lon` are stored distinctly (no snapping/overwriting); `requested_model` (`era5`) is kept separate from `provider_confirmed_model` (`null`).

### Small-File Partitioning Tradeoff
- Silver weather data uses a single coarse Hive partition (`year=2025/data.parquet`) strictly to demonstrate partitioning conventions.
- With ~`1.37 MB/yr` of raw JSON across 3 cities, this is **far below** DuckDB's recommended `>=100 MB/partition` guideline. Over-partitioning (e.g., by `location_id/year/month/day`) would hurt scan performance with unnecessary metadata overhead.

## 2. Architecture Decision Record (ADR)

| Decision | Chosen Option | Alternatives Skipped | Rationale & Caveats |
|---|---|---|---|
| Local OLAP engine | **DuckDB** (`1.5.5`) | PostGIS server, Apache Spark | `$0` local MVP, zero server/cluster overhead; profiled 51.9M OSM elements + 3-city join in `7.39s`. |
| Silver storage format | **Parquet** (coarse `year=` Hive path) | CSV/JSON, Delta/Iceberg | Columnar compression, native DuckDB/dbt support, zero catalog server overhead. Acknowledge small-file tradeoff vs DuckDB's `>=100 MB/partition` guidance. |
| Transformation layer | **`dbt-duckdb`** (`1.11.0`) | Raw ad-hoc Python SQL scripts | Built-in lineage, Jinja incremental logic, and declarative `schema.yml` data tests (`not_null`, `unique`, `accepted_values`). |
| Incremental strategy | **`delete+insert`** (2-day lookback) | `append`, `merge` | Universal safe rerun strategy (no duplicates unlike `append`; avoids `merge` target-key matching overhead). Note: `delete+insert` only reclaims DuckDB disk space after `CHECKPOINT`. |
| CI & scheduling template | **GitHub Actions** (`ci.yml` + dry-run `cron`) | Airflow / Prefect | Zero Docker/scheduler overhead for a portfolio MVP. **Free-tier limits:** scheduled workflows auto-disable after 60 days of inactivity on public repos, and `schedule` (`cron`) does not run on free private repos (manual `workflow_dispatch` still works). |

## 3. Source & Licensing Gate
`SRC-001` (Open-Meteo, CC BY 4.0) and `SRC-002` (Geofabrik / OSM, ODbL 1.0) remain **Conditional**. No public redistribution of combined derivatives is approved without a separate release-time legal review.
