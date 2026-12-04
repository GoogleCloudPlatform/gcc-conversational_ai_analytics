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

"""Unit tests for the customer-agnostic cxas-log-router Cloud Function."""

import base64
from datetime import datetime, timezone
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import main  # noqa: E402


def _make_request(payload: dict, publish_time: str | None = None):
    encoded = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")
    envelope = {
        "message": {
            "data": encoded,
            "messageId": "msg-123",
            "publishTime": publish_time
            or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        },
        "subscription": "projects/demo-proj/subscriptions/ces-logs-router-push-sub",
    }
    req = MagicMock()
    req.get_json.return_value = envelope
    return req


def test_sanitize_token_rejects_traversal_and_sentinels():
    assert main.sanitize_call_id("CALL-12345_abc") == "CALL-12345_abc"
    assert main.sanitize_call_id("../etc/passwd") is None
    assert main.sanitize_call_id("__reserved__") is None
    assert main.sanitize_call_id("null") is None
    assert main.sanitize_call_id("none") is None
    assert main.sanitize_call_id("a/b/c") is None


def test_sanitize_session_id_supports_resource_names():
    res = "projects/my-proj/locations/us-central1/apps/app-1/sessions/sess-999"
    assert main.sanitize_session_id(res) == "sess-999"
    assert main.sanitize_session_id("bare-session-id") == "bare-session-id"
    assert main.sanitize_session_id("invalid/path/only") is None


def test_extract_correlation_id_ignores_tool_envelopes():
    payload = {
        "jsonPayload": {
            "diagnosticInfo": {
                "messages": [
                    {
                        "role": "agent",
                        "chunks": [
                            {
                                "toolCall": {"args": {"contextId": "WRONG_TOOL_ID"}},
                                "updatedVariables": {"conversationId": "CONV-777"},
                            }
                        ],
                    }
                ]
            }
        }
    }
    assert main.extract_correlation_id(payload) == "CONV-777"


def test_apply_turn_start_timestamp_promotes_earliest_message_event_time():
    payload = {
        "timestamp": "2026-10-01T12:01:00.000Z",
        "jsonPayload": {
            "diagnosticInfo": {
                "messages": [
                    {"role": "agent", "eventTime": "2026-10-01T12:00:12.500Z"},
                    {"role": "user", "eventTime": "2026-10-01T12:00:05.123456789Z"},
                ]
            }
        },
    }
    main.apply_turn_start_timestamp(payload)
    assert payload["timestamp"] == "2026-10-01T12:00:05.123456789Z"
    assert payload["originalTimestamp"] == "2026-10-01T12:01:00.000Z"


def test_process_stitches_and_publishes_to_single_enriched_topic():
    mock_doc = MagicMock()
    mock_doc.exists = False
    mock_doc_ref = MagicMock()
    mock_doc_ref.get.return_value = mock_doc

    mock_db = MagicMock()
    mock_db.collection.return_value.document.return_value = mock_doc_ref

    mock_future = MagicMock()
    mock_future.result.return_value = "published-id"
    mock_pub = MagicMock()
    mock_pub.topic_path.return_value = "projects/demo-proj/topics/ces-logs-enriched"
    mock_pub.publish.return_value = mock_future

    payload = {
        "timestamp": "2026-10-01T12:01:00Z",
        "labels": {"session_id": "sess-001", "location_id": "us-central1"},
        "jsonPayload": {
            "turnIndex": 1,
            "diagnosticInfo": {
                "messages": [
                    {
                        "role": "user",
                        "eventTime": "2026-10-01T12:00:01Z",
                        "chunks": [{"updatedVariables": {"contextId": "CALL-9001"}}],
                    }
                ]
            },
        },
    }

    with (
        patch.object(main, "PUBSUB_PROJECT", "demo-proj"),
        patch.object(main, "OUTPUT_PUBSUB_TOPIC", "ces-logs-enriched"),
        patch.object(main, "get_db", return_value=mock_db),
        patch.object(main, "get_publisher", return_value=mock_pub),
    ):
        body, status = main.process(_make_request(payload))

    assert status == 200
    assert "ces-logs-enriched" in body
    mock_doc_ref.create.assert_called_once()
    published_bytes = mock_pub.publish.call_args.kwargs["data"]
    published_json = json.loads(published_bytes.decode("utf-8"))
    assert published_json["external_call_id"] == "CALL-9001"
    assert published_json["timestamp"] == "2026-10-01T12:00:01Z"
    assert published_json["originalTimestamp"] == "2026-10-01T12:01:00Z"


def test_process_custom_enricher_fail_open():
    mock_future = MagicMock()
    mock_future.result.return_value = "published-id"
    mock_pub = MagicMock()
    mock_pub.topic_path.return_value = "projects/demo-proj/topics/ces-logs-enriched"
    mock_pub.publish.return_value = mock_future

    payload = {"labels": {"session_id": "sess-002"}, "jsonPayload": {"turnIndex": 1}}

    with (
        patch.object(main, "PUBSUB_PROJECT", "demo-proj"),
        patch.object(main, "OUTPUT_PUBSUB_TOPIC", "ces-logs-enriched"),
        patch.object(main, "get_db", return_value=None),
        patch.object(main, "get_publisher", return_value=mock_pub),
        patch.object(main, "custom_enricher", side_effect=RuntimeError("boom")),
    ):
        _, status = main.process(_make_request(payload))

    assert status == 200
    mock_pub.publish.assert_called_once()


def test_process_malformed_pubsub_message_returns_204():
    req = MagicMock()
    req.get_json.return_value = {
        "message": {"data": "not-valid-base64!!!", "messageId": "bad-1"},
        "subscription": "projects/demo-proj/subscriptions/sub",
    }
    _, status = main.process(req)
    assert status == 204
