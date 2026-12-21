"""Build local Silver Parquet datasets from verified Bronze snapshots (Sprint 1).

Default mode is --dry-run (reads inputs, reports plan, writes nothing).
Pass --execute to write Parquet files under data/silver/ (gitignored).
No network/API calls are made and data/raw/ is never modified.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.processing.incremental import (
    compute_lookback_start,
    compute_watermark,
    upsert_records,
)

PARTITION_IDS = {
    "LOC-001": "LOC-001-20250101-20250130",
    "LOC-002": "LOC-002-20250101-20250130",
    "LOC-003": "LOC-003-20250101-20250130",
}

WEATHER_VARIABLES = [
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "wind_speed_10m",
    "wind_direction_10m",
    "surface_pressure",
    "cloud_cover",
    "shortwave_radiation",
]


def load_active_manifest(
    data_dir: Path, location_id: str, partition_id: str
) -> tuple[dict[str, Any], Path]:
    """Resolve active snapshot manifest via active_pointers, with scan fallback."""
    raw_dir = data_dir / "raw"
    pointer_path = raw_dir / "active_pointers" / f"{partition_id}.json"
    if pointer_path.exists():
        pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
        snapshot_id = pointer["snapshot_id"]
        loc_dir = raw_dir / "open_meteo" / "historical" / f"location={location_id}"
        for manifest_path in sorted(loc_dir.rglob(f"batch_id={snapshot_id}/manifest.json")):
            return json.loads(manifest_path.read_text(encoding="utf-8")), manifest_path

    loc_dir = raw_dir / "open_meteo" / "historical" / f"location={location_id}"
    matches: list[tuple[str, dict[str, Any], Path]] = []
    for manifest_path in sorted(loc_dir.rglob("manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("logical_partition_id") == partition_id:
            matches.append((manifest.get("extracted_at_utc", ""), manifest, manifest_path))
    if not matches:
        raise FileNotFoundError(f"No manifest found for {partition_id} under {loc_dir}")
    matches.sort(key=lambda x: x[0], reverse=True)
    return matches[0][1], matches[0][2]


def build_weather_rows(
    data_dir: Path, audit_summary: dict[str, Any]
) -> list[dict[str, Any]]:
    raw_dir = data_dir / "raw"
    join_proof = audit_summary["de007_join_proof"]
    rows: list[dict[str, Any]] = []

    for location_id, partition_id in PARTITION_IDS.items():
        manifest, _ = load_active_manifest(data_dir, location_id, partition_id)
        response_path = raw_dir / manifest["raw_file_relative_path"]
        payload = json.loads(response_path.read_text(encoding="utf-8"))
        hourly = payload["hourly"]
        times: list[str] = hourly["time"]

        jp = join_proof[location_id]
        req = jp["requested_point"]
        grid = jp["open_meteo_returned_grid_point"]
        osm = jp["osm_city_node"]

        for idx, ts in enumerate(times):
            ts_utc = f"{ts}:00+00:00" if len(ts) == 16 else ts
            record: dict[str, Any] = {
                "location_id": location_id,
                "city": jp["city"],
                "year": int(ts[:4]),
                "timestamp_utc": ts_utc,
                "batch_id": manifest["batch_id"],
                "raw_sha256": manifest.get("raw_sha256"),
                "requested_model": manifest.get("requested_model"),
                "provider_confirmed_model": manifest.get("provider_confirmed_model"),
                "requested_timezone": manifest.get("request_parameters", {}).get("timezone"),
                "returned_timezone": payload.get("timezone"),
                "req_lat": float(req["latitude"]),
                "req_lon": float(req["longitude"]),
                "grid_lat": float(grid["latitude"]),
                "grid_lon": float(grid["longitude"]),
                "osm_lat": float(osm["latitude"]),
                "osm_lon": float(osm["longitude"]),
                "dq011_status": jp["dq011_status"],
            }
            for var in WEATHER_VARIABLES:
                val = hourly[var][idx]
                record[var] = float(val) if val is not None else None
            rows.append(record)
    return rows


def build_location_and_osm_rows(
    audit_summary: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    join_proof = audit_summary["de007_join_proof"]
    osm_meta = audit_summary["de005_osm"]
    location_rows: list[dict[str, Any]] = []
    osm_rows: list[dict[str, Any]] = []

    for location_id in sorted(join_proof.keys()):
        jp = join_proof[location_id]
        req = jp["requested_point"]
        grid = jp["open_meteo_returned_grid_point"]
        osm = jp["osm_city_node"]
        nearby = jp["nearby_tagged_nodes_around_grid_point"]

        location_rows.append(
            {
                "location_id": location_id,
                "city": jp["city"],
                "req_lat": float(req["latitude"]),
                "req_lon": float(req["longitude"]),
                "grid_lat": float(grid["latitude"]),
                "grid_lon": float(grid["longitude"]),
                "osm_lat": float(osm["latitude"]),
                "osm_lon": float(osm["longitude"]),
                "distance_req_to_open_meteo_km": float(jp["distance_req_to_open_meteo_km"]),
                "distance_req_to_osm_city_km": float(jp["distance_req_to_osm_city_km"]),
                "distance_open_meteo_to_osm_city_km": float(
                    jp["distance_open_meteo_to_osm_city_km"]
                ),
                "dq011_status": jp["dq011_status"],
            }
        )
        osm_rows.append(
            {
                "location_id": location_id,
                "city": jp["city"],
                "osm_node_id": int(osm["osm_node_id"]),
                "osm_name": osm["name"],
                "osm_name_en": osm.get("name_en"),
                "osm_lat": float(osm["latitude"]),
                "osm_lon": float(osm["longitude"]),
                "nearby_nodes_5km": int(nearby["within_5km"]),
                "nearby_nodes_10km": int(nearby["within_10km"]),
                "osm_snapshot_elements_total": int(osm_meta["total_elements"]),
                "osm_snapshot_size_bytes": int(osm_meta["pbf_size_bytes"]),
            }
        )
    return location_rows, osm_rows


def _write_rows_to_parquet(rows: list[dict[str, Any]], output_path: Path) -> None:
    """Write a list of uniform dicts to Parquet using DuckDB via temporary JSONL."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_jsonl = output_path.with_suffix(".tmp.jsonl")
    try:
        with tmp_jsonl.open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        con = duckdb.connect(database=":memory:")
        src = str(tmp_jsonl).replace("\\", "/").replace("'", "''")
        dst = str(output_path).replace("\\", "/").replace("'", "''")
        con.execute(
            f"COPY (SELECT * FROM read_json_auto('{src}')) TO '{dst}' (FORMAT PARQUET)"
        )
        con.close()
    finally:
        if tmp_jsonl.exists():
            tmp_jsonl.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build local Silver Parquet files from verified Bronze snapshots."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Path to data directory containing raw/ (default: data)",
    )
    parser.add_argument(
        "--audit-summary",
        type=Path,
        default=Path("data/audit/de005_de007_summary.json"),
        help="Path to DE-005/DE-007 audit summary JSON",
    )
    parser.add_argument(
        "--silver-dir",
        type=Path,
        default=Path("data/silver"),
        help="Output directory for Silver Parquet files (default: data/silver)",
    )
    parser.add_argument(
        "--lookback-hours",
        type=int,
        default=48,
        help="Lookback window in hours for incremental reloads (default: 48)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Inspect inputs and print execution plan without writing files (default)",
    )
    mode.add_argument(
        "--execute",
        action="store_true",
        default=False,
        help="Write Silver Parquet datasets and watermark state locally",
    )
    args = parser.parse_args()

    execute = args.execute
    data_dir = args.data_dir.resolve()
    audit_path = args.audit_summary.resolve()
    silver_dir = args.silver_dir.resolve()

    if not audit_path.exists():
        print(f"ERROR: Audit summary not found: {audit_path}", file=sys.stderr)
        return 1

    audit_summary = json.loads(audit_path.read_text(encoding="utf-8"))
    incoming_weather = build_weather_rows(data_dir, audit_summary)
    location_rows, osm_rows = build_location_and_osm_rows(audit_summary)

    state_path = silver_dir / "_state" / "weather_watermark.json"
    prev_watermark = None
    if state_path.exists():
        prev_watermark = json.loads(state_path.read_text(encoding="utf-8")).get(
            "watermark_utc"
        )
    lookback_start = compute_lookback_start(prev_watermark, args.lookback_hours)

    # Idempotent in-memory upsert verification (zero duplicate unique keys)
    merged_weather = upsert_records(
        existing=[],
        incoming=incoming_weather,
        unique_key=("location_id", "timestamp_utc"),
        lookback_start=None,
    )
    new_watermark = compute_watermark(r["timestamp_utc"] for r in merged_weather)

    mode_label = "EXECUTE" if execute else "DRY-RUN"
    print(f"=== build_silver_parquet.py ({mode_label}) ===")
    print(f"Bronze data dir: {data_dir}")
    print(f"Audit summary:   {audit_path}")
    print(f"Silver target:   {silver_dir}")
    print(f"Weather rows:    {len(merged_weather)} (unique_key=(location_id, timestamp_utc))")
    print(f"Locations rows:  {len(location_rows)}")
    print(f"OSM city rows:   {len(osm_rows)}")
    print(f"Prev watermark:  {prev_watermark}")
    print(f"Lookback window: {args.lookback_hours}h (start={lookback_start})")
    print(f"New watermark:   {new_watermark.isoformat() if new_watermark else None}")
    print(
        "Partition note:  year=2025 (coarse Hive path for demo; ~1.37 MB/yr raw JSON "
        "is far below DuckDB's >=100 MB/partition guidance)"
    )

    if not execute:
        print("Dry-run complete. Zero files written.")
        return 0

    by_year: dict[int, list[dict[str, Any]]] = {}
    for row in merged_weather:
        by_year.setdefault(int(row["year"]), []).append(row)

    for year, year_rows in sorted(by_year.items()):
        part_path = silver_dir / "weather_hourly" / f"year={year}" / "data.parquet"
        _write_rows_to_parquet(year_rows, part_path)
        print(f"Wrote {part_path} ({len(year_rows)} rows, {part_path.stat().st_size} bytes)")

    loc_path = silver_dir / "locations.parquet"
    _write_rows_to_parquet(location_rows, loc_path)
    print(f"Wrote {loc_path} ({len(location_rows)} rows, {loc_path.stat().st_size} bytes)")

    osm_path = silver_dir / "osm_city_features.parquet"
    _write_rows_to_parquet(osm_rows, osm_path)
    print(f"Wrote {osm_path} ({len(osm_rows)} rows, {osm_path.stat().st_size} bytes)")

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_payload = {
        "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        "watermark_utc": new_watermark.isoformat() if new_watermark else None,
        "lookback_hours": args.lookback_hours,
        "weather_row_count": len(merged_weather),
        "unique_key": ["location_id", "timestamp_utc"],
    }
    state_path.write_text(json.dumps(state_payload, indent=2), encoding="utf-8")
    print(f"Wrote {state_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
