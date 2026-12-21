"""Read-only local profiling and spatial/temporal join proof for DE-005 & DE-007.

Uses only local files and DuckDB (+ spatial extension ST_ReadOSM). Makes no
network calls and does not modify raw source data.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import duckdb

EARTH_RADIUS_KM = 6371.0088

PARTITION_IDS = {
    "LOC-001": "LOC-001-20250101-20250130",
    "LOC-002": "LOC-002-20250101-20250130",
    "LOC-003": "LOC-003-20250101-20250130",
}

CITY_MATCH_NAMES = {
    "LOC-001": {"label": "Hanoi", "osm_names": {"Hà Nội", "Ha Noi", "Hanoi"}},
    "LOC-002": {"label": "Da Nang", "osm_names": {"Đà Nẵng", "Da Nang", "Danang"}},
    "LOC-003": {
        "label": "Ho Chi Minh City",
        "osm_names": {
            "Thành phố Hồ Chí Minh",
            "TP. Hồ Chí Minh",
            "Ho Chi Minh City",
            "Hồ Chí Minh",
        },
    },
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

OSM_TAG_KEYS = [
    "highway",
    "building",
    "waterway",
    "natural",
    "landuse",
    "amenity",
    "place",
    "boundary",
]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers using R = 6371.0088 km."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def dq011_status(distance_km: float) -> str:
    if distance_km <= 10.0:
        return "PASS"
    if distance_km <= 20.0:
        return "WARN"
    return "FAIL"


def load_active_manifest(data_dir: Path, location_id: str, partition_id: str) -> tuple[dict[str, Any], Path]:
    """Load the active manifest for a logical partition, falling back to scan."""
    raw_dir = data_dir / "raw"
    pointer_path = raw_dir / "active_pointers" / f"{partition_id}.json"
    if pointer_path.exists():
        pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
        snapshot_id = pointer["snapshot_id"]
        loc_dir = raw_dir / "open_meteo" / "historical" / f"location={location_id}"
        for manifest_path in sorted(loc_dir.rglob(f"batch_id={snapshot_id}/manifest.json")):
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            return manifest, manifest_path

    # Fallback: scan manifests matching logical_partition_id
    loc_dir = raw_dir / "open_meteo" / "historical" / f"location={location_id}"
    candidates: list[tuple[str, dict[str, Any], Path]] = []
    for manifest_path in sorted(loc_dir.rglob("manifest.json")):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("logical_partition_id") == partition_id:
            candidates.append((manifest.get("extracted_at_utc", ""), manifest, manifest_path))
    if not candidates:
        raise FileNotFoundError(f"No manifest found for {partition_id} under {loc_dir}")
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1], candidates[0][2]


def check_anomalies(variable: str, values: list[float]) -> dict[str, int]:
    """Simple domain range checks for each hourly weather variable."""
    flags: dict[str, int] = {}
    if variable == "precipitation":
        flags["negative"] = sum(1 for v in values if v < 0)
    elif variable == "relative_humidity_2m":
        flags["below_0"] = sum(1 for v in values if v < 0)
        flags["above_100"] = sum(1 for v in values if v > 100)
    elif variable == "shortwave_radiation":
        flags["negative"] = sum(1 for v in values if v < 0)
    elif variable == "cloud_cover":
        flags["below_0"] = sum(1 for v in values if v < 0)
        flags["above_100"] = sum(1 for v in values if v > 100)
    elif variable == "wind_direction_10m":
        flags["below_0"] = sum(1 for v in values if v < 0)
        flags["above_360"] = sum(1 for v in values if v > 360)
    elif variable == "wind_speed_10m":
        flags["negative"] = sum(1 for v in values if v < 0)
    elif variable == "surface_pressure":
        flags["outside_870_1085"] = sum(1 for v in values if v < 870 or v > 1085)
    elif variable == "temperature_2m":
        flags["outside_minus10_55"] = sum(1 for v in values if v < -10 or v > 55)
    return flags


def profile_weather(data_dir: Path) -> dict[str, Any]:
    results: dict[str, Any] = {}
    raw_dir = data_dir / "raw"

    for location_id, partition_id in PARTITION_IDS.items():
        manifest, manifest_path = load_active_manifest(data_dir, location_id, partition_id)
        response_path = raw_dir / manifest["raw_file_relative_path"]
        payload = json.loads(response_path.read_text(encoding="utf-8"))
        hourly = payload["hourly"]
        times: list[str] = hourly["time"]

        parsed_times = [datetime.fromisoformat(t).replace(tzinfo=timezone.utc) for t in times]
        unique_times = set(parsed_times)
        duplicate_count = len(parsed_times) - len(unique_times)
        expected_start = datetime(2025, 1, 1, 0, 0, tzinfo=timezone.utc)
        expected_end = datetime(2025, 1, 30, 23, 0, tzinfo=timezone.utc)
        expected_set = set()
        cur = expected_start
        while cur <= expected_end:
            expected_set.add(cur)
            cur += timedelta(hours=1)
        gap_count = len(expected_set - unique_times)

        variables_summary: dict[str, Any] = {}
        for var in WEATHER_VARIABLES:
            raw_vals = hourly.get(var, [])
            non_null = [float(v) for v in raw_vals if v is not None]
            null_count = len(raw_vals) - len(non_null)
            anomalies = check_anomalies(var, non_null)
            variables_summary[var] = {
                "unit": payload.get("hourly_units", {}).get(var),
                "count": len(raw_vals),
                "null_count": null_count,
                "min": round(min(non_null), 4) if non_null else None,
                "max": round(max(non_null), 4) if non_null else None,
                "mean": round(statistics.fmean(non_null), 4) if non_null else None,
                "median": round(statistics.median(non_null), 4) if non_null else None,
                "anomaly_flags": anomalies,
                "anomaly_total": sum(anomalies.values()),
            }

        results[location_id] = {
            "city": CITY_MATCH_NAMES[location_id]["label"],
            "logical_partition_id": partition_id,
            "batch_id": manifest["batch_id"],
            "manifest_path": str(manifest_path),
            "raw_sha256": manifest.get("raw_sha256"),
            "requested_model": manifest.get("requested_model"),
            "provider_confirmed_model": manifest.get("provider_confirmed_model"),
            "requested_timezone": manifest.get("request_parameters", {}).get("timezone"),
            "returned_timezone": payload.get("timezone"),
            "returned_timezone_abbreviation": payload.get("timezone_abbreviation"),
            "requested_coordinates": manifest.get("requested_coordinates"),
            "returned_coordinates": {
                "latitude": payload.get("latitude"),
                "longitude": payload.get("longitude"),
            },
            "timestamp_checks": {
                "expected_count": 720,
                "actual_count": len(parsed_times),
                "gap_count": gap_count,
                "duplicate_count": duplicate_count,
                "first_timestamp": times[0] if times else None,
                "last_timestamp": times[-1] if times else None,
            },
            "variables": variables_summary,
        }
    return results


def profile_osm_and_join(
    pbf_path: Path, weather_results: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    con = duckdb.connect(database=":memory:")
    con.execute("LOAD spatial;")
    pbf_sql = str(pbf_path).replace("\\", "/").replace("'", "''")

    t0 = time.perf_counter()
    # 1. Element counts by kind
    kind_rows = con.execute(
        f"SELECT kind, COUNT(*)::BIGINT AS cnt FROM ST_ReadOSM('{pbf_sql}') GROUP BY kind ORDER BY cnt DESC"
    ).fetchall()
    kind_counts = {str(k): int(v) for k, v in kind_rows}
    total_elements = sum(kind_counts.values())

    # 2. High-level tag presence counts
    tag_exprs = ",\n".join(
        f"SUM(CASE WHEN tags['{tag}'] IS NOT NULL THEN 1 ELSE 0 END)::BIGINT AS \"{tag}\""
        for tag in OSM_TAG_KEYS
    )
    tag_row = con.execute(
        f"SELECT {tag_exprs} FROM ST_ReadOSM('{pbf_sql}')"
    ).fetchone()
    tag_counts = {tag: int(tag_row[i]) for i, tag in enumerate(OSM_TAG_KEYS)}

    # 3. place=city|town missing/empty name check
    place_name_row = con.execute(
        f"""
        SELECT
            COUNT(*)::BIGINT AS total_city_town,
            SUM(CASE WHEN tags['name'] IS NULL OR TRIM(tags['name']) = '' THEN 1 ELSE 0 END)::BIGINT AS missing_name
        FROM ST_ReadOSM('{pbf_sql}')
        WHERE kind = 'node' AND tags['place'] IN ('city', 'town')
        """
    ).fetchone()
    place_name_check = {
        "total_place_city_or_town_nodes": int(place_name_row[0]),
        "missing_or_empty_name_count": int(place_name_row[1]),
    }

    # 4. Fetch place=city nodes for matching
    city_nodes = con.execute(
        f"""
        SELECT id, tags['name'] AS name, tags['name:en'] AS name_en, lat, lon
        FROM ST_ReadOSM('{pbf_sql}')
        WHERE kind = 'node' AND tags['place'] = 'city'
        """
    ).fetchall()

    join_rows: dict[str, Any] = {}
    for location_id, w in weather_results.items():
        req = w["requested_coordinates"]
        ret = w["returned_coordinates"]
        match_cfg = CITY_MATCH_NAMES[location_id]

        matched_node = None
        for node_id, name, name_en, lat, lon in city_nodes:
            if name in match_cfg["osm_names"] or (name_en and name_en in match_cfg["osm_names"]):
                matched_node = {
                    "osm_node_id": int(node_id),
                    "name": name,
                    "name_en": name_en,
                    "latitude": float(lat),
                    "longitude": float(lon),
                }
                break

        if matched_node is None:
            raise ValueError(f"Could not find OSM place=city node for {location_id}")

        d_req_ret = haversine_km(req["latitude"], req["longitude"], ret["latitude"], ret["longitude"])
        d_req_osm = haversine_km(
            req["latitude"], req["longitude"], matched_node["latitude"], matched_node["longitude"]
        )
        d_ret_osm = haversine_km(
            ret["latitude"], ret["longitude"], matched_node["latitude"], matched_node["longitude"]
        )

        # Count nearby OSM nodes with amenity, highway, or natural tag around Open-Meteo returned grid point
        # Bounding box ~0.12 deg (~13 km) pre-filter + exact Haversine 5 km / 10 km counts
        lat0 = ret["latitude"]
        lon0 = ret["longitude"]
        lat_pad = 0.12
        lon_pad = 0.12
        nearby_row = con.execute(
            f"""
            WITH candidates AS (
                SELECT
                    lat,
                    lon,
                    (
                        2.0 * {EARTH_RADIUS_KM} * asin(sqrt(
                            pow(sin(radians(lat - {lat0}) / 2.0), 2)
                            + cos(radians({lat0})) * cos(radians(lat))
                            * pow(sin(radians(lon - {lon0}) / 2.0), 2)
                        ))
                    ) AS dist_km
                FROM ST_ReadOSM('{pbf_sql}')
                WHERE kind = 'node'
                  AND lat BETWEEN {lat0 - lat_pad} AND {lat0 + lat_pad}
                  AND lon BETWEEN {lon0 - lon_pad} AND {lon0 + lon_pad}
                  AND (
                      tags['amenity'] IS NOT NULL
                      OR tags['highway'] IS NOT NULL
                      OR tags['natural'] IS NOT NULL
                  )
            )
            SELECT
                SUM(CASE WHEN dist_km <= 5.0 THEN 1 ELSE 0 END)::BIGINT AS within_5km,
                SUM(CASE WHEN dist_km <= 10.0 THEN 1 ELSE 0 END)::BIGINT AS within_10km
            FROM candidates
            """
        ).fetchone()

        join_rows[location_id] = {
            "city": match_cfg["label"],
            "requested_point": req,
            "open_meteo_returned_grid_point": ret,
            "osm_city_node": matched_node,
            "distance_req_to_open_meteo_km": round(d_req_ret, 2),
            "dq011_status": dq011_status(d_req_ret),
            "distance_req_to_osm_city_km": round(d_req_osm, 2),
            "distance_open_meteo_to_osm_city_km": round(d_ret_osm, 2),
            "nearby_tagged_nodes_around_grid_point": {
                "tags_filter": ["amenity", "highway", "natural"],
                "within_5km": int(nearby_row[0] or 0),
                "within_10km": int(nearby_row[1] or 0),
            },
            "weather_row_count": w["timestamp_checks"]["actual_count"],
        }

    elapsed_s = round(time.perf_counter() - t0, 2)
    con.close()

    osm_summary = {
        "pbf_path": str(pbf_path),
        "pbf_size_bytes": pbf_path.stat().st_size,
        "runtime_seconds": elapsed_s,
        "element_counts_by_kind": kind_counts,
        "total_elements": total_elements,
        "tag_presence_counts": tag_counts,
        "place_city_town_name_check": place_name_check,
    }
    return osm_summary, join_rows


def main() -> int:
    parser = argparse.ArgumentParser(description="DE-005 & DE-007 local profiling and join proof")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Path to local data directory containing raw/ (default: data)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output JSON path (default: <data-dir>/audit/de005_de007_summary.json)",
    )
    args = parser.parse_args()

    data_dir = args.data_dir.resolve()
    pbf_path = data_dir / "raw" / "geofabrik" / "vietnam" / "vietnam-261219.osm.pbf"
    output_path = args.output.resolve() if args.output else data_dir / "audit" / "de005_de007_summary.json"

    weather_results = profile_weather(data_dir)
    osm_summary, join_rows = profile_osm_and_join(pbf_path, weather_results)

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "data_dir": str(data_dir),
        "de005_weather": weather_results,
        "de005_osm": osm_summary,
        "de007_join_proof": join_rows,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    # Concise stdout summary
    print("=== DE-005 Weather Profiling (2025-01-01 to 2025-01-30) ===")
    for loc_id, w in weather_results.items():
        tc = w["timestamp_checks"]
        total_anomalies = sum(v["anomaly_total"] for v in w["variables"].values())
        print(
            f"{loc_id} ({w['city']}) batch={w['batch_id']} "
            f"ts={tc['actual_count']}/{tc['expected_count']} gaps={tc['gap_count']} dups={tc['duplicate_count']} "
            f"tz={w['requested_timezone']}->{w['returned_timezone']}/{w['returned_timezone_abbreviation']} "
            f"anomalies={total_anomalies} provider_model={w['provider_confirmed_model']}"
        )
        for var in WEATHER_VARIABLES:
            vs = w["variables"][var]
            print(
                f"  - {var}: n={vs['count']} nulls={vs['null_count']} "
                f"min={vs['min']} max={vs['max']} mean={vs['mean']} median={vs['median']} "
                f"anomalies={vs['anomaly_total']}"
            )

    print("\n=== DE-005 OSM Profiling ===")
    print(f"Elements: {osm_summary['element_counts_by_kind']} (total={osm_summary['total_elements']})")
    print(f"Tag presence: {osm_summary['tag_presence_counts']}")
    print(f"place=city|town missing name: {osm_summary['place_city_town_name_check']}")
    print(f"OSM query runtime: {osm_summary['runtime_seconds']}s")

    print("\n=== DE-007 Spatial & Temporal Join Proof ===")
    for loc_id, j in join_rows.items():
        nb = j["nearby_tagged_nodes_around_grid_point"]
        print(
            f"{loc_id} ({j['city']}): req->grid={j['distance_req_to_open_meteo_km']} km ({j['dq011_status']}) | "
            f"req->osm={j['distance_req_to_osm_city_km']} km | grid->osm={j['distance_open_meteo_to_osm_city_km']} km | "
            f"nearby(5km/10km)={nb['within_5km']}/{nb['within_10km']} | weather_rows={j['weather_row_count']}"
        )

    print(f"\nSaved summary JSON to: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
