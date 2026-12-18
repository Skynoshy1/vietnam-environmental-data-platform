"""Structured error records shared by operational and quality components."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any


def error_record(code: str, catalog: dict[str, Any], *, source_id: str = "SRC-001", batch_id: str | None = None, partition_id: str | None = None, rule_id: str | None = None, field: str | None = None, expected: Any = None, observed: Any = None, http_status: int | None = None, exception: BaseException | None = None, attempt_count: int | None = None, impact_scope: str = "UNDETERMINED", evidence_reference: str | None = None, retry_eligible: bool | None = None, recommended_action: str | None = None) -> dict[str, Any]:
    item = catalog["errors"].get(code)
    if item is None:
        code, item = "OP_APPLICATION", catalog["errors"]["OP_APPLICATION"]
    return {
        "error_id": str(uuid.uuid4()),
        "error_code": code,
        "error_name": item["name"],
        "error_type": item["category"],
        "category": item["category"],
        "rule_id": rule_id,
        "severity": item["severity"],
        "source_id": source_id,
        "batch_id": batch_id,
        "logical_partition_id": partition_id,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "affected_field": field,
        "expected_value": expected,
        "observed_value": observed,
        "http_status": http_status,
        "exception_type": type(exception).__name__ if exception else None,
        "attempt_count": attempt_count,
        "retry_eligibility": item["retryable"] if retry_eligible is None else retry_eligible,
        "impact_scope": impact_scope,
        "evidence_reference": evidence_reference,
        "root_cause_status": "UNDETERMINED",
        "resolution_status": "OPEN",
        "recommended_action": recommended_action,
    }
