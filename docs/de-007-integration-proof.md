# DE-007 Spatial & Temporal Integration Proof (3 MVP Cities)

## Document Information

| Field | Value |
|---|---|
| Task | DE-007 — Spatial & Temporal Integration Validation |
| Generated at (UTC) | `2026-12-21T11:02:33.152152+00:00` |
| Script | `scripts/profile_and_join_mvp.py` (read-only, local files only) |
| Audit artifact (gitignored) | `data/audit/de005_de007_summary.json` |
| Scope / Status | **Done** (local non-commercial MVP scope) |
| Source status | `SRC-001` and `SRC-002` remain **Conditional** |

## 1. Integration Keys, Grain & CRS

- **Spatial integration key:** `location_id` (`LOC-001`, `LOC-002`, `LOC-003`) linking each Open-Meteo city partition to its matched OSM `place=city` node and nearby spatial context.
- **Temporal integration key:** `timestamp_utc` (hourly, `2025-01-01T00:00` to `2025-01-30T23:00`, normalized from requested `UTC` / returned `GMT`).
- **Grain:** One row per `(location_id, timestamp_utc)` for hourly weather facts (`720` rows per city, `2,160` total), joined to static per-`location_id` geospatial context metadata.
- **CRS:** WGS84 (`EPSG:4326`) latitude/longitude degrees for Open-Meteo requested/returned points and OSM nodes.
- **Non-snapping rule:** All three coordinate sets (configured requested point, Open-Meteo returned grid node, OSM `place=city` node) are preserved distinctly and **never overwritten or silently snapped**.

## 2. Coordinate Comparison & Haversine Distances (`R = 6371.0088 km`)

`DQ-011` thresholds for requested point ↔ Open-Meteo returned grid node: `<= 10 km` **PASS**, `> 10 km and <= 20 km` **WARN** (accepted), `> 20 km` **FAIL** (block activation).

| Location | City | Requested Point `(lat, lon)` | Open-Meteo Returned Grid `(lat, lon)` | OSM `place=city` Node (ID, Name, `lat, lon`) | Req ↔ Grid (km) | `DQ-011` | Req ↔ OSM City (km) | Grid ↔ OSM City (km) |
|---|---|---|---|---|---:|---|---:|---:|
| `LOC-001` | Hanoi | `(21.0285, 105.8542)` | `(21.0, 105.75)` | `74132064` `Hà Nội` `(21.0283334, 105.8540410)` | 11.27 | **WARN** | 0.02 | 11.25 |
| `LOC-002` | Da Nang | `(16.0544, 108.2022)` | `(16.0, 108.25)` | `369487028` `Đà Nẵng` `(16.0685010, 108.2240242)` | 7.92 | **PASS** | 2.81 | 8.11 |
| `LOC-003` | Ho Chi Minh City | `(10.8231, 106.6297)` | `(10.75, 106.75)` | `369486734` `Thành phố Hồ Chí Minh` `(10.7737261, 106.7166008)` | 15.45 | **WARN** | 10.97 | 4.50 |

### 2.1 HCMC Center Offset Finding

As noted in `DE-004`, the configured Open-Meteo request point for Ho Chi Minh City `(10.8231, 106.6297)` differs from the OSM `place=city` node `369486734` (`10.7737261, 106.7166008`) by **10.97 km**. Notably, the Open-Meteo returned grid node `(10.75, 106.75)` is actually **4.50 km** from the OSM city center node while being **15.45 km** (`WARN`) from the configured requested point. Preserving all three coordinates explicitly prevents ambiguity in downstream analytics.

## 3. Spatial Context Proof-of-Join Table

Nearby OSM **nodes** with at least one of `amenity`, `highway`, or `natural` tags within a Haversine radius around each Open-Meteo returned grid point (linked 1:N as static context metadata to the 720 hourly weather rows per `location_id`):

| Location | City | Grid Point `(lat, lon)` | Nearby Tagged OSM Nodes (`≤ 5 km`) | Nearby Tagged OSM Nodes (`≤ 10 km`) | Linked Hourly Weather Rows |
|---|---|---|---:|---:|---:|
| `LOC-001` | Hanoi | `(21.0, 105.75)` | 4,686 | 19,250 | 720 |
| `LOC-002` | Da Nang | `(16.0, 108.25)` | 3,280 | 9,989 | 720 |
| `LOC-003` | Ho Chi Minh City | `(10.75, 106.75)` | 3,024 | 16,123 | 720 |

- Unmatched cities: **0 / 3**
- Duplicate weather rows: **0 / 2,160** (1:1 temporal continuity verified in DE-005)
- Unintended row multiplication: **None** when joining aggregated per-`location_id` static context to hourly weather rows.

## 4. Limitations & Caveats

1. **Static vs. dynamic temporal mismatch:** The OSM PBF (`vietnam-261219.osm.pbf`) is a static snapshot, while the weather series covers `2025-01-01` to `2025-01-30`. It is suitable for stable geographic context, not historical land-use change detection.
2. **Grid resolution & coordinate offsets:** Open-Meteo returns gridded coordinates rather than exact point observations (`DQ-011` WARN for Hanoi `11.27 km` and HCMC `15.45 km`; PASS for Da Nang `7.92 km`).
3. **Node-only proximity proof:** The 5 km / 10 km proximity counts consider OSM `node` elements tagged `amenity`, `highway`, or `natural` only (not ways/polygons).
4. **Model confirmation & licensing:** `provider_confirmed_model` is `null` on all live runs. Combined CC BY 4.0 + ODbL 1.0 public redistribution still requires a separate release-time legal review; `SRC-001` and `SRC-002` remain **Conditional**.
