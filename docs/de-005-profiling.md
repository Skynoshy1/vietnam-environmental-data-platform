# DE-005 Data Profiling Report (Local MVP Scope)

## Document Information

| Field | Value |
|---|---|
| Task | DE-005 — Data Profiling |
| Generated at (UTC) | `2026-12-21T11:02:33.152152+00:00` |
| Script | `scripts/profile_and_join_mvp.py` (read-only, local files only) |
| Audit artifact (gitignored) | `data/audit/de005_de007_summary.json` |
| Scope / Status | **Done** (local non-commercial MVP scope) |
| Source status | `SRC-001` (Open-Meteo) and `SRC-002` (Geofabrik/OSM) remain **Conditional** |

## 1. Weather Profiling — Open-Meteo (`multi_location_test`, 2025-01-01 to 2025-01-30)

All three active snapshots were resolved via `data/raw/active_pointers/<partition_id>.json`:

| Location | City | Partition | Active Batch ID | Raw SHA-256 | Timestamps (Actual/Expected) | Gaps | Duplicates | Timezone (Req → Ret) | `provider_confirmed_model` |
|---|---|---|---|---|---:|---:|---:|---|---|
| `LOC-001` | Hanoi | `LOC-001-20250101-20250130` | `1eeca5ad-2cc4-4dda-9d66-9d3989af061d` | `a86c6adbd5598d20490dcf3be89ee0e098ba549c064d89088e7e783b10644dc7` | 720 / 720 | 0 | 0 | `UTC` → `GMT` (`GMT`) | `null` |
| `LOC-002` | Da Nang | `LOC-002-20250101-20250130` | `332f6246-02d8-4742-9b4b-e9bd7afe657e` | `9397bc92afed0998e39d2c4314caadea650fb0bf281535d92b98d7a8d9fd5555` | 720 / 720 | 0 | 0 | `UTC` → `GMT` (`GMT`) | `null` |
| `LOC-003` | Ho Chi Minh City | `LOC-003-20250101-20250130` | `2b08325d-8733-4630-ae4c-d2969efb5c39` | `7f87afd6b55e93197b66f688d7bae5c01facd2d2f6754c7fb639db62718abb23` | 720 / 720 | 0 | 0 | `UTC` → `GMT` (`GMT`) | `null` |

- Total logical records profiled: **2,160** (3 cities × 720 hourly rows, `2025-01-01T00:00` to `2025-01-30T23:00`).
- Requested model: `era5`. `provider_confirmed_model` is `null` in all three live manifests and must **not** be treated as provider-confirmed.
- Candidate natural key: `(location_id, timestamp_utc)`.

### 1.1 Variable Statistics & Range/Anomaly Checks

#### `LOC-001` — Hanoi

| Variable | Unit | Count | Nulls | Min | Max | Mean | Median | Anomalies |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `temperature_2m` | °C | 720 | 0 | 8.3 | 25.9 | 17.6979 | 17.5 | 0 |
| `relative_humidity_2m` | % | 720 | 0 | 24.0 | 100.0 | 68.5847 | 69.0 | 0 |
| `precipitation` | mm | 720 | 0 | 0.0 | 2.4 | 0.0194 | 0.0 | 0 |
| `wind_speed_10m` | km/h | 720 | 0 | 0.3 | 24.4 | 7.4569 | 6.8 | 0 |
| `wind_direction_10m` | ° | 720 | 0 | 1.0 | 360.0 | 150.3653 | 136.0 | 0 |
| `surface_pressure` | hPa | 720 | 0 | 1005.8 | 1032.2 | 1017.7375 | 1017.2 | 0 |
| `cloud_cover` | % | 720 | 0 | 0.0 | 100.0 | 45.2181 | 35.0 | 0 |
| `shortwave_radiation` | W/m² | 720 | 0 | 0.0 | 772.0 | 144.2681 | 0.5 | 0 |

#### `LOC-002` — Da Nang

