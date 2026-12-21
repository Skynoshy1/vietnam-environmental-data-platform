# Sprint 0 Closeout: Collection Scope, Resource Assessment, Architecture & Technical Review

**Covers:** `DE-006`, `DE-008`, `DE-009`, `DE-010`  
**Scope:** Local non-commercial MVP (`$0` cloud spend)  
**Source Decisions:** `SRC-001` (Open-Meteo) and `SRC-002` (Geofabrik / OSM) remain **Conditional** pending separate release-time legal review before any public redistribution of combined CC BY 4.0 + ODbL 1.0 derivatives.

---

## 1. DE-006 — Collection Scope & Frequency Plan

### 1.1 MVP Scope
- **Geography:** 3 representative Vietnamese cities across North, Central, and South:
  - `LOC-001` — Hanoi (`21.0285, 105.8542`)
  - `LOC-002` — Da Nang (`16.0544, 108.2022`)
  - `LOC-003` — Ho Chi Minh City (`10.8231, 106.6297`)
- **Weather (`SRC-001` Open-Meteo Historical API):**
  - Hourly granularity, `UTC` requested (`GMT` returned), `era5` requested model (`provider_confirmed_model: null` on live runs).
  - 8 variables: `temperature_2m`, `relative_humidity_2m`, `precipitation`, `wind_speed_10m`, `wind_direction_10m`, `surface_pressure`, `cloud_cover`, `shortwave_radiation`.
  - 2025 annual backfill target: `3 cities × 12 monthly partitions = 36 partitions` (**26,280 hourly timestamps / 210,240 variable slots**).
- **Geospatial (`SRC-002` Geofabrik Vietnam OSM PBF):**
  - Baseline snapshot: `vietnam-261219.osm.pbf` (`335,960,322` bytes, `51,935,894` elements).
  - Priority tag layers: `highway`, `building`, `waterway`, `natural`, `landuse`, `amenity`, `place`, `boundary`.

### 1.2 Refresh Policy & Rationale
| Dataset | Refresh Cadence | Storage Policy | Rationale |
|---|---|---|---|
| Historical weather (`SRC-001`) | Monthly backfill (1× per closed month) | Immutable raw JSON + manifest + explicit `ACTIVE` pointer | Historical reanalysis does not require daily polling; monthly partitions keep requests small (~1.71 rate-limit units each) and auditable. |
| Static geography (`SRC-002`) | Quarterly or on-demand | Immutable raw PBF + MD5/SHA-256 verification | The Vietnam extract is ~320.4 MB; urban roads/places change slowly relative to hourly weather, avoiding unnecessary repeated downloads. |

---

## 2. DE-008 — Resource, Storage & Cost Assessment

### 2.1 Source Quota & Storage Footprint
| Resource | Published Limit / Baseline | Observed / Estimated MVP Usage | Headroom / Notes |
|---|---|---|---|
| Open-Meteo Free/Open-Access | `600/min`, `5,000/hr`, `10,000/day`, `300,000/mo` | `1.7142857` units per 30-day request → **~`61.71` units** for 36 monthly partitions | < 0.03% of monthly quota (before retries or shared-IP traffic). |
| Open-Meteo raw JSON | — | `39,749` bytes (LOC-001 30-day sample) → **~`1.37 MB`/year** (36 partitions) | Negligible local disk usage. |
| Geofabrik Vietnam PBF | Single regional extract | `335,960,322` bytes (~`320.4 MB`) | One static snapshot per quarter/on-demand. |
| Local compute (DuckDB `spatial`) | Existing developer laptop | Profiled **51.9M OSM elements + 3-city join in `7.39s`** | Zero database server required for MVP. |
| Cloud / API spend | Non-commercial free tier | **$0** | Local-first MVP design. |

---

## 3. DE-009 — Data Contracts & MVP Architecture

### 3.1 Medallion Layout (Local Parquet + DuckDB MVP)
| Layer | Format / Engine | Contents & Rules |
|---|---|---|
| **Bronze** | Untouched raw JSON + PBF + JSON manifests | Immutable source responses, checksums, and `ACTIVE` pointers under `data/raw/` (gitignored). |
| **Silver** | Parquet (DuckDB) | Typed, schema-validated hourly weather rows (`(location_id, timestamp_utc)`) + distinct coordinate columns + curated OSM city/node context. |
| **Gold** | Parquet / DuckDB views | Joined analysis-ready tables linking hourly weather facts to static per-`location_id` geospatial context without row multiplication. |

### 3.2 Mandatory Data Contracts & Quality Gates
- **Required manifest fields:** `raw_sha256`, `request_parameters`, `extraction_started_at_utc`, `extraction_completed_at_utc`, `requested_model` vs. `provider_confirmed_model`, `requested_coordinates` vs. `returned_coordinates`.
- **Spatial drift gate (`DQ-011`, Haversine `R = 6371.0088 km`):**
  - `<= 10 km`: **PASS** (Da Nang `7.92 km`)
  - `> 10 km` and `<= 20 km`: **WARN** / accepted (Hanoi `11.27 km`, HCMC `15.45 km`)
  - `> 20 km`: **FAIL** / block activation
- **Operational guarantees:** idempotent replay, explicit `ACTIVE` pointer promotion, quarantine/rollback gate on failure, **no silent model switching**, and **no silent coordinate snapping**.
- **Coordinate convention finding (`DE-007`):** For Ho Chi Minh City (`LOC-003`), the OSM `place=city` node (`369486734`) differs from the configured request point by **`10.97 km`**, while the Open-Meteo returned grid node is **`4.50 km`** from that OSM city node (`15.45 km` from the configured point). All three coordinate sets remain preserved distinctly.

---

## 4. DE-010 — Sprint 0 Technical Review & Gate Decision

### 4.1 Sprint 0 Task Summary (`DE-001` – `DE-010`)
| Task | Title | Status (Local MVP Scope) |
|---|---|---|
| `DE-001` | Project Initialization | Done |
| `DE-002` | Data Source Registry | Done |
| `DE-003` | Open-Meteo API Validation | Done |
| `DE-004` | Geofabrik Data Validation | Done |
| `DE-005` | Data Profiling | Done |
| `DE-006` | Data Collection Scope & Frequency | Done |
| `DE-007` | Spatial & Temporal Integration Validation | Done |
| `DE-008` | Resource & Cost Assessment | Done |
| `DE-009` | Data Contracts & Architecture | Done |
| `DE-010` | Sprint 0 Technical Review | Done |

- **Source gate:** `SRC-001` (Open-Meteo) and `SRC-002` (Geofabrik / OSM) remain **Conditional**. Any public redistribution of combined CC BY 4.0 + ODbL 1.0 derivatives requires a separate release-time legal review.

### 4.2 Known Limitations
1. `provider_confirmed_model` is `null` on all live Open-Meteo manifests (`era5` was requested, not provider-confirmed).
2. Weather profiling currently covers a single 30-day window (`2025-01-01` to `2025-01-30`, `2,160` rows).
3. `1 / 1,430` OSM `place IN ('city', 'town')` nodes has a missing/empty `name` tag.
4. Static OSM snapshot (`vietnam-261219.osm.pbf`) is joined to dynamic hourly weather data (suitable for geographic context, not historical land-use change).

### 4.3 Recommended Sprint 1 Kickoff
Build the lightweight **DuckDB Silver/Gold Parquet transformation** over the verified Bronze snapshots and expand the README/portfolio summary with reproducible local commands and analytical queries.
