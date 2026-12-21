"""Single-command local pipeline orchestrator (DE-016).

Orchestrates:
  1. Watermark read & lookback window calculation
  2. Optional live fetch guard (ONLY when both --execute AND --fetch-live are passed)
  3. Silver Parquet build (scripts/build_silver_parquet.py)
  4. Gold dbt build (dbt build --project-dir dbt_project --profiles-dir dbt_project)
  5. Structured JSONL run log append in --execute mode (data/audit/pipeline_runs.jsonl)

Default mode is --dry-run (zero file writes, zero network calls).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.processing.incremental import compute_lookback_start

DEFAULT_WATERMARK_PATH = Path("data/silver/_state/weather_watermark.json")
DEFAULT_RUN_LOG_PATH = Path("data/audit/pipeline_runs.jsonl")


def read_watermark(watermark_path: Path) -> str | None:
    """Read watermark_utc from state JSON if present."""
    if not watermark_path.exists():
        return None
    payload = json.loads(watermark_path.read_text(encoding="utf-8"))
    return payload.get("watermark_utc")


def append_run_log(log_path: Path, entry: dict[str, Any]) -> None:
    """Append a single structured JSON line to the audit run log."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def run_step(name: str, cmd: list[str]) -> tuple[bool, float]:
    """Run a subprocess step with timing, streaming output on failure."""
    print(f"\n[STEP] {name}")
    print(f"  cmd: {' '.join(cmd)}")
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
    elapsed = round(time.perf_counter() - t0, 3)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr.rstrip(), file=sys.stderr)
        print(f"  [FAIL] {name} (exit={proc.returncode}, {elapsed}s)", file=sys.stderr)
        return False, elapsed
    print(f"  [OK] {name} ({elapsed}s)")
    return True, elapsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Single-command local pipeline orchestrator (dry-run by default)."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Plan and print steps without writing files or making API calls (default)",
    )
    mode.add_argument(
        "--execute",
        action="store_true",
        default=False,
        help="Execute Silver Parquet build, dbt build, and append run log",
    )
    parser.add_argument(
        "--fetch-live",
        action="store_true",
        default=False,
        help="Explicit opt-in for live API fetch (requires --execute; guarded)",
    )
    parser.add_argument(
        "--lookback-hours",
        type=int,
        default=48,
        help="Lookback window in hours for late-arriving data (default: 48)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=None,
        help="Optional YYYY-MM-DD override for reproducible dry-run/backfill plans",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Path to Bronze data directory (default: data)",
    )
    parser.add_argument(
        "--audit-summary",
        type=Path,
        default=Path("data/audit/de005_de007_summary.json"),
        help="Path to DE-005/DE-007 audit summary JSON",
    )
    parser.add_argument(
        "--watermark-path",
        type=Path,
        default=DEFAULT_WATERMARK_PATH,
        help="Path to Silver watermark JSON state file",
    )
    parser.add_argument(
        "--run-log-path",
        type=Path,
        default=DEFAULT_RUN_LOG_PATH,
        help="Path to pipeline JSONL run log (written only in --execute mode)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    execute = bool(args.execute)
    mode_label = "execute" if execute else "dry-run"
    run_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc)
    t_start = time.perf_counter()

    # Step 1: Read watermark & compute lookback window
    wm_before = read_watermark(args.watermark_path)
    lookback_start = compute_lookback_start(wm_before, args.lookback_hours)
    end_date = args.end_date or started_at.strftime("%Y-%m-%d")

    print(f"=== run_pipeline.py ({mode_label.upper()}) ===")
    print(f"Run ID:           {run_id}")
    print(f"Watermark before: {wm_before}")
    print(f"Lookback window:  {args.lookback_hours}h (start={lookback_start.isoformat() if lookback_start else None})")
    print(f"Target end date:  {end_date}")
    print(f"Fetch live flag:  {args.fetch_live}")

    status = "SUCCESS"
    failed_step: str | None = None
    exit_code = 0

    # Step 2: Optional live fetch guard
    if args.fetch_live and not execute:
        print(
            f"\n[STEP] Live Fetch (DRY-RUN PLAN)\n"
            f"  Computed window: [{lookback_start.isoformat() if lookback_start else 'NONE'}, {end_date}]\n"
            f"  Guarded: --fetch-live requires --execute. Zero network calls made."
        )
    elif args.fetch_live and execute:
        print(
            "\n[FAIL] Live fetch (--execute --fetch-live) is not wired directly into "
            "run_pipeline.py to preserve DQ-011 activation gates. Run the guarded "
            "ingestion script explicitly: python scripts/validate_open_meteo.py --help",
            file=sys.stderr,
        )
        status = "FAILED"
        failed_step = "live_fetch"
        exit_code = 2

    # Step 3: Build Silver Parquet
    if exit_code == 0:
        silver_cmd = [
            sys.executable,
            "scripts/build_silver_parquet.py",
            "--data-dir",
            str(args.data_dir),
            "--audit-summary",
            str(args.audit_summary),
            "--lookback-hours",
            str(args.lookback_hours),
            "--execute" if execute else "--dry-run",
        ]
        if execute:
            ok, _ = run_step("build_silver_parquet", silver_cmd)
            if not ok:
                status = "FAILED"
                failed_step = "build_silver_parquet"
                exit_code = 1
        else:
            print("\n[STEP] build_silver_parquet (DRY-RUN)")
            print(f"  would run: {' '.join(silver_cmd)}")

    # Step 4: dbt build (execute only)
    if exit_code == 0:
        dbt_cmd = [
            "dbt",
            "build",
            "--project-dir",
            "dbt_project",
            "--profiles-dir",
            "dbt_project",
        ]
        if execute:
            ok, _ = run_step("dbt_build", dbt_cmd)
            if not ok:
                status = "FAILED"
                failed_step = "dbt_build"
                exit_code = 1
        else:
            print("\n[STEP] dbt_build (DRY-RUN)")
            print(f"  would run: {' '.join(dbt_cmd)}")

    completed_at = datetime.now(timezone.utc)
    duration_seconds = round(time.perf_counter() - t_start, 3)
    wm_after = read_watermark(args.watermark_path) if execute else wm_before

    # Step 5: Append structured JSONL run log (execute only)
    if execute:
        log_entry = {
            "run_id": run_id,
            "mode": mode_label,
            "started_at_utc": started_at.isoformat(),
            "completed_at_utc": completed_at.isoformat(),
            "duration_seconds": duration_seconds,
            "watermark_before_utc": wm_before,
            "watermark_after_utc": wm_after,
            "lookback_start_utc": lookback_start.isoformat() if lookback_start else None,
            "fetch_live": bool(args.fetch_live),
            "status": status,
            "failed_step": failed_step,
        }
        append_run_log(args.run_log_path, log_entry)
        print(f"\n[LOG] Appended run record to {args.run_log_path} (status={status})")
    else:
        print(f"\nDry-run complete ({duration_seconds}s). Zero files written, zero API calls made.")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
