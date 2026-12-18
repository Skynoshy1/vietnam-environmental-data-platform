"""Dry-run request planner and DE-003 local runner entry point."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.planner import assert_gapless_non_overlapping, plan_phase
from src.utils.config import ConfigurationError, configuration_hash, load_project_config, load_yaml, validate_auxiliary_configs


def make_params(config: dict, plan) -> dict[str, str]:
    source = config["source"]
    return {
        "latitude": str(plan.latitude),
        "longitude": str(plan.longitude),
        "start_date": plan.start_date.isoformat(),
        "end_date": plan.end_date.isoformat(),
        "hourly": ",".join(config["variables"].keys()),
        "models": source["model"],
        "timezone": source["timezone"],
        **source["request_units"],
        "format": source["response_format"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(ROOT / "configs/open-meteo.yaml"))
    parser.add_argument("--retry-policy", default=str(ROOT / "configs/retry-policy.yaml"))
    parser.add_argument("--quality-rules", default=str(ROOT / "configs/data-quality-rules.yaml"))
    parser.add_argument("--error-catalog", default=str(ROOT / "configs/error-catalog.yaml"))
    parser.add_argument("--phase", choices=["smoke_test", "multi_location_test", "historical_backfill"], default="historical_backfill")
    parser.add_argument("--dry-run", action="store_true", help="Validate config and print plans; this is the default and never accesses the network")
    parser.add_argument("--execute-live", action="store_true", help="Reserved for Part 3; live extraction is intentionally unavailable in Part 1")
    args = parser.parse_args()
    if args.execute_live:
        parser.error("live extraction is not implemented in Part 1; explicit approval and Part 3 are required")
    try:
        config = load_project_config(args.config)
        retry = load_yaml(args.retry_policy, {"schema_version", "connect_timeout_seconds", "read_timeout_seconds", "execution_deadline_seconds", "max_retries", "base_delay_seconds", "backoff_multiplier", "jitter_enabled", "retryable_http_statuses", "respect_retry_after", "retryable_exception_names", "max_total_response_bytes", "pause_on_systemic_failure"})
        rules = load_yaml(args.quality_rules, {"schema_version", "policy_version", "null_policy", "rules"})
        catalog = load_yaml(args.error_catalog, {"schema_version", "errors"})
        validate_auxiliary_configs(retry, rules, catalog, set(config["variables"]))
        plans = plan_phase(config, args.phase)
        if args.phase == "historical_backfill":
            assert_gapless_non_overlapping(plans)
        records = []
        for plan in plans:
            params = make_params(config, plan)
            records.append({"phase": plan.phase, "partition_id": plan.logical_partition_id, "location_id": plan.location_id, "start_date": plan.start_date.isoformat(), "end_date": plan.end_date.isoformat(), "expected_timestamps": plan.expected_timestamps, "url": config["source"]["endpoint"] + "?" + urlencode(params)})
        print(json.dumps({"mode": "DRY_RUN", "network_accessed": False, "phase": args.phase, "partition_count": len(records), "expected_records": sum(item.expected_timestamps for item in plans), "config_sha256": configuration_hash(config), "plans": records}, indent=2))
        return 0
    except (ConfigurationError, ValueError, OSError) as exc:
        print(json.dumps({"mode": "DRY_RUN", "execution_status": "REJECTED_CONFIGURATION", "error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
