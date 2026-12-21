"""Read-only FastAPI serving API (DE-017, local non-commercial MVP).

Connects read_only=True to data/gold/env_platform.duckdb (override with
ENV_PLATFORM_DB_PATH). Optional X-API-Key protection via ENV_PLATFORM_API_KEY:
- When set: enforces constant-time exact match (HTTP 401 on mismatch).
- When unset (local demo mode): allows read-only access without auth.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

import duckdb
from fastapi import Depends, FastAPI, Header, HTTPException, Query

DEFAULT_DB_PATH = Path("data/gold/env_platform.duckdb")
DEFAULT_WATERMARK_PATH = Path("data/silver/_state/weather_watermark.json")
DEFAULT_RUN_LOG_PATH = Path("data/audit/pipeline_runs.jsonl")

app = FastAPI(
    title="Vietnam Environmental Data Platform API",
    version="1.0.0",
    description=(
        "Read-only local MVP serving API for standardized weather and urban-context "
        "data (Hanoi, Da Nang, Ho Chi Minh City). Sources SRC-001 (Open-Meteo, CC BY 4.0) "
        "and SRC-002 (Geofabrik/OSM, ODbL 1.0) remain Conditional for public redistribution."
    ),
)


def _get_db_path() -> Path:
    return Path(os.getenv("ENV_PLATFORM_DB_PATH", str(DEFAULT_DB_PATH)))


def _get_watermark_path() -> Path:
    return Path(os.getenv("ENV_PLATFORM_WATERMARK_PATH", str(DEFAULT_WATERMARK_PATH)))


def _get_run_log_path() -> Path:
    return Path(os.getenv("ENV_PLATFORM_RUN_LOG_PATH", str(DEFAULT_RUN_LOG_PATH)))


def verify_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Optional constant-time X-API-Key guard controlled by ENV_PLATFORM_API_KEY."""
    expected = os.getenv("ENV_PLATFORM_API_KEY")
    if not expected:
        return  # Local demo mode: read-only access allowed when env var is unset
    if not x_api_key or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


def _connect_readonly() -> duckdb.DuckDBPyConnection:
    db_path = _get_db_path()
    if not db_path.exists():
        raise HTTPException(
            status_code=503,
            detail=(
                f"Gold database not found at '{db_path}'. "
                "Run: python scripts/run_pipeline.py --execute"
            ),
        )
    return duckdb.connect(database=str(db_path), read_only=True)


@app.get("/v1/cities", dependencies=[Depends(verify_api_key)])
def list_cities() -> dict[str, Any]:
    """Return city metadata, distinct coordinate sets, DQ-011 status, and OSM context."""
    con = _connect_readonly()
    try:
        rows = con.execute(
            """
            SELECT
                location_id,
                city,
                req_lat,
                req_lon,
                grid_lat,
                grid_lon,
                osm_lat,
                osm_lon,
                distance_req_to_open_meteo_km,
                distance_req_to_osm_city_km,
                distance_open_meteo_to_osm_city_km,
                dq011_status,
                nearby_nodes_5km,
                nearby_nodes_10km,
                requested_model,
                provider_confirmed_model
            FROM mart_city_environment_summary
            ORDER BY city
            """
        ).fetchall()
        cols = [d[0] for d in con.description]
    finally:
        con.close()

    items = [dict(zip(cols, r)) for r in rows]
    return {"count": len(items), "cities": items}


@app.get("/v1/weather/daily", dependencies=[Depends(verify_api_key)])
def get_daily_weather(
    city: str | None = Query(default=None, description="Optional city name filter"),
    start_date: str | None = Query(default=None, description="Optional start date YYYY-MM-DD"),
    end_date: str | None = Query(default=None, description="Optional end date YYYY-MM-DD"),
    limit: int = Query(default=100, ge=1, le=500, description="Max rows to return (1-500)"),
) -> dict[str, Any]:
    """Return cleaned daily weather rows with quality and model provenance labels."""
    clauses: list[str] = []
    params: list[Any] = []
    if city:
        clauses.append("LOWER(city) = LOWER(?)")
        params.append(city)
    if start_date:
        clauses.append("weather_date >= CAST(? AS DATE)")
        params.append(start_date)
    if end_date:
        clauses.append("weather_date <= CAST(? AS DATE)")
        params.append(end_date)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT
            location_id,
            city,
            CAST(weather_date AS VARCHAR) AS weather_date,
            hourly_record_count,
            temp_min_c,
            temp_max_c,
            temp_avg_c,
            humidity_avg_pct,
            precipitation_sum_mm,
            wind_speed_avg_kmh,
            pressure_avg_hpa,
            cloud_cover_avg_pct,
            shortwave_radiation_avg_wm2,
            dq011_status,
            requested_model,
            provider_confirmed_model
        FROM mart_city_weather_daily
        {where_sql}
        ORDER BY weather_date, city
        LIMIT ?
    """
    params.append(limit)

    con = _connect_readonly()
    try:
        rows = con.execute(sql, params).fetchall()
        cols = [d[0] for d in con.description]
    finally:
        con.close()

    items = [dict(zip(cols, r)) for r in rows]
    return {"count": len(items), "limit": limit, "records": items}


@app.get("/v1/ops/health", dependencies=[Depends(verify_api_key)])
def ops_health() -> dict[str, Any]:
    """Return latest logged batch pipeline run status and watermark."""
    wm_path = _get_watermark_path()
    watermark_utc: str | None = None
    if wm_path.exists():
        try:
            watermark_utc = json.loads(wm_path.read_text(encoding="utf-8")).get("watermark_utc")
        except (OSError, json.JSONDecodeError):
            watermark_utc = None

    log_path = _get_run_log_path()
    latest_run: dict[str, Any] | None = None
    if log_path.exists():
        try:
            for line in log_path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, dict):
                        latest_run = parsed
                except json.JSONDecodeError:
                    continue
        except OSError:
            latest_run = None

    auth_mode = "api_key" if os.getenv("ENV_PLATFORM_API_KEY") else "local_demo_open"
    return {
        "status": latest_run.get("status", "UNKNOWN") if latest_run else "NO_RUNS_LOGGED",
        "latest_run_duration_seconds": latest_run.get("duration_seconds") if latest_run else None,
        "latest_run_started_at_utc": latest_run.get("started_at_utc") if latest_run else None,
        "latest_failed_step": latest_run.get("failed_step") if latest_run else None,
        "watermark_utc": watermark_utc,
        "auth_mode": auth_mode,
    }
