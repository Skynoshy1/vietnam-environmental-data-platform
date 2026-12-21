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
