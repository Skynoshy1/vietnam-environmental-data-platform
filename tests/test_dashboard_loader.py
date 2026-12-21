"""Offline unit tests for dashboard.data_loader (DE-015)."""

from __future__ import annotations

from pathlib import Path

import duckdb

from dashboard.data_loader import load_dashboard_data, load_pipeline_runs


def test_load_pipeline_runs_missing_file_returns_empty(tmp_path: Path) -> None:
    df = load_pipeline_runs(tmp_path / "missing.jsonl")
    assert df.empty


def test_load_pipeline_runs_skips_malformed_lines(tmp_path: Path) -> None:
    log_path = tmp_path / "pipeline_runs.jsonl"
    log_path.write_text(
        '{"run_id":"r1","mode":"execute","duration_seconds":2.5,"status":"SUCCESS"}\n'
        'not-valid-json\n'
        '{"run_id":"r2","mode":"execute","duration_seconds":1.2,"status":"FAILED","failed_step":"dbt_build"}\n',
        encoding="utf-8",
    )
    df = load_pipeline_runs(log_path)
    assert len(df) == 2
    assert list(df["run_id"]) == ["r1", "r2"]
    assert list(df["status"]) == ["SUCCESS", "FAILED"]


def test_load_dashboard_data_missing_db_returns_clear_error(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.duckdb"
    result = load_dashboard_data(db_path=missing, watermark_path=tmp_path / "wm.json")
    assert result["ok"] is False
    assert "python scripts/build_silver_parquet.py --execute" in result["error"]
    assert "dbt build --project-dir dbt_project --profiles-dir dbt_project" in result["error"]
    assert result["daily_weather"].empty


def test_load_dashboard_data_reads_temp_duckdb(tmp_path: Path) -> None:
    db_path = tmp_path / "env_platform.duckdb"
    wm_path = tmp_path / "weather_watermark.json"
    wm_path.write_text('{"watermark_utc": "2025-01-30T23:00:00+00:00"}', encoding="utf-8")

    con = duckdb.connect(str(db_path))
    con.execute(
        """
        CREATE TABLE mart_city_weather_daily AS
        SELECT
            'LOC-001' AS location_id,
            'Hanoi' AS city,
            DATE '2025-01-01' AS weather_date,
            24 AS hourly_record_count,
            17.5 AS temp_avg_c,
            70.0 AS humidity_avg_pct,
            0.0 AS precipitation_sum_mm,
            7.0 AS wind_speed_avg_kmh,
            1017.0 AS pressure_avg_hpa,
            140.0 AS shortwave_radiation_avg_wm2,
            'WARN' AS dq011_status,
            'era5' AS requested_model,
            CAST(NULL AS VARCHAR) AS provider_confirmed_model;
        CREATE TABLE stg_locations AS
        SELECT
            'LOC-001' AS location_id,
            'Hanoi' AS city,
            21.0285 AS req_lat,
            105.8542 AS req_lon,
            21.0 AS grid_lat,
            105.75 AS grid_lon,
            21.0283334 AS osm_lat,
            105.854041 AS osm_lon,
            11.27 AS distance_req_to_open_meteo_km,
            0.02 AS distance_req_to_osm_city_km,
            11.25 AS distance_open_meteo_to_osm_city_km,
            'WARN' AS dq011_status;
        CREATE TABLE mart_city_environment_summary AS
        SELECT
            loc.*,
            4686 AS nearby_nodes_5km,
            19250 AS nearby_nodes_10km,
            'era5' AS requested_model,
            CAST(NULL AS VARCHAR) AS provider_confirmed_model
        FROM stg_locations loc;
        """
    )
    con.close()

    result = load_dashboard_data(db_path=db_path, watermark_path=wm_path)
    assert result["ok"] is True
    assert result["watermark_utc"] == "2025-01-30T23:00:00+00:00"
    assert list(result["daily_weather"]["city"]) == ["Hanoi"]
    assert "nearby_nodes_5km" in result["city_summary"].columns
    assert "nearby_nodes_10km" in result["city_summary"].columns
    assert "req_lat" in result["locations"].columns
    assert "grid_lat" in result["locations"].columns
    assert "osm_lat" in result["locations"].columns
