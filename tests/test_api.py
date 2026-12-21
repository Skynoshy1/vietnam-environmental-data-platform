"""Offline unit tests for FastAPI serving layer (DE-017)."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402


def _seed_temp_duckdb(db_path: Path) -> None:
    con = duckdb.connect(str(db_path))
    con.execute(
        """
        CREATE TABLE mart_city_environment_summary AS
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
            'WARN' AS dq011_status,
            4686 AS nearby_nodes_5km,
            19250 AS nearby_nodes_10km,
            'era5' AS requested_model,
            CAST(NULL AS VARCHAR) AS provider_confirmed_model;
        CREATE TABLE mart_city_weather_daily AS
        SELECT
            'LOC-001' AS location_id,
            'Hanoi' AS city,
            DATE '2025-01-01' AS weather_date,
            24 AS hourly_record_count,
            12.0 AS temp_min_c,
            22.0 AS temp_max_c,
            17.5 AS temp_avg_c,
            70.0 AS humidity_avg_pct,
            0.0 AS precipitation_sum_mm,
            7.0 AS wind_speed_avg_kmh,
            1017.0 AS pressure_avg_hpa,
            40.0 AS cloud_cover_avg_pct,
            140.0 AS shortwave_radiation_avg_wm2,
            'WARN' AS dq011_status,
            'era5' AS requested_model,
            CAST(NULL AS VARCHAR) AS provider_confirmed_model;
        """
    )
    con.close()


def test_cities_and_weather_endpoints(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "env_platform.duckdb"
    _seed_temp_duckdb(db_path)
    monkeypatch.setenv("ENV_PLATFORM_DB_PATH", str(db_path))
    monkeypatch.delenv("ENV_PLATFORM_API_KEY", raising=False)

    client = TestClient(app)
    r_cities = client.get("/v1/cities")
    assert r_cities.status_code == 200
    body = r_cities.json()
    assert body["count"] == 1
    assert body["cities"][0]["city"] == "Hanoi"
    assert body["cities"][0]["provider_confirmed_model"] is None

    r_weather = client.get("/v1/weather/daily?city=Hanoi&limit=10")
    assert r_weather.status_code == 200
    assert r_weather.json()["count"] == 1
    assert r_weather.json()["records"][0]["weather_date"] == "2025-01-01"

    # limit > 500 should fail validation (422)
    r_over = client.get("/v1/weather/daily?limit=501")
    assert r_over.status_code == 422


def test_api_key_enforced_when_configured(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "env_platform.duckdb"
    _seed_temp_duckdb(db_path)
    monkeypatch.setenv("ENV_PLATFORM_DB_PATH", str(db_path))
    monkeypatch.setenv("ENV_PLATFORM_API_KEY", "test-secret-key")

    client = TestClient(app)
    assert client.get("/v1/cities").status_code == 401
    assert client.get("/v1/cities", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/v1/cities", headers={"X-API-Key": "test-secret-key"}).status_code == 200


def test_missing_db_returns_503_and_ops_health_graceful(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ENV_PLATFORM_DB_PATH", str(tmp_path / "missing.duckdb"))
    monkeypatch.setenv("ENV_PLATFORM_WATERMARK_PATH", str(tmp_path / "wm.json"))
    monkeypatch.setenv("ENV_PLATFORM_RUN_LOG_PATH", str(tmp_path / "runs.jsonl"))
    monkeypatch.delenv("ENV_PLATFORM_API_KEY", raising=False)

    client = TestClient(app)
    assert client.get("/v1/cities").status_code == 503

    r_health = client.get("/v1/ops/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "NO_RUNS_LOGGED"
    assert r_health.json()["watermark_utc"] is None
    assert r_health.json()["auth_mode"] == "local_demo_open"
