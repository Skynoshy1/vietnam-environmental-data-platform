# DE-004 Validation: Geofabrik / OpenStreetMap Vietnam PBF

## Document Information

| Field | Value |
|---|---|
| Task | DE-004 — Geofabrik Data Validation |
| Validation date | 2026-12-20 |
| Evidence source | User-run local validation; raw PBF was not opened or modified during this documentation update |
| Source | [Geofabrik Vietnam downloads](https://download.geofabrik.de/asia/vietnam/) |
| Scope / status | Local non-commercial MVP snapshot access, checksum and basic readability — Done |
| Source decision | SRC-002 remains Conditional; public redistribution review is separate |

## 1. Snapshot and Integrity Evidence

The user reported downloading and validating the Vietnam regional OpenStreetMap extract on 2026-12-20. The source was the [official Geofabrik Vietnam page](https://download.geofabrik.de/asia/vietnam/).

| Field | User-reported result |
|---|---|
| Local snapshot | `data/raw/geofabrik/vietnam/vietnam-261219.osm.pbf` |
| File size | 335,960,322 bytes (approximately 320.4 MB, as reported) |
| Expected MD5 sidecar | `vietnam-latest.osm.pbf.md5`: `f8b650eff54486b45f102e90d017e64b` |
| Actual local MD5 | `f8b650eff54486b45f102e90d017e64b` — exact match |
| Actual local SHA-256 | `fc3749e57b15ba68112bf5da15415aba0f6874df93d1225318aabc3cc3fbeff9` |
| Git status | User reported `git status --short` clean; raw PBF is ignored by Git |

The MD5 comparison verifies the downloaded bytes match the published sidecar value reported by the user. SHA-256 is recorded as a stronger local content identity. The raw file remains on the user's machine and is not part of this repository change.

## 2. Readability and Sample Inspection

The user reports a read-only inspection with DuckDB's `spatial` extension using `ST_ReadOSM()`. Runtime was 2.8 seconds. No database was persisted.

| OSM element category | Count |
|---|---:|
| `node` | 47,081,106 |
| `way` | 4,826,603 |
| `relation` | 28,185 |
| **Total** | **51,935,894** |

Reported node-coordinate bounds:

- Latitude: `6.2183523` to `23.5024689`
- Longitude: `100.6067931` to `114.6407887`

Sample `place=city` names decoded cleanly as UTF-8 Vietnamese, including `Hà Nội` at `(21.0283334, 105.8540410)` and `Thành phố Hồ Chí Minh` at `(10.7737261, 106.7166008)`.

The OSM `Thành phố Hồ Chí Minh` city-center node differs from the configured Open-Meteo request point `(10.8231, 106.6297)`. This reflects different city-center conventions. Preserve both source coordinates and document the chosen join/matching rule in DE-005/DE-007; do not overwrite or silently snap either point.

The reported inspection establishes that the downloaded PBF can be read and that these sample names decode correctly. It is not a full layer/tag profile, geometry-validity assessment, authoritative administrative-boundary check, or complete CRS inventory. Detailed profiling and spatial join decisions remain for DE-005/DE-007.

## 3. License and Scope Limitations

OpenStreetMap data is distributed under [ODbL 1.0](https://www.openstreetmap.org/copyright) ([full license text](https://opendatacommons.org/licenses/odbl/1-0/)). This validation does not approve public redistribution. Any public output combining this source with Open-Meteo's CC BY 4.0 data needs a separate release-time review of attribution, modification notices and applicable ODbL obligations. Keep SRC-002 and SRC-001 **Conditional**.

DE-004 is **Done** for local non-commercial MVP snapshot access, checksum matching and basic readability. The report records user-provided evidence; it does not claim that the raw PBF is tracked in Git or that full data profiling is complete.
