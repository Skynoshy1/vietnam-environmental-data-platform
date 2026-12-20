# Data Source Registry

## 1. Document Information

| Field | Value |
|---|---|
| Document ID | DE-002 |
| Version | 1.1 |
| Prepared | 2026-12-17 |
| Project phase | Sprint 0 - Project Planning & Data Discovery |
| Scope | Primary weather and geospatial source candidates for Vietnam MVP |
| Source Owner | Project Data Engineering Owner (role) |
| Last Reviewed | 2026-12-17 |
| Next Review Trigger | Source terms, plan, schema/model, format, checksum, or update changes; repeated ingestion failures; or before public redistribution |
| Evidence Reference | Official source links in Sections 5, 6, and 10; checked 2026-12-17 |
| Evidence boundary | Official documentation reviewed on the prepared date; no API requests, file downloads, checksums, or data profiling were performed for this registry |

Verification labels are used per claim or claim group: **Verified** means current official documentation was checked; **Partially Verified** means documentation confirms only part of the claim; **Pending Technical Validation** means operational behavior still needs a test; **Pending License Review** means project-specific legal implications need review; **Unknown** means no reliable evidence was found; **Not Applicable** means the field does not apply. Documentation review does not establish actual connectivity or successful ingestion.

## 2. Purpose and Scope

This registry records the identity, access, coverage, temporal behavior, governance, risks, and candidate ingestion approach for the two primary data sources identified in the project baseline. The baseline scopes the MVP to Vietnam, initially Ho Chi Minh City, Hanoi, and Da Nang; proposes one year of hourly weather history and selected OSM vector layers. Those choices remain subject to the Sprint 0 technical gate. The registry does not authorize production use, public redistribution, or commercial use, and does not implement ingestion.

Only Open-Meteo and Geofabrik/OpenStreetMap are assessed here. Other sources in the README/backlog remain outside this task.

## 3. Source Classification

| Dimension | Classification |
|---|---|
| Open-Meteo | Weather/environmental API; model-derived forecast and reanalysis time series |
| Geofabrik / OpenStreetMap | Community-maintained geospatial database distributed as regional extracts |
| Intended project role | Hourly weather features and selected vector context for the Vietnam MVP |
| Evidence policy | Separate source documentation evidence, technical test evidence, and license interpretation |

## 4. Source Registry Summary

| ID | Source | Access | Vietnam fit | Main governance condition | Approval |
|---|---|---|---|---|---|
| SRC-001 | Open-Meteo | REST API; forecast and archive endpoints | Global model coverage includes Vietnam; model grid is coarser than a city point and returned grid coordinates can differ | Free API service is non-commercial; paid subscription adds commercial-use service access; API service terms are distinct from CC BY 4.0 data licensing | Conditional |
| SRC-002 | Geofabrik / OpenStreetMap | Public regional bulk extracts and change files | Vietnam extract available; extract polygon is not authoritative administrative geography | ODbL attribution/share-alike obligations require review for publicly shared derivative databases | Conditional |

## 5. SRC-001 - Open-Meteo

### Source Identity

