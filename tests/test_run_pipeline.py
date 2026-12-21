"""Offline unit tests for scripts/run_pipeline.py (DE-016)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import run_pipeline


def test_dry_run_writes_no_files_and_computes_48h_lookback(
    tmp_path: Path, capsys
) -> None:
    wm_path = tmp_path / "weather_watermark.json"
    wm_path.write_text(
        json.dumps({"watermark_utc": "2025-01-30T23:00:00+00:00"}),
        encoding="utf-8",
    )
    run_log = tmp_path / "pipeline_runs.jsonl"

    exit_code = run_pipeline.main(
        [
            "--dry-run",
            "--end-date",
            "2025-02-01",
            "--watermark-path",
            str(wm_path),
            "--run-log-path",
            str(run_log),
        ]
    )
    out = capsys.readouterr().out
    assert exit_code == 0
    assert not run_log.exists()
    assert "2025-01-28T23:00:00+00:00" in out
    assert "Zero files written, zero API calls made." in out


def test_fetch_live_without_execute_is_guarded(tmp_path: Path, capsys) -> None:
    wm_path = tmp_path / "weather_watermark.json"
    wm_path.write_text(
        json.dumps({"watermark_utc": "2025-01-30T23:00:00+00:00"}),
        encoding="utf-8",
    )
    run_log = tmp_path / "pipeline_runs.jsonl"

    exit_code = run_pipeline.main(
        [
            "--fetch-live",
            "--end-date",
            "2025-02-01",
            "--watermark-path",
            str(wm_path),
            "--run-log-path",
            str(run_log),
        ]
    )
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Guarded: --fetch-live requires --execute" in out
    assert not run_log.exists()


def test_append_run_log_writes_valid_jsonl(tmp_path: Path) -> None:
    log_path = tmp_path / "audit" / "pipeline_runs.jsonl"
    entry = {
        "run_id": "test-run-1",
        "mode": "execute",
        "started_at_utc": "2025-02-01T00:00:00+00:00",
        "completed_at_utc": "2025-02-01T00:00:02+00:00",
        "duration_seconds": 2.0,
        "watermark_before_utc": "2025-01-30T23:00:00+00:00",
        "watermark_after_utc": "2025-01-30T23:00:00+00:00",
        "lookback_start_utc": "2025-01-28T23:00:00+00:00",
        "fetch_live": False,
        "status": "SUCCESS",
        "failed_step": None,
    }
    run_pipeline.append_run_log(log_path, entry)
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed == entry