| Variable | Unit | Count | Nulls | Min | Max | Mean | Median | Anomalies |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `temperature_2m` | °C | 720 | 0 | 17.9 | 24.9 | 21.0415 | 21.1 | 0 |
| `relative_humidity_2m` | % | 720 | 0 | 63.0 | 99.0 | 81.3528 | 82.0 | 0 |
| `precipitation` | mm | 720 | 0 | 0.0 | 5.6 | 0.1897 | 0.0 | 0 |
| `wind_speed_10m` | km/h | 720 | 0 | 0.3 | 28.7 | 9.9619 | 8.75 | 0 |
| `wind_direction_10m` | ° | 720 | 0 | 1.0 | 360.0 | 129.6083 | 67.0 | 0 |
| `surface_pressure` | hPa | 720 | 0 | 1009.2 | 1026.0 | 1016.9531 | 1016.6 | 0 |
| `cloud_cover` | % | 720 | 0 | 0.0 | 100.0 | 69.7931 | 80.5 | 0 |
| `shortwave_radiation` | W/m² | 720 | 0 | 0.0 | 833.0 | 125.3236 | 0.5 | 0 |

#### `LOC-003` — Ho Chi Minh City

| Variable | Unit | Count | Nulls | Min | Max | Mean | Median | Anomalies |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `temperature_2m` | °C | 720 | 0 | 20.5 | 31.9 | 26.1807 | 25.9 | 0 |
| `relative_humidity_2m` | % | 720 | 0 | 49.0 | 100.0 | 76.4333 | 78.0 | 0 |
| `precipitation` | mm | 720 | 0 | 0.0 | 1.6 | 0.0147 | 0.0 | 0 |
| `wind_speed_10m` | km/h | 720 | 0 | 0.2 | 14.9 | 5.4974 | 5.2 | 0 |
| `wind_direction_10m` | ° | 720 | 0 | 2.0 | 360.0 | 184.0667 | 154.0 | 0 |
| `surface_pressure` | hPa | 720 | 0 | 1006.7 | 1016.3 | 1010.8079 | 1010.7 | 0 |
| `cloud_cover` | % | 720 | 0 | 0.0 | 100.0 | 79.2556 | 94.0 | 0 |
| `shortwave_radiation` | W/m² | 720 | 0 | 0.0 | 911.0 | 210.7167 | 2.0 | 0 |

Anomaly rules checked: negative precipitation, humidity outside `0–100%`, negative shortwave radiation, cloud cover outside `0–100%`, wind direction outside `0–360°`, negative wind speed, surface pressure outside `870–1085 hPa`, temperature outside `-10–55 °C`. **Result: 0 anomalies across all 3 cities and all 8 variables.**

## 2. Geospatial Profiling — Geofabrik Vietnam OSM PBF

- File: `data/raw/geofabrik/vietnam/vietnam-261219.osm.pbf`
- Size: `335,960,322` bytes (~320.4 MB)
- Tool: DuckDB `spatial` extension, read-only `ST_ReadOSM()`
- Runtime (full profiling + DE-007 join queries): `7.39s`

### 2.1 Element Counts by `kind`

| Element `kind` | Count |
|---|---:|
| `node` | 47,081,106 |
| `way` | 4,826,603 |
| `relation` | 28,185 |
| **Total** | **51,935,894** |

### 2.2 High-Level Tag Presence Counts (Across All Elements)

| OSM Tag Key | Elements with Tag Present |
|---|---:|
| `highway` | 3,253,883 |
| `building` | 1,284,401 |
| `natural` | 123,591 |
| `amenity` | 84,038 |
| `landuse` | 78,988 |
| `waterway` | 48,768 |
| `boundary` | 47,399 |
| `place` | 28,752 |

### 2.3 Missing / Empty `name` Check

| Check | Total | Missing / Empty |
|---|---:|---:|
| `node` with `place IN ('city', 'town')` | 1,430 | 1 |

## 3. Caveats & Data Quality Notes

1. **Unconfirmed weather model:** `requested_model` is `era5`, but `provider_confirmed_model` is `null` on all live manifests. Do not represent ERA5 as provider-confirmed.
2. **Timezone labeling:** `UTC` was requested and `GMT` was returned (both UTC+0, zero offset discrepancy, but schema/metadata normalization should standardize to `UTC`).
3. **Static OSM snapshot vs. hourly weather:** The OSM extract (`vietnam-261219.osm.pbf`) is a single point-in-time snapshot, whereas weather rows are hourly for `2025-01-01` to `2025-01-30`.
4. **Licensing:** `SRC-001` (CC BY 4.0) and `SRC-002` (ODbL 1.0) remain **Conditional** pending separate release-time legal review before any public redistribution of combined derivatives.