| Field | Value | Status |
|---|---|---|
| Source ID | SRC-001 | Verified |
| Source Owner | Project Data Engineering Owner (role); Open-Meteo operates the API | Verified |
| Last Reviewed | 2026-12-17 | Verified |
| Next Review Trigger | API terms/plan or schema/model changes, repeated API failures, or before public redistribution | Verified |
| Source name / provider | Open-Meteo Weather API; Open-Meteo | Verified |
| Official website | [open-meteo.com](https://open-meteo.com/) | Verified |
| Official documentation | [Forecast API](https://open-meteo.com/en/docs), [Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api) | Verified |
| Category | Weather and environmental data | Verified |
| Intended use | Hourly weather history and short-range forecast context for selected Vietnam MVP locations | Partially Verified (project fit documented; sample not retrieved) |

### Data Categories

The forecast API documents current, hourly, daily and selected 15-minute variables, including temperature, humidity, precipitation, wind, pressure, cloud, soil and radiation fields. The Historical Weather API exposes hourly/daily historical model data. Exact available variables depend on endpoint/model selection. **Status: Verified.**

### API Endpoints

| Endpoint | Use | Important parameters / notes | Status |
|---|---|---|---|
| `https://api.open-meteo.com/v1/forecast` | Forecast and supported recent past | Coordinates, variable lists, forecast horizon, optional model, timezone, units, output format; forecasts default to 7 and can be requested up to 16 days; `past_days` is documented up to 92 | Verified |
| `https://archive-api.open-meteo.com/v1/archive` | Historical reanalysis | Coordinates, `start_date`, `end_date`, variable lists, model, timezone, units, output format | Verified |
| `https://customer-api.open-meteo.com/v1/...` | Paid customer access | Customer host and API key are used for paid subscription resources; endpoint availability differs by plan | Verified |

### Access Requirements

The official [Pricing page](https://open-meteo.com/en/pricing) lists Historical Weather API in the Free/Open-Access column and publishes limits of 600 calls/minute, 5,000/hour, 10,000/day and 300,000/month. The [Terms of Use](https://open-meteo.com/en/terms) specify free API use is strictly non-commercial, define examples including personal learning and public/non-profit work, apply limits per IP address and application, and reserve the right to block misuse. Paid subscriptions provide a commercial-use license and a customer endpoint; plan availability differs (Historical Weather is listed for Professional and Enterprise, not Standard). These distinctions do not imply this non-commercial MVP requires a paid subscription. Service access terms are separate from the returned-data license: the data is CC BY 4.0, requiring attribution and indication of modifications. **Official terms/limits reviewed 2026-12-20.** Local MVP connectivity and the three-location workload were exercised; the estimated 36-partition workload comparison is planning evidence only. Retries and other applications using the same IP/application add usage. Public redistribution, including any combined weather/OSM derivative, requires a separate release-time review.

#### Free/Open-Access Workload Estimate (Planning Only)

The user-reported observed cost was `1.7142857` units per 30-day single-city request. Applying that cost to 36 monthly partitions gives approximately `61.71` units and `1.37 MB` estimated raw JSON. Compared with the published Free/Open-Access limits, this is approximately 10.3% of the per-minute limit, 1.2% of the hourly limit, 0.6% of the daily limit and 0.02% of the monthly limit (the comparison assumes the reported cost units map to quota accounting as expected). This is a planning estimate, not a guarantee: retries and other applications sharing the IP/application add usage, and actual end-to-end one-year workload/repeatability is not established by three locations over one month. Review official [pricing](https://open-meteo.com/en/pricing) and [terms](https://open-meteo.com/en/terms) before a changed workload or public release.

### Geographic Coverage

The documentation describes global ERA5, ERA5-Land and ECMWF IFS historical datasets, and global forecast models. This makes Vietnam a documented covered region, but does not prove point-specific availability for chosen variables or coordinates. Grid resolution varies: documented historical examples include ERA5 0.25 degrees (~25 km), ERA5-Land 0.1 degrees (~11 km), and IFS ~9 km; forecast models vary by region/model and are not a station-level observation. The service may select a suitable model-grid cell using elevation/cell-selection logic; persist requested and returned coordinates and elevation. No administrative-boundary clipping is needed for point requests, but selected points must be checked against the agreed city boundaries. **Status: Verified** for global datasets and documented grid behavior; **Pending Technical Validation** for MVP points and variable coverage.

### Temporal Coverage

Forecast API supports up to 16 days ahead and limited recent past parameters. Historical documentation lists ERA5 from 1940, ERA5-Land from 1950 and IFS from 2017, with hourly resolution ([Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api)). These are modeled/reanalysis series, not direct station observations. Select and pin a consistent model for the baseline one-year hourly analysis; avoid silent model mixing. **Status: Verified** for documentation coverage; **Pending Technical Validation** for exact requested period/variable availability.

### Update Frequency and Latency

Forecast refresh cadence depends on the underlying model and provider. The [model updates page](https://open-meteo.com/en/docs/model-updates) says models are typically updated every few hours and distributed servers can be eventually consistent; it recommends waiting 10 minutes after an update. That same page's historical model table lists IFS updates every six hours with no delay, ERA5/ERA5-Land daily with a five-day delay, and IFS assimilation daily with a two-day delay. These are documented characteristics, not a project SLA. **Status: Verified** for published model schedule; **Pending Technical Validation** for observed freshness.

### Data Formats

JSON is the preferred raw preservation format; API docs also expose CSV and XLSX downloads. Format and response shape vary for multiple coordinates (JSON list vs tabular `location_id`). Persist exact request parameters, URL sans secrets, retrieval timestamp, response headers/status, returned coordinates/elevation, units, timezone/UTC offset and model metadata. **Status: Verified** for documented formats/shape; **Pending Technical Validation** for actual payload and headers.

### Licensing and Usage Restrictions

| Topic | Finding | Status |
|---|---|---|
| Data license | API data from free and paid subscriptions are provided under CC BY 4.0; attribution and modification indication are required | Verified — [license](https://open-meteo.com/en/license), [Terms](https://open-meteo.com/en/terms) |
| API service terms | Free API is non-commercial and subject to call limits/service terms; these govern service access separately from the CC BY data license | Verified — [Terms](https://open-meteo.com/en/terms) |
| Public historical access | Historical Weather API is listed for Free/Open-Access; user-run smoke, monthly and three-location samples were accepted, without an uptime guarantee | Verified — [Pricing](https://open-meteo.com/en/pricing); local MVP validation recorded in DE-003 |
| Paid access | Paid customer endpoint grants commercial-use service license; Historical Weather is not listed for Standard, but is for Professional/Enterprise | Verified — [Pricing](https://open-meteo.com/en/pricing) |
| Redistribution | CC BY permits sharing/adaptation with attribution, but service terms, upstream dataset terms, and response-specific metadata still need review | Partially Verified; Pending License Review for intended publication |
| Commercial use | Free API service is non-commercial; the data license alone does not grant commercial API service access | Verified — [Terms](https://open-meteo.com/en/terms), [Pricing](https://open-meteo.com/en/pricing) |
| Combined derivatives | For any public release combining Open-Meteo CC BY 4.0 data with OSM ODbL data, perform a separate release-time license and attribution review | Pending release-time review |

### Data Quality Risks

- Reanalysis values are model estimates and may not represent local observations; resolution can smooth urban microclimates.
- Missing values, variable availability, units, response schema, and server/model updates must be checked and versioned.
- Automatic `best_match` can combine or change model selection; explicit model selection is preferred for stable historical comparisons.
- Requested coordinates can map to different model-grid coordinates/elevation; retain both and do not imply station precision.
- Timezone settings and daylight-saving handling affect timestamps; standardize storage time and preserve source timezone/offset.
- Historical model revisions, latency and server eventual consistency can alter a re-fetch; snapshot raw responses and extraction time.
- API outages, rate limits, access-plan changes and no free-tier uptime guarantee can interrupt collection.

Risk identification: **Partially Verified** (service docs support model/grid/terms risks; completeness, schema drift frequency, and actual service reliability for this project remain untested).

### Recommended Ingestion Strategy

1. Keep the baseline scope as a proposed one-year hourly backfill for the three MVP cities, pending DE-003/DE-006 decisions; request only approved variables and a pinned historical model.
2. Store each raw JSON response immutably with request parameters, source URL, request/extraction UTC timestamp, HTTP metadata, endpoint, model, units, timezone and returned coordinates/elevation. Exclude API keys from logs and manifests.
3. Use deterministic request parameter manifests and bounded date windows; account for quota costs using the provider's call calculation, add conservative pacing/retry with backoff, and record 429/errors rather than silently skipping periods.
4. Separate historical and forecast records and model identifiers. Re-fetch a controlled recent overlap for reconciliation; make backfills idempotent by location/model/variable/time and preserve changed raw snapshots.
5. Validate requested versus returned location, expected timestamps, null rates, units, timezone and variable arrays before transformation. No production cadence is selected by this registry.

Status: **Validated for local non-commercial MVP scope** (DE-003 user-run smoke, monthly and three-location sample evidence). Full one-year workload and public redistribution remain outside this closure; no raw payload is committed.

### Verification Status

| Claim area | Status | Evidence / next action |
|---|---|---|
| Endpoint, parameters, formats | Verified | Official endpoint documentation and user-run local MVP samples recorded in DE-003 |
| Published free-service limits and plan availability | Verified | [Terms](https://open-meteo.com/en/terms) and [pricing](https://open-meteo.com/en/pricing), reviewed 2026-12-20; 36-partition cost comparison is an estimate, not full-year workload proof |
| Global model coverage and resolution | Verified | [Historical API](https://open-meteo.com/en/docs/historical-weather-api) and [Forecast API](https://open-meteo.com/en/docs) reviewed; test three MVP coordinates and selected fields |
| Live availability and actual output for local MVP samples | Verified from user-run evidence | DE-003 records accepted smoke, monthly and three-location runs; raw response content remains local |
| Provider-confirmed model metadata | Limitation | `provider_confirmed_model` remained `null` on all reported live runs; requested ERA5 is not provider confirmation |
| Public redistribution and combined-source licensing | Pending release-time review | Recheck CC BY attribution/modification notice and ODbL implications before any public release |
| Intended public/commercial derivative use | Pending License Review | Review selected upstream model terms and publication scenario |

## 6. SRC-002 - Geofabrik / OpenStreetMap

### Source Identity

| Field | Value | Status |
|---|---|---|
| Source ID | SRC-002 | Verified |
| Source name / provider | Geofabrik OpenStreetMap regional extracts; source data created by OpenStreetMap contributors | Verified |
| Source Owner | Project Data Engineering Owner (role); OSM data maintained by contributors and extracts processed by Geofabrik | Verified |
| Last Reviewed | 2026-12-17 | Verified |
| Next Review Trigger | Geofabrik product/checksum/update changes, OSM license changes, repeated download/update failures, or before public redistribution | Verified |
| Official website | [Geofabrik Vietnam download page](https://download.geofabrik.de/asia/vietnam.html) | Verified |
| Official documentation | [Technical details](https://download.geofabrik.de/technical.html), [OSM copyright/licensing](https://www.openstreetmap.org/copyright) | Verified |
| Category | Geospatial vector data | Verified |
| Intended use | Candidate context layers for the Vietnam MVP, particularly the baseline's selected boundaries, parks and hydrography | Partially Verified (layers and usefulness require inspection) |

### Data Categories

The Vietnam regional extract is derived from OSM features and can be processed as full OSM objects (PBF) or selected thematic GIS layers. Selected attributes/layers depend on format. The project has not yet selected exact feature tags or validated the extract schema. **Status: Verified** for product types; **Pending Technical Validation** for MVP layer fit.

### Available File Formats

| Format / file | Characteristics | Status |
|---|---|---|
| `.osm.pbf` | Public Vietnam extract; Geofabrik describes PBF as exchange format containing regional OSM data/metadata but not edit history | Verified — [technical details](https://download.geofabrik.de/technical.html), [Vietnam page](https://download.geofabrik.de/asia/vietnam.html) |
| `.shp.zip` | Selected features and attributes split into shapefile layers; not complete OSM | Verified — [technical details](https://download.geofabrik.de/technical.html), [Vietnam page](https://download.geofabrik.de/asia/vietnam.html) |
| `.gpkg.zip` | Selected GIS layers in GeoPackage, described on Vietnam page as same selection as shapefile in a modern format | Verified — [Vietnam page](https://download.geofabrik.de/asia/vietnam.html) |
| `.osc.gz` | Change/diff files between Geofabrik regional extracts, usable by supported update tools | Verified — [Geofabrik technical details](https://download.geofabrik.de/technical.html) |
| `.geojson`, `.kml`, `.poly` | Boundary/extent support files; extract polygons are not necessarily official country boundaries | Verified — [Vietnam page](https://download.geofabrik.de/asia/vietnam.html), [technical details](https://download.geofabrik.de/technical.html) |
| `.osh.pbf` | Public page says history extract is restricted/internal; not part of public download candidate | Verified — [Vietnam page](https://download.geofabrik.de/asia/vietnam.html) |

Current Vietnam page size observations, checked **2026-12-17** at [Geofabrik Vietnam download page](https://download.geofabrik.de/asia/vietnam.html). Values are displayed approximate sizes and may change; they were not measured locally and no dataset was downloaded. Status: **Verified as page observation; actual transfer size pending technical validation.**

| Product | Displayed size | Observation date | Verification status |
|---|---:|---|---|
| `vietnam-latest.osm.pbf` | 320 MB | 2026-12-17 | Verified on official page; not downloaded |
| `vietnam-latest-free.shp.zip` | 700 MB | 2026-12-17 | Verified on official page; not downloaded |
| `vietnam-latest-free.gpkg.zip` | 718 MB | 2026-12-17 | Verified on official page; not downloaded |
| `vietnam-shortbread-1.0.mbtiles` (vector tile package) | 671 MB | 2026-12-17 | Verified on official page; experimental product; not downloaded |

Subsequent user-run validation on **2026-12-20** measured a timestamped PBF snapshot at 335,960,322 bytes (approximately 320.4 MB as reported); this is a local file measurement and is separate from the older rounded latest-file page observation above. Checksum and readability evidence is recorded in [DE-004 validation](de-004-validation.md). The file remains local and Git-ignored.

PBF is the preferred raw archival candidate because it retains broader OSM object structures than selected GIS exports; GeoPackage may be easier for initial layer inspection. The local DE-004 sample was readable; choose final storage/analysis format after DE-005 profiling and resource assessment. Public extracts omit `user`, `uid`, and `changeset` contributor metadata; they do not preserve full contributor history. **Status: Verified** for format properties and basic sample readability.

### Access Requirements

The Vietnam page offers public direct downloads without login for public extracts. It lists PBF, shapefile and GeoPackage products, an experimental vector tile package, `.md5` files beside timestamped PBF snapshots, and `.osc.gz` updates ([Vietnam page](https://download.geofabrik.de/asia/vietnam.html)). No API key requirement is documented for public files. The public download terms, fair-use expectations, and availability commitment are not fully specified on the reviewed technical page; verify before setting operational guarantees. **Status: Partially Verified** for access method; **Pending Technical Validation** for successful download/tool compatibility.

### Geographic Coverage

The regional Vietnam extract is intended to represent OSM data for the named region, but Geofabrik says extract polygons may be simplified/hand-drawn and can include neighboring areas; ways/multipolygon relations crossing boundaries can extend beyond the clipping polygon. It is not an authoritative administrative boundary. Filter to the project's approved Vietnam/city boundary dataset and validate edge features before spatial analysis. Extracts can include regional data outside the intended administrative area. **Status: Verified** for these limitations; **Pending Technical Validation** for actual coverage.

### Temporal Coverage

Latest extracts represent a current snapshot; timestamped older snapshots appear in the directory index but Geofabrik states older files are kept only for a while and may be deleted. Public PBF does not include historical edit history. `.osc.gz` diffs allow incremental update from a previous extract but are deltas, not standalone snapshots. **Status: Verified** for documentation; **Pending Technical Validation** for version retention and reproducible update chain.

### Update Frequency and Latency

Geofabrik states its source planet replication/extract process runs once a day (around 21:00 CET); country PBF/GIS files are refreshed as part of that process, but exact publication time varies. The Vietnam page displays a last-modified time and the approximate timestamp of included OSM data; those values change. Treat published cadence as approximate and record the actual file timestamp and OSM data timestamp from each manifest. **Status: Verified** for documented daily process; **Pending Technical Validation** for observed Vietnam publication latency.

### Data Integrity and Checksums

The Vietnam page lists MD5 sidecars for PBF snapshots ([Vietnam page](https://download.geofabrik.de/asia/vietnam.html)). In user-run DE-004 validation dated 2026-12-20, the local snapshot `vietnam-261219.osm.pbf` measured 335,960,322 bytes; local MD5 exactly matched the reported `vietnam-latest.osm.pbf.md5` value, and local SHA-256 was recorded. Read-only DuckDB `spatial` / `ST_ReadOSM()` inspection succeeded. MD5 detects accidental transfer corruption but is not a modern cryptographic authenticity guarantee. For later snapshots, continue recording source URL, filename, fetch time, byte size, provider timestamp, published checksum and local SHA-256. Full layer/schema profiling remains for DE-005. Detailed evidence: [DE-004 validation report](de-004-validation.md).

### Licensing and Usage Restrictions

| Topic | Finding | Status |
|---|---|---|
| Data license | OSM data is licensed under ODbL 1.0; Geofabrik identifies ODbL 1.0 | Verified — [OSM copyright](https://www.openstreetmap.org/copyright), [Geofabrik Vietnam page](https://download.geofabrik.de/asia/vietnam.html) |
| Download service terms | Geofabrik distributes public regional extracts; operational download conditions/guarantees need review separately from ODbL | Partially Verified |
| Attribution | Public use requires OSM attribution and making the ODbL available; retain notices and source/version metadata — [OSM copyright](https://www.openstreetmap.org/copyright) | Verified |
| Redistribution | ODbL permits sharing/adaptation subject to attribution, share-alike and other license duties | Verified at summary level; review full legal text for the use case |
| Derivative database | Public use of an adapted database can trigger share-alike; whether a combined weather+OSM database is an adapted database or collective database depends on structure/use | Pending License Review |
| Commercial use | ODbL does not itself prohibit commercial use, but obligations still apply; Geofabrik's free public extract is not thereby unrestricted under other terms | Partially Verified; Pending License Review for product scenario |

The ODbL summary is explanatory, not the license text. Obtain legal review before public distribution of a combined or transformed database. Keep weather and OSM provenance/licensing separable in metadata and assess database structure before distribution.

### Data Quality Risks

- OSM completeness, positional accuracy, freshness and tagging vary by place and contributor; absence of a feature does not prove it does not exist.
- Duplicate/overlapping features, geometry validity issues, incomplete tags, inconsistent classifications and relation/member handling require profiling.
- The Geofabrik country extract boundary is not necessarily an official administrative boundary and may include cross-boundary geometries.
- PBF preserves OSM structure but public file omits contributor IDs/history; GIS extracts select layers and attributes and are lossy relative to full OSM.
- Change files can contain changes due to OSM edits and Geofabrik clip-boundary changes; missed or out-of-order diffs can corrupt local state.
- Files are large relative to initial MVP scope; interrupted transfers, archive corruption, checksum mismatch and limited disk/RAM are operational risks.
- Schema/tag conventions and provider processing can change; availability and historical file retention are not guaranteed by the reviewed documentation.

Risk identification: **Partially Verified** (DE-004 verifies one local snapshot's sidecar match and basic readability; documentation confirms format, boundary and metadata caveats; completeness, tag/schema quality, geometry validity and coverage suitability require DE-005/DE-007).

### Recommended Ingestion Strategy

1. The Vietnam PBF is validated as a readable local snapshot candidate when preserving OSM structures is required; use GeoPackage as a convenience/inspection alternative only after layer and schema needs are confirmed in DE-005.
2. Record exact timestamped snapshot URL, `Last-Modified`/provider timestamp, file size, source extent, fetch time, published MD5, locally calculated SHA-256, and validation outcome in a manifest.
3. Download to a temporary path, verify published MD5, compute SHA-256, validate PBF readability, then atomically promote to the raw snapshot area. Keep prior known-good snapshots for rollback within storage limits.
4. For incremental updates, apply `.osc.gz` files sequentially to a known base and record sequence, timestamps, checksums, tool/version and completion state. Never advance the checkpoint until validation succeeds.
5. If an update fails, discard the partial derived state and rebuild from the last verified snapshot (or obtain a fresh timestamped full snapshot), replaying only a documented contiguous diff chain. Preserve raw snapshots and diffs for audit/recovery.
6. Profile tags, geometry, coordinate reference system, feature counts, and boundary leakage before selecting layers for PostGIS. Define project AOI separately from the extract polygon.

Status: **Done for basic local non-commercial MVP validation**. User-run DE-004 evidence confirms one file download, exact published MD5 match, local SHA-256 and successful read-only PBF inspection. Raw file remains local and Git-ignored; detailed profiling and public redistribution approval remain pending.

### Verification Status

| Claim area | Status | Evidence / next action |
|---|---|---|
| Public formats, displayed sizes (2026-12-17), and MD5 sidecar listings | Verified as official page observations | [Vietnam page](https://download.geofabrik.de/asia/vietnam.html); files not downloaded; validate in DE-004 |
| Extract boundaries, format limitations, incremental `.osc.gz` support | Verified | [Geofabrik technical details](https://download.geofabrik.de/technical.html); inspect actual extent/update chain in DE-004 |
| Daily provider process | Verified | [Geofabrik technical details](https://download.geofabrik.de/technical.html); measure observed publication latency in DE-004 |
| User-run download/access and file integrity for one snapshot | Verified for local sample | [DE-004 report](de-004-validation.md): exact MD5 sidecar match, SHA-256 recorded, read-only `ST_ReadOSM()` succeeded; PBF remains local and ignored |
| Full layer/tag schema, geometry validity and project coverage suitability | Pending Assessment | DE-005/DE-007: profile layers and determine suitable analytical/join scope |
| ODbL obligations for combined public derivative | Pending License Review | Review full ODbL text against chosen database structure and distribution plan |

### Future Source Registry (Deferred Scope)

These sources appear in existing project scope but are not assessed by DE-002. Rows record existing category/status only and do not imply verification or approval.

| ID | Source | Intended data category | Project status | DE-002 disposition |
|---|---|---|---|---|
| SRC-003 | WorldPop | Population distribution | Planned | Deferred |
| SRC-004 | OpenAQ | Air quality observations | Conditional | Pending Assessment |
| SRC-005 | NASA FIRMS | Satellite thermal anomalies / fire detections | Conditional | Pending Assessment |
| SRC-006 | Copernicus | Earth observation data | Future Extension | Future Extension |

## 7. Cross-Source Integration Considerations

| Concern | Registry guidance | Status |
|---|---|---|
| Spatial alignment | Open-Meteo provides point/model-grid weather values; OSM contains vector geometries. Store requested point separately from returned model cell. Project an appropriate local CRS for distance/area operations and retain source CRS metadata; do not infer that grid values are street/block observations. | Partially Verified; join test pending DE-007 |
| Coordinate reference systems | API coordinates are WGS84 latitude/longitude. Confirm CRS encoded by each Geofabrik format and normalize explicitly; do not assume without reading metadata. | Verified for API coordinate convention; Pending Technical Validation for downloaded files |
| Timezone management | Store normalized UTC instants plus source timezone/offset and requested city-local date. Avoid combining local daily buckets with UTC timestamps without explicit conversion. Historical API notes DST behavior; Vietnam currently uses one standard offset, but preserve source metadata regardless. | Partially Verified; test payload in DE-003 |
| Data provenance | Carry source ID, provider, endpoint/file URL, model/snapshot version, retrieval time, request parameters, checksums, license, transformation version, and quality status to derived outputs. | Project recommendation; implementation pending |
| License compatibility | CC BY 4.0 weather data and ODbL 1.0 OSM data have distinct attribution and downstream conditions. A combined database's legal classification is not decided here. Preserve separable source datasets and metadata; review before public release. | Pending License Review |

## 8. Source Approval Matrix

| Source | Decision | Rationale | Conditions to advance |
|---|---|---|---|
| SRC-001 Open-Meteo | **Conditional** | Local non-commercial MVP smoke, monthly and three-location samples passed; official free limits and service/data license distinctions are documented. `provider_confirmed_model` remained null. No claim of one-year workload validation or public redistribution approval. | Revisit if service terms, plan rules or model/schema change; assess one-year workload when proposed; perform separate attribution and license review before public release. |
| SRC-002 Geofabrik / OSM | **Conditional** | One local Vietnam PBF snapshot passed user-run MD5 and basic readability checks; OSM quality varies, extract bounds are not authoritative, files are sizable, detailed profiling remains, and ODbL derivative obligations need review. | DE-005 profiles target layers/coverage; DE-007 decides spatial integration; separate release-time licensing review is required before public redistribution. |

Neither source is approved for production/public redistribution by this registry. Approval remains conditional in line with the Sprint 0 baseline gate.

## 9. Outstanding Risks and Open Questions

1. Can the published Free/Open-Access limits and estimated fractional call accounting support a future full-year/repeated workload? Historical endpoint availability and current sample access are verified; a full-year workload has not been run, and no paid subscription is presumed necessary for non-commercial use.
2. Which exact weather model and variables support stable, comparable hourly data for the three MVP cities, and what are the actual requested/returned coordinates?
3. Are hourly model-grid weather values methodologically suitable for the intended urban-scale spatial comparison with selected OSM features?
4. Which Geofabrik format and OSM tags/layers meet baseline requirements, and can local hardware handle the selected extract and replay approach?
5. What exact CC BY 4.0 attribution/modification and ODbL duties apply to any combined public weather/OSM release? Requires separate release-time, use-case-specific review.
6. What is the practical publication latency and retention window for timestamped Vietnam snapshots and `.osc.gz` diffs?
7. Which authoritative/approved project boundary will define Vietnam and the three cities? Geofabrik extract bounds are not that boundary.
8. How will source model revisions, schema changes and OSM diff gaps be detected and repaired?

## 10. References and Official Documentation

Checked 2026-12-17. Live pages may change; store access date alongside future technical evidence. Source governance owner is the Project Data Engineering Owner (role); review triggers are listed in Document Information and the source records.

### Open-Meteo

- [Weather Forecast API documentation](https://open-meteo.com/en/docs)
- [Historical Weather API documentation](https://open-meteo.com/en/docs/historical-weather-api)
- [Historical Forecast API documentation](https://open-meteo.com/en/docs/historical-forecast-api)
- [Terms of Use](https://open-meteo.com/en/terms)
- [Pricing and plan access](https://open-meteo.com/en/pricing)
- [Data license and attribution](https://open-meteo.com/en/license)
- [Model update timings](https://open-meteo.com/en/docs/model-updates)

### Geofabrik / OpenStreetMap

- [Geofabrik Vietnam download page](https://download.geofabrik.de/asia/vietnam.html)
- [Geofabrik technical details](https://download.geofabrik.de/technical.html)
- [OpenStreetMap copyright and licensing](https://www.openstreetmap.org/copyright)
- [ODbL 1.0 full legal text](https://opendatacommons.org/licenses/odbl/1-0/)
- [ODbL human-readable summary](https://opendatacommons.org/licenses/odbl/summary/)

### Project requirements

- [README](../README.md)
- [Project Backlog](backlog.md)
- [DE-004 validation report](de-004-validation.md)
- [Project Baseline v1.0](project-baseline-v1.0.pdf)

## 11. Change Log

| Version | Date | Description |
|---|---|---|
| 1.0 | 2026-12-17 | Initial evidence-based registry for Open-Meteo and Geofabrik/OSM; separates documentation review from technical validation and license review. |
| 1.1 | 2026-12-17 | Addressed revisions REV-001 through REV-005: clarified access versus data licensing, recorded Geofabrik page sizes, added deferred-source rows, evidence links, and role-based governance metadata. |
| 1.2 | 2026-12-20 | Recorded DE-003 local non-commercial MVP evidence, current Free/Open-Access limits and workload estimate; retained conditional source decisions and release-time combined-license review. |
| 1.3 | 2026-12-20 | Recorded user-run Vietnam PBF size, checksum and read-only readability evidence; retained SRC-002 Conditional and deferred detailed profiling/licensing decisions. |
