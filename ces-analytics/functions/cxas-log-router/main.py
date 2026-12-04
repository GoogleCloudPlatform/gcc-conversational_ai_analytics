# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Lean, customer-agnostic in-flight log router for Google Cloud CES / CXAS.

Capabilities:
  1. Turn-start timestamp normalization: promotes the earliest message
     `eventTime` from `jsonPayload.diagnosticInfo.messages` to top-level
     `timestamp` (preserving the original log write time in `originalTimestamp`)
     so multi-platform timelines sort accurately.
  2. Config-driven correlation ID stitching: extracts an external telephony or
     chat correlation ID from configured JSON keys (`CORRELATION_ID_KEYS`),
     persists it write-once in Firestore (`session_mappings`, 24h TTL), and
     decorates subsequent turns in the same session with `external_call_id`
     using bounded Tier-1 in-thread polling and Tier-2 Pub/Sub 503 retries.
  3. Pluggable customer enrichment hook: invokes `custom_hooks.custom_enricher`
     fail-open so customers can add custom in-flight metadata cleanly.
  4. Single-topic forwarding: publishes the decorated payload to
     `OUTPUT_PUBSUB_TOPIC` for streaming into BigQuery via Pub/Sub BigQuery
     Subscription (no regional fan-out complexity).
"""

import base64
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import re
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from google.api_core import exceptions as gcp_exceptions
from google.cloud import firestore
from google.cloud import pubsub_v1

from custom_hooks import custom_enricher


class _FallbackAlreadyExists(Exception):
    pass


_raw_already_exists = getattr(gcp_exceptions, "AlreadyExists", None)
AlreadyExists = (
    _raw_already_exists
    if isinstance(_raw_already_exists, type)
    and issubclass(_raw_already_exists, BaseException)
    else _FallbackAlreadyExists
)


class _JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON for Cloud Logging ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
        }
        return json.dumps(entry)


def _configure_logger() -> logging.Logger:
    log = logging.getLogger("ces-log-router")
    log.setLevel(logging.INFO)
    if not any(getattr(h, "_ces_json_handler", False) for h in log.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(_JsonFormatter())
        handler._ces_json_handler = True
        log.handlers = [handler]
    log.propagate = False
    return log


logger = _configure_logger()

# Environment Configuration
PUBSUB_PROJECT = os.environ.get("PUBSUB_PROJECT", "").strip()
OUTPUT_PUBSUB_TOPIC = os.environ.get("OUTPUT_PUBSUB_TOPIC", "ces-logs-enriched").strip()
FIRESTORE_PROJECT = os.environ.get("FIRESTORE_PROJECT", PUBSUB_PROJECT).strip()
FIRESTORE_DATABASE = os.environ.get("FIRESTORE_DATABASE", "(default)").strip() or "(default)"
MAPPING_RETRY_MAX_AGE_SECONDS = float(
    os.environ.get("MAPPING_RETRY_MAX_AGE_SECONDS", "60.0")
)
FIRESTORE_RPC_TIMEOUT = float(os.environ.get("FIRESTORE_RPC_TIMEOUT", "4.0"))
PUBSUB_PUBLISH_TIMEOUT = float(os.environ.get("PUBSUB_PUBLISH_TIMEOUT", "10.0"))
TIER1_POLL_DELAYS = (0.35, 0.65)
MAX_EXTRACT_DEPTH = 16

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
_SESSION_RESOURCE_RE = re.compile(
    r"^projects/[A-Za-z0-9._:-]+/locations/[A-Za-z0-9._:-]+/"
    r"(?:(?:apps|agents)/[A-Za-z0-9._:-]+/)?sessions/([A-Za-z0-9._:-]{1,256})$"
)
_NANO_FRAC_RE = re.compile(r"(\.\d{6})\d+")
_SENTINEL_TOKENS = frozenset(
    {"null", "none", "nan", "undefined", "true", "false", "n/a", "na", "unknown"}
)


def _load_correlation_id_keys() -> Tuple[str, ...]:
    """Parse configured JSON correlation key list from CORRELATION_ID_KEYS."""
    raw = os.environ.get(
        "CORRELATION_ID_KEYS",
        '["contextId", "conversationId", "callId", "correlationId"]',
    )
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            cleaned = [
                str(k).strip().lower()
                for k in parsed
                if isinstance(k, str) and str(k).strip()
            ]
            if cleaned:
                return tuple(cleaned)
    except Exception as exc:
        logger.warning(f"Invalid CORRELATION_ID_KEYS JSON ({exc}); using defaults.")
    return ("contextid", "conversationid", "callid", "correlationid")


CORRELATION_ID_KEYS = _load_correlation_id_keys()


def _create_publisher_client():
    """Initialize PublisherClient with bounded flow control."""
    try:
        pubsub_types = getattr(pubsub_v1, "types", None)
        if pubsub_types is not None:
            flow_control = pubsub_types.PublishFlowControl(
                message_limit=500,
                byte_limit=50 * 1024 * 1024,
                limit_exceeded_behavior=pubsub_types.LimitExceededBehavior.BLOCK,
            )
            publisher_options = pubsub_types.PublisherOptions(
                flow_control=flow_control
            )
            return pubsub_v1.PublisherClient(publisher_options=publisher_options)
    except Exception as exc:
        logger.warning(f"Falling back to default PublisherClient: {exc}")
    return pubsub_v1.PublisherClient()


publisher = None
_publisher_lock = threading.Lock()


def get_publisher():
    """Lazily initialize and return the global Pub/Sub publisher client."""
    global publisher
    if publisher is not None:
        return publisher
    with _publisher_lock:
        if publisher is None:
            publisher = _create_publisher_client()
    return publisher


_db_lock = threading.Lock()
_db_initialized = False
db = None


def get_db():
    """Lazily initialize and return the global Firestore client."""
    global db, _db_initialized
    if _db_initialized:
        return db
    with _db_lock:
        if not _db_initialized:
            if FIRESTORE_PROJECT:
                try:
                    db = firestore.Client(
                        project=FIRESTORE_PROJECT,
                        database=FIRESTORE_DATABASE,
                    )
                except Exception as exc:
                    logger.error(f"Failed to initialize Firestore client: {exc}")
                    db = None
            _db_initialized = True
    return db


def sanitize_token(raw_val: Any, max_len: int = 128) -> Optional[str]:
    """Validate an identifier against a strict allowlist (CWE-22 mitigation)."""
    if not isinstance(raw_val, str):
        return None
    candidate = raw_val.strip()
    if not candidate or len(candidate) > max_len:
        return None
    if candidate.lower() in _SENTINEL_TOKENS:
        return None
    if candidate in (".", "..") or ".." in candidate:
        return None
    if candidate.startswith("__") and candidate.endswith("__"):
        return None
    if not _SAFE_ID_RE.match(candidate):
        return None
    return candidate


def sanitize_call_id(raw_id: Any) -> Optional[str]:
    """Validate an external correlation / call ID."""
    return sanitize_token(raw_id, max_len=128)


def sanitize_session_id(raw_session_id: Any) -> Optional[str]:
    """Normalize and validate session_id before Firestore document lookup."""
    if not isinstance(raw_session_id, str):
        return None
    candidate = raw_session_id.strip()
    if not candidate:
        return None
    if "/" in candidate:
        match = _SESSION_RESOURCE_RE.match(candidate)
        if not match:
            return None
        candidate = match.group(1)
    return sanitize_token(candidate, max_len=256)


def extract_correlation_id(
    obj: Any,
    keys: Optional[Tuple[str, ...]] = None,
    max_depth: int = MAX_EXTRACT_DEPTH,
) -> Optional[str]:
    """Recursively search the payload for the first configured correlation key.

    Uses per-dict breadth-first ordering (direct keys before nested dicts/lists)
    and skips JSON-RPC tool envelopes to prevent capturing unrelated tool IDs.
    """
    search_keys = keys if keys is not None else CORRELATION_ID_KEYS

    def _find_key(data: Any, target_key: str, depth: int = 0) -> Optional[str]:
        if depth > max_depth:
            return None
        if isinstance(data, dict):
            has_jsonrpc = any(
                isinstance(k, str) and k.lower() == "jsonrpc" for k in data
            )
            raw_name = data.get("name")
            is_tool_span = (
                isinstance(raw_name, str) and raw_name.strip().lower() == "tool"
            )
            if has_jsonrpc or is_tool_span:
                return None

            for k, v in data.items():
                if isinstance(k, str) and k.lower() == target_key:
                    if isinstance(v, (str, int)) and not isinstance(v, bool):
                        sanitized = sanitize_call_id(str(v))
                        if sanitized:
                            return sanitized

            for k, v in data.items():
                if isinstance(k, str) and k.lower() in ("toolcall", "toolresponse"):
                    continue
                if isinstance(v, (dict, list)):
                    res = _find_key(v, target_key, depth + 1)
                    if res:
                        return res
        elif isinstance(data, list):
            for item in data:
                if isinstance(item, (dict, list)):
                    res = _find_key(item, target_key, depth + 1)
                    if res:
                        return res
        return None

    for key in search_keys:
        found = _find_key(obj, key.lower())
        if found:
            return found
    return None


def parse_iso_utc(ts_str: Any) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    if not ts_str or not isinstance(ts_str, str):
        return None
    normalized = _NANO_FRAC_RE.sub(r"\1", ts_str.strip())
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def get_message_age_seconds(message: dict, payload: dict) -> Optional[float]:
    """Compute message age in seconds from Pub/Sub publishTime or log timestamp."""
    ts_str = (
        (
            (message.get("publishTime") or message.get("publish_time"))
            if isinstance(message, dict)
            else None
        )
        or (payload.get("receiveTimestamp") if isinstance(payload, dict) else None)
        or (payload.get("timestamp") if isinstance(payload, dict) else None)
    )
    published_at = parse_iso_utc(ts_str)
    if published_at is None:
        return None
    return max(0.0, (datetime.now(timezone.utc) - published_at).total_seconds())


def extract_turn_index(payload: dict) -> Optional[int]:
    """Extract integer jsonPayload.turnIndex if present."""
    json_payload = payload.get("jsonPayload")
    if not isinstance(json_payload, dict):
        return None
    raw_turn = json_payload.get("turnIndex")
    if raw_turn is None or isinstance(raw_turn, bool):
        return None
    try:
        return int(raw_turn)
    except (ValueError, TypeError):
        return None


def extract_turn_start_time(payload: dict) -> Optional[str]:
    """Return earliest eventTime string in jsonPayload.diagnosticInfo.messages."""
    json_payload = payload.get("jsonPayload")
    if not isinstance(json_payload, dict):
        return None
    diagnostic_info = json_payload.get("diagnosticInfo")
    if not isinstance(diagnostic_info, dict):
        return None
    messages = diagnostic_info.get("messages")
    if not isinstance(messages, list):
        return None

    earliest: Optional[Tuple[datetime, str]] = None
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        event_time = msg.get("eventTime")
        if not event_time or not isinstance(event_time, str):
            continue
        parsed = parse_iso_utc(event_time)
        if parsed is None:
            continue
        if earliest is None or parsed < earliest[0]:
            earliest = (parsed, event_time)
    return earliest[1] if earliest else None


def apply_turn_start_timestamp(payload: dict) -> None:
    """Replace top-level timestamp with true turn start time, preserving original."""
    turn_start = extract_turn_start_time(payload)
    if not turn_start:
        return
    if "originalTimestamp" not in payload and payload.get("timestamp"):
        payload["originalTimestamp"] = payload.get("timestamp")
    payload["timestamp"] = turn_start


def process(request):
    """Cloud Function Gen2 HTTP entrypoint for Pub/Sub push subscriptions."""
    request_json = request.get_json(silent=True)
    if not isinstance(request_json, dict):
        logger.warning("Received request with empty or non-object body.")
        return "Bad Request: Empty Body", 400

    message = request_json.get("message")
    if not isinstance(message, dict):
        logger.warning("Invalid Pub/Sub push envelope: missing 'message'.")
        return "Bad Request: Invalid Envelope", 400

    is_pubsub_push = bool(
        message.get("messageId")
        or message.get("message_id")
        or request_json.get("subscription")
    )
    msg_id = str(message.get("messageId") or message.get("message_id") or "unknown")[
        :128
    ]

    raw_b64 = message.get("data")
    if not isinstance(raw_b64, str) or not raw_b64:
        logger.error(f"Malformed Pub/Sub envelope data (messageId={msg_id})")
        return ("Dropped malformed Pub/Sub payload", 204) if is_pubsub_push else (
            "Bad Request: Missing Data",
            400,
        )

    try:
        raw_data = base64.b64decode(raw_b64, validate=True).decode("utf-8")
        payload = json.loads(raw_data)
    except Exception as exc:
        logger.error(
            f"Failed to decode JSON payload (messageId={msg_id}, err={type(exc).__name__})"
        )
        return ("Dropped malformed Pub/Sub payload", 204) if is_pubsub_push else (
            "Bad Request: Invalid Payload",
            400,
        )

    if not isinstance(payload, dict):
        logger.error(f"Rejected non-object JSON payload (messageId={msg_id})")
        return ("Dropped malformed Pub/Sub payload", 204) if is_pubsub_push else (
            "Bad Request: Payload Must Be JSON Object",
            400,
        )

    # 1. Config-driven correlation ID extraction & Firestore write-once stitching
    raw_labels = payload.get("labels")
    raw_session_id = (
        raw_labels.get("session_id") if isinstance(raw_labels, dict) else None
    )
    session_id = sanitize_session_id(raw_session_id)

    db_client = get_db()
    session_state: Dict[str, Any] = {}
    session_doc_ref = None

    if session_id and db_client:
        correlation_id = extract_correlation_id(payload)
        turn_index = extract_turn_index(payload)
        age_seconds = get_message_age_seconds(message, payload)
        doc_ref = db_client.collection("session_mappings").document(session_id)
        session_doc_ref = doc_ref

        try:
            doc = doc_ref.get(timeout=FIRESTORE_RPC_TIMEOUT)
            doc_data = (doc.to_dict() or {}) if doc.exists else {}
            session_state = dict(doc_data)
            existing_call_id = sanitize_call_id(doc_data.get("external_call_id"))

            if existing_call_id:
                payload["external_call_id"] = existing_call_id
            elif correlation_id:
                expire_at = datetime.now(timezone.utc) + timedelta(hours=24)
                canonical_id = correlation_id
                if not doc.exists:
                    try:
                        doc_ref.create(
                            {
                                "external_call_id": correlation_id,
                                "expireAt": expire_at,
                            },
                            timeout=FIRESTORE_RPC_TIMEOUT,
                        )
                    except AlreadyExists:
                        raced_doc = doc_ref.get(timeout=FIRESTORE_RPC_TIMEOUT)
                        raced_data = (
                            (raced_doc.to_dict() or {}) if raced_doc.exists else {}
                        )
                        session_state = dict(raced_data)
                        raced_id = sanitize_call_id(raced_data.get("external_call_id"))
                        if raced_id:
                            canonical_id = raced_id
                        else:
                            doc_ref.set(
                                {
                                    "external_call_id": correlation_id,
                                    "no_call_id": False,
                                    "expireAt": expire_at,
                                },
                                merge=True,
                                timeout=FIRESTORE_RPC_TIMEOUT,
                            )
                else:
                    doc_ref.set(
                        {
                            "external_call_id": correlation_id,
                            "no_call_id": False,
                            "expireAt": expire_at,
                        },
                        merge=True,
                        timeout=FIRESTORE_RPC_TIMEOUT,
                    )
                payload["external_call_id"] = canonical_id
                session_state["external_call_id"] = canonical_id
            else:
                if turn_index == 1 and not doc_data.get("no_call_id"):
                    expire_at = datetime.now(timezone.utc) + timedelta(hours=24)
                    try:
                        doc_ref.set(
                            {"no_call_id": True, "expireAt": expire_at},
                            merge=True,
                            timeout=FIRESTORE_RPC_TIMEOUT,
                        )
                    except Exception as exc:
                        logger.warning(f"Failed setting no_call_id marker: {exc}")
                elif (
                    not doc_data.get("no_call_id")
                    and turn_index is not None
                    and turn_index >= 2
                    and age_seconds is not None
                    and age_seconds < MAPPING_RETRY_MAX_AGE_SECONDS
                ):
                    resolved = False
                    for delay in TIER1_POLL_DELAYS:
                        time.sleep(delay)
                        polled = doc_ref.get(timeout=FIRESTORE_RPC_TIMEOUT)
                        if polled.exists:
                            polled_data = polled.to_dict() or {}
                            session_state = dict(polled_data)
                            polled_id = sanitize_call_id(
                                polled_data.get("external_call_id")
                            )
                            if polled_id:
                                payload["external_call_id"] = polled_id
                                resolved = True
                                break
                            if polled_data.get("no_call_id"):
                                resolved = True
                                break
                    if not resolved:
                        refreshed_age = get_message_age_seconds(message, payload)
                        if (
                            refreshed_age is not None
                            and refreshed_age < MAPPING_RETRY_MAX_AGE_SECONDS
                        ):
                            return "Awaiting session mapping", 503
        except Exception as exc:
            logger.error(f"Firestore error for session {session_id}: {exc}")
            if correlation_id and "external_call_id" not in payload:
                payload["external_call_id"] = correlation_id
            if age_seconds is not None and age_seconds < MAPPING_RETRY_MAX_AGE_SECONDS:
                return "Transient Firestore error; retrying", 503
    else:
        # Even without Firestore, promote any correlation ID found in this turn
        direct_id = extract_correlation_id(payload)
        if direct_id:
            payload["external_call_id"] = direct_id

    # 2. Turn-start timestamp normalization (fail-open)
    try:
        apply_turn_start_timestamp(payload)
    except Exception as exc:
        logger.error(f"Failed to normalize turn start timestamp: {exc}")

    # 3. Customer-specific in-flight enrichment hook (fail-open)
    try:
        enriched, state_updates = custom_enricher(payload, dict(session_state))
        if isinstance(enriched, dict):
            payload = enriched
        if (
            isinstance(state_updates, dict)
            and state_updates
            and session_doc_ref is not None
        ):
            expire_at = datetime.now(timezone.utc) + timedelta(hours=24)
            state_updates.setdefault("expireAt", expire_at)
            session_doc_ref.set(
                state_updates, merge=True, timeout=FIRESTORE_RPC_TIMEOUT
            )
    except Exception as exc:
        logger.warning(f"custom_enricher failed (fail-open): {exc}")

    # 4. Forward decorated payload to the single enriched Pub/Sub topic
    if not PUBSUB_PROJECT or not OUTPUT_PUBSUB_TOPIC:
        logger.error("PUBSUB_PROJECT or OUTPUT_PUBSUB_TOPIC is not configured.")
        return "Internal Configuration Error", 500

    try:
        pub = get_publisher()
        topic_path = pub.topic_path(PUBSUB_PROJECT, OUTPUT_PUBSUB_TOPIC)
        message_bytes = json.dumps(payload).encode("utf-8")
        future = pub.publish(topic_path, data=message_bytes)
        future.result(timeout=PUBSUB_PUBLISH_TIMEOUT)
        return f"Routed to {OUTPUT_PUBSUB_TOPIC}", 200
    except Exception as exc:
        logger.error(f"Failed to publish to {OUTPUT_PUBSUB_TOPIC}: {exc}")
        return "Delivery Failure", 500
