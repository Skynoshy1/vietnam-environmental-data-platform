"""Bounded Open-Meteo client. Use mocked sessions for offline verification."""
from __future__ import annotations

import random
import socket
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import requests


@dataclass
class CapturedResponse:
    body: bytes
    status_code: int
    headers: dict[str, str]
    elapsed_seconds: float
    attempts: list[dict[str, Any]]
    extracted_at: str


class RequestExecutionError(RuntimeError):
    def __init__(self, message: str, attempts: list[dict[str, Any]], error_evidence: dict[str, Any], *, execution_status: str, http_status: int | None):
        super().__init__(message)
        self.attempts = attempts
        self.error_evidence = error_evidence
        self.execution_status = execution_status
        self.http_status = http_status


class OpenMeteoClient:
    def __init__(self, endpoint: str, retry_policy: dict[str, Any], max_response_bytes: int, session: requests.Session | None = None, error_catalog: dict[str, Any] | None = None):
        if endpoint != "https://archive-api.open-meteo.com/v1/archive":
            raise ValueError("unapproved Open-Meteo endpoint")
        self.endpoint, self.policy = endpoint, retry_policy
        self.max_response_bytes = max_response_bytes
        self.session = session or requests.Session()
        self.error_catalog = error_catalog
        self._active_worker: threading.Thread | None = None

    def fetch(self, params: dict[str, Any]) -> CapturedResponse:
        started = time.monotonic()
        deadline = started + float(self.policy["execution_deadline_seconds"])
        attempts: list[dict[str, Any]] = []
        last_status: int | None = None
        max_attempts = int(self.policy["max_retries"]) + 1
        for attempt in range(1, max_attempts + 1):
            if self._active_worker is not None and self._active_worker.is_alive():
                return self._fail(
                    "previous HTTP worker is still alive; refusing to spawn a new request",
                    attempts,
                    "OP_READ_TIMEOUT",
                    "DEFERRED",
                    last_status,
                    cleanup_status="orphan_worker_alive_socket_cancel_unsupported",
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return self._fail("execution deadline exhausted", attempts, "OP_READ_TIMEOUT", "DEFERRED", last_status)
            attempt_started = time.monotonic()
            record: dict[str, Any] = {"attempt": attempt, "started_at": datetime.now(timezone.utc).isoformat(), "delay_seconds": 0.0, "http_status": None}
            outcome = self._request_bounded(params, min(float(self.policy["connect_timeout_seconds"]), remaining), min(float(self.policy["read_timeout_seconds"]), remaining), deadline)
            error, response = outcome.get("error"), outcome.get("response")
            if response:
                last_status = response["status_code"]
                record.update({"http_status": last_status, "response_headers": response["headers"]})
            if error is None and response and response["status_code"] == 200 and response["body"]:
                body = response["body"]
                if len(body) > self.max_response_bytes:
                    error = ValueError("response exceeded configured byte limit")
                else:
                    record.update({"outcome": "success", "bytes_received": len(body), "duration_seconds": time.monotonic() - attempt_started})
                    attempts.append(record)
                    return CapturedResponse(body, 200, response["headers"], time.monotonic() - started, attempts, datetime.now(timezone.utc).isoformat())
            if error is None and response and response["status_code"] == 200:
                error = requests.exceptions.ChunkedEncodingError("empty or incomplete HTTP 200 response body")
            status = response["status_code"] if response else None
            retry_after = self._retry_after(response["headers"].get("Retry-After")) if response else None
            retryable_status = status == 429 or status in self.policy.get("retryable_http_statuses", [])
            configured_exception_names = set(self.policy.get("retryable_exception_names", []))
            retryable_exception = (
                error is not None
                and not isinstance(error, requests.exceptions.SSLError)
                and any(cls.__name__ in configured_exception_names for cls in type(error).__mro__)
            )
            if retryable_status:
                record.update({"outcome": "retryable_http", "exception_type": None})
                error_code = "OP_HTTP_429" if status == 429 else "OP_HTTP_SERVER"
            elif error is not None:
                record.update({"outcome": "exception", "exception_type": type(error).__name__, "exception": str(error)})
                error_code = self._exception_code(error)
            else:
                record.update({"outcome": "http_rejected", "exception_type": None})
                error_code = "OP_HTTP_CLIENT" if status is not None and status < 500 else "OP_HTTP_SERVER"
            attempts.append(record)
            if not retryable_status and not retryable_exception:
                execution_status = "DEFERRED" if isinstance(error, TimeoutError) and time.monotonic() >= deadline else "FAILED"
                return self._fail(str(error or f"HTTP {status} rejected; only HTTP 200 is accepted"), attempts, error_code, execution_status, status, error, cleanup_status=outcome.get("cleanup_status"))
            if attempt >= max_attempts:
                return self._fail("retry attempts exhausted", attempts, error_code, "FAILED", status, error)
            try:
                self._wait(attempt, retry_after, deadline, record)
            except TimeoutError as exc:
                record["outcome"] = "deferred_deadline"
                record["defer_reason"] = str(exc)
                return self._fail(str(exc), attempts, error_code, "DEFERRED", status, error)
        return self._fail("retry loop ended unexpectedly", attempts, "OP_APPLICATION", "FAILED", last_status)

    def _request_bounded(self, params: dict[str, Any], connect_timeout: float, read_timeout: float, deadline: float) -> dict[str, Any]:
        """Run blocking I/O in a daemon worker; caller deadline is hard, cleanup is asynchronous."""
        result: dict[str, Any] = {}
        response_ref: dict[str, Any] = {}
        cancel_event = threading.Event()
        def worker() -> None:
            response = None
            try:
                response = self.session.get(self.endpoint, params=params, timeout=(connect_timeout, read_timeout), stream=True, allow_redirects=False, verify=True)
                response_ref["response"] = response
                headers = dict(response.headers)
                body = b""
                if response.status_code == 200:
                    chunks: list[bytes] = []
                    size = 0
                    for chunk in response.iter_content(chunk_size=65536):
                        if cancel_event.is_set():
                            raise TimeoutError("execution deadline exceeded during streaming response")
                        if chunk:
                            size += len(chunk)
                            if size > self.max_response_bytes:
                                raise ValueError("response exceeded configured byte limit")
                            chunks.append(chunk)
                    body = b"".join(chunks)
                result["response"] = {"status_code": response.status_code, "headers": headers, "body": body}
            except BaseException as exc:  # captured and classified on the caller thread
                result["error"] = exc
            finally:
                if response is not None:
                    try:
                        response.close()
                    except Exception:
                        pass
                result["completed_monotonic"] = time.monotonic()
        thread = threading.Thread(target=worker, daemon=True, name="open-meteo-request")
        self._active_worker = thread
        thread.start()
        thread.join(max(0.0, deadline - time.monotonic()))
        if thread.is_alive() or result.get("completed_monotonic", float("inf")) > deadline:
            cancel_event.set()
            response = response_ref.get("response")
            if response is not None:
                def close_response() -> None:
                    try:
                        response.close()
                    except Exception:
                        pass
                threading.Thread(target=close_response, daemon=True, name="open-meteo-response-cleanup").start()
            cleanup_status = "orphan_worker_alive_socket_cancel_unsupported" if thread.is_alive() else "cleanup_requested_async"
            if not thread.is_alive(): self._active_worker = None
            if response is not None:
                return {"error": TimeoutError("execution deadline exceeded during request or streaming response"), "response": {"status_code": response.status_code, "headers": dict(response.headers), "body": b""}, "cleanup_status": cleanup_status}
            return {"error": TimeoutError("execution deadline exceeded before response headers"), "cleanup_status": cleanup_status}
        self._active_worker = None
        return result

    def _wait(self, attempt: int, retry_after: float | None, deadline: float, record: dict[str, Any]) -> None:
        base = float(self.policy["base_delay_seconds"]) * float(self.policy["backoff_multiplier"]) ** (attempt - 1)
        jittered = random.uniform(0, base) if self.policy.get("jitter_enabled", False) else base
        delay = max(jittered, retry_after or 0.0)  # Retry-After is a floor, never reduced by jitter.
        record["delay_seconds"] = delay
        remaining = deadline - time.monotonic()
        if delay >= remaining:
            raise TimeoutError("required retry delay exceeds remaining execution deadline; deferred")
        time.sleep(delay)

    def _fail(self, message: str, attempts: list[dict[str, Any]], code: str, status: str, http_status: int | None, exc: BaseException | None = None, *, cleanup_status: str | None = None) -> Any:
        latest = attempts[-1] if attempts else {}
        evidence = {
            "error_id": str(uuid.uuid4()), "error_code": code, "category": "operational", "severity": "error",
            "timestamp_utc": datetime.now(timezone.utc).isoformat(), "http_status": http_status,
            "exception_type": type(exc).__name__ if exc else latest.get("exception_type"),
            "attempt_count": len(attempts), "retry_eligibility": latest.get("outcome") in {"retryable_http", "exception"},
            "execution_status": status, "response_received": http_status is not None,
            "attempts": [dict(item) for item in attempts], "root_cause_status": "UNDETERMINED", "resolution_status": "OPEN",
        }
        if cleanup_status is not None:
            evidence["cleanup_status"] = cleanup_status
        if self.error_catalog:
            item = self.error_catalog.get("errors", {}).get(code)
            if item:
                evidence.update({"error_name": item["name"], "severity": item["severity"]})
        raise RequestExecutionError(message, attempts, evidence, execution_status=status, http_status=http_status)

    @staticmethod
    def _exception_code(exc: BaseException) -> str:
        pending: list[BaseException] = [exc]
        seen: set[int] = set()
        while pending:
            current = pending.pop()
            if id(current) in seen:
                continue
            seen.add(id(current))
            if isinstance(current, socket.gaierror):
                return "OP_DNS_FAILURE"
            pending.extend(value for value in current.args if isinstance(value, BaseException))
            for nested in (current.__cause__, current.__context__, getattr(current, "reason", None)):
                if isinstance(nested, BaseException):
                    pending.append(nested)
        if isinstance(exc, requests.exceptions.SSLError): return "OP_TLS_FAILURE"
        if isinstance(exc, requests.exceptions.ConnectTimeout): return "OP_CONNECT_TIMEOUT"
        if isinstance(exc, (requests.exceptions.ReadTimeout, TimeoutError)): return "OP_READ_TIMEOUT"
        if isinstance(exc, requests.exceptions.ConnectionError): return "OP_CONNECTION_RESET"
        if isinstance(exc, requests.exceptions.ChunkedEncodingError): return "OP_EMPTY_RESPONSE" if "empty" in str(exc).lower() else "OP_READ_TIMEOUT"
        return "OP_APPLICATION"

    @staticmethod
    def _retry_after(value: str | None) -> float | None:
        if not value: return None
        try: return max(0.0, float(value))
        except ValueError:
            try:
                target = parsedate_to_datetime(value)
                if target.tzinfo is None: target = target.replace(tzinfo=timezone.utc)
                return max(0.0, (target - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError): return None
