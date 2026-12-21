"""Read-only DuckDB data loader for the Streamlit monitoring dashboard (DE-015)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

DEFAULT_DB_PATH = Path("data/gold/env_platform.duckdb")
DEFAULT_WATERMARK_PATH = Path("data/silver/_state/weather_watermark.json")
DEFAULT_RUN_LOG_PATH = Path("data/audit/pipeline_runs.jsonl")
DEFAULT_DATA_DIR = Path("data")

MISSING_DB_MESSAGE = (
    "Gold DuckDB database not found at '{db_path}'.\n\n"
    "Build the local Silver and Gold layers first:\n"
    "```bash\n"
    "python scripts/build_silver_parquet.py --execute\n"
    "dbt build --project-dir dbt_project --profiles-dir dbt_project\n"
    "```"
)


def resolve_db_path(db_path: Path | str | None = None) -> Path:
    """Resolve database path from argument, ENV_PLATFORM_DB_PATH, or default."""
    if db_path is not None:
        return Path(db_path)
    env_val = os.getenv("ENV_PLATFORM_DB_PATH")
    if env_val:
        return Path(env_val)
    return DEFAULT_DB_PATH


def load_watermark(watermark_path: Path | str = DEFAULT_WATERMARK_PATH) -> str | None:
    """Return latest watermark_utc string if state file exists, else None."""
    path = Path(watermark_path)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload.get("watermark_utc")
    except (OSError, json.JSONDecodeError):
        return None


def load_pipeline_runs(jsonl_path: Path | str = DEFAULT_RUN_LOG_PATH) -> pd.DataFrame:
    """Safely read pipeline_runs.jsonl line-by-line, skipping malformed lines."""
    path = Path(jsonl_path)
    if not path.exists():
        return pd.DataFrame()
    records: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                records.append(parsed)
    except OSError:
        return pd.DataFrame()
    if not records:
        return pd.DataFrame()
    return pd.DataFrame(records)


def load_storage_metrics(data_dir: Path | str = DEFAULT_DATA_DIR) -> dict[str, int | float | None]:
    """Compare on-disk Bronze weather JSON size vs Silver Parquet size when present."""
    base = Path(data_dir)
    bronze_dir = base / "raw" / "open_meteo" / "historical"
    silver_file = base / "silver" / "weather_hourly" / "year=2025" / "data.parquet"

    bronze_bytes: int | None = None
    if bronze_dir.exists():
        json_files = list(bronze_dir.rglob("response.json"))
        if json_files:
            bronze_bytes = sum(f.stat().st_size for f in json_files)

    silver_bytes: int | None = silver_file.stat().st_size if silver_file.exists() else None
    savings_pct: float | None = None
    if bronze_bytes and silver_bytes is not None and bronze_bytes > 0:
        savings_pct = round((1.0 - silver_bytes / bronze_bytes) * 100.0, 1)

    return {
        "bronze_bytes": bronze_bytes,
        "silver_bytes": silver_bytes,
        "savings_pct": savings_pct,
    }


def load_dashboard_data(
    db_path: Path | str | None = None,
    watermark_path: Path | str = DEFAULT_WATERMARK_PATH,
) -> dict[str, Any]:
    """Load dbt Gold/Silver models read-only from DuckDB.

    Returns a dictionary containing:
      - ``ok`` (bool)
      - ``error`` (str | None)
      - ``db_path`` (str)
      - ``daily_weather`` (pd.DataFrame)
      - ``city_summary`` (pd.DataFrame)
      - ``locations`` (pd.DataFrame)
      - ``watermark_utc`` (str | None)
    """
    resolved = resolve_db_path(db_path)
    if not resolved.exists():
        return {
            "ok": False,
            "error": MISSING_DB_MESSAGE.format(db_path=resolved),
            "db_path": str(resolved),
            "daily_weather": pd.DataFrame(),
            "city_summary": pd.DataFrame(),
            "locations": pd.DataFrame(),
            "watermark_utc": load_watermark(watermark_path),
        }

    con = duckdb.connect(database=str(resolved), read_only=True)
    try:
        daily_weather = con.execute(
            "SELECT * FROM mart_city_weather_daily ORDER BY weather_date, location_id"
        ).fetchdf()
        city_summary = con.execute(
            "SELECT * FROM mart_city_environment_summary ORDER BY location_id"
        ).fetchdf()
        locations = con.execute(
            "SELECT * FROM stg_locations ORDER BY location_id"
        ).fetchdf()
    finally:
        con.close()

    return {
        "ok": True,
        "error": None,
        "db_path": str(resolved),
        "daily_weather": daily_weather,
        "city_summary": city_summary,
        "locations": locations,
        "watermark_utc": load_watermark(watermark_path),
    }
