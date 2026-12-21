# Operations Runbook (`DE-018`)

Concise incident-response guide for the local batch pipeline (`scripts/run_pipeline.py` + `VietnamEnvPipeline` Windows Task Scheduler).

## 1. Failure Scenarios & Recovery

| # | Scenario | Detection Signal | Automated / Design Behavior | Recovery Steps |
|---|---|---|---|---|
| 1 | Upstream API timeout / outage | HTTP timeout / 5xx during guarded Open-Meteo fetch | Bounded retry with backoff; existing `data/raw/active_pointers/` remain intact (no partial activation). | Re-run the guarded ingestion command after provider recovery; verify manifest & SHA-256 before promoting. |
| 2 | Coordinate drift `> 20 km` | `DQ-011` status = `FAIL` | Activation gate blocks snapshot promotion so downstream Silver/Gold models are protected. | Inspect `requested_coordinates` vs `returned_coordinates` in manifest; verify city config coordinates before retrying. |
| 3 | Late-arriving or revised weather data | Updated values inside recent hours | `48h` lookback window (`src/processing/incremental.py`) + dbt `delete+insert` (`lookback_days: 2`) replaces only the affected slice with **zero duplicates**. | Run `python scripts/run_pipeline.py --execute` to refresh Silver Parquet and Gold dbt marts idempotently. |
| 4 | `dbt test` failure (null / duplicate / out-of-range) | Non-zero exit from `dbt build` | `scripts/run_pipeline.py` fails fast and logs `status="FAILED"` with `failed_step="dbt_build"` in `data/audit/pipeline_runs.jsonl`. | Inspect the failing test in stdout/log, verify Silver Parquet inputs, fix root cause, and rerun `--execute`. |

## 2. PowerShell Check & Recovery Commands

```powershell
# Check Windows Scheduled Task status
Get-ScheduledTask -TaskName "VietnamEnvPipeline" | Select-Object TaskName, State
Get-ScheduledTaskInfo -TaskName "VietnamEnvPipeline"

# Manually trigger a safe dry-run (zero writes / zero API calls)
python scripts/run_pipeline.py --dry-run

# Manually run the local batch pipeline (Silver Parquet + Gold dbt + JSONL log)
python scripts/run_pipeline.py --execute

# Inspect the last 5 pipeline run records
Get-Content data/audit/pipeline_runs.jsonl -Tail 5
```

## 3. Source Licensing Note
`SRC-001` (Open-Meteo, CC BY 4.0) and `SRC-002` (Geofabrik/OSM, ODbL 1.0) remain **Conditional**. The local FastAPI server and Streamlit dashboard are strictly for local non-commercial MVP demonstration.
