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

"""Unit tests for Streamlit reporting utilities (auth, SQL validator, chat fallback, formatting)."""

import sys
from pathlib import Path
from unittest.mock import patch

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from utils import auth, bq_client, chat_engine, formatting  # noqa: E402


def test_validate_user_email_respects_optional_domain():
    with patch.object(auth, "ALLOWED_DOMAIN", ""):
        ok, cleaned = auth.validate_user_email("accounts.google.com:Alice@Example.COM")
        assert ok is True
        assert cleaned == "alice@example.com"

    with patch.object(auth, "ALLOWED_DOMAIN", "example.com"):
        ok_good, _ = auth.validate_user_email("bob@example.com")
        ok_bad, msg = auth.validate_user_email("eve@other.org")
        assert ok_good is True
        assert ok_bad is False
        assert "example.com" in msg


def test_validate_iap_audience_matches_project_number():
    with patch.object(auth, "PROJECT_NUMBER", "1234567890"), patch.object(
        auth, "IAP_BACKEND_SERVICE_ID", ""
    ):
        ok, _ = auth._validate_iap_audience("/projects/1234567890/global/backendServices/98765")
        assert ok is True
        bad, _ = auth._validate_iap_audience("/projects/9999999999/global/backendServices/98765")
        assert bad is False


def test_validate_readonly_sql_allows_safe_select():
    sql = (
        "SELECT channel, COUNT(*) AS cnt "
        "FROM `demo-proj.ces_analytics.conversation_metadata` "
        "WHERE session_start_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY) "
        "GROUP BY channel LIMIT 50"
    )
    ok, clean = chat_engine.validate_readonly_sql(
        sql, allowed_project="demo-proj", allowed_dataset="ces_analytics"
    )
    assert ok is True
    assert clean.startswith("SELECT")


def test_validate_readonly_sql_blocks_dml_and_cross_dataset():
    bad_queries = [
        "DELETE FROM `demo-proj.ces_analytics.conversation_metadata` WHERE TRUE",
        "SELECT 1; DROP TABLE `demo-proj.ces_analytics.conversation_metadata`",
        "SELECT * FROM `other-proj.secret_ds.users` LIMIT 10",
        "CREATE TABLE `demo-proj.ces_analytics.pwn` AS SELECT 1",
    ]
    for q in bad_queries:
        ok, _ = chat_engine.validate_readonly_sql(
            q, allowed_project="demo-proj", allowed_dataset="ces_analytics"
        )
        assert ok is False, f"Expected SQL to be blocked: {q}"


def test_chat_engine_falls_back_to_vertex_when_gda_unavailable():
    fallback_result = chat_engine.ChatTurnResult(
        engine_used="Vertex AI Gemini (gemini-2.5-flash) Fallback",
        answer_markdown="Containment rate is 82.4%.",
        sql_query="SELECT 82.4 AS containment_pct",
    )
    with (
        patch.object(chat_engine, "require_bq_principal", return_value="user@example.com"),
        patch.object(chat_engine, "ENABLE_GEMINI_DATA_ANALYTICS", True),
        patch.object(
            chat_engine,
            "_run_gemini_data_analytics",
            side_effect=RuntimeError("API disabled"),
        ),
        patch.object(
            chat_engine,
            "_run_vertex_text_to_sql_fallback",
            return_value=fallback_result,
        ) as mock_fb,
    ):
        res = chat_engine.ask_conversational_analytics("What is containment?", [])

    assert res.answer_markdown == "Containment rate is 82.4%."
    mock_fb.assert_called_once()


def test_formatting_escapes_html_xss():
    escaped = formatting.esc('<script>alert("xss")</script>')
    assert "<script>" not in escaped
    assert "&lt;script&gt;" in escaped
    assert formatting.format_duration(125) == "2m 05s"


def test_scorecard_preview_sql_has_valid_single_line_literals():
    sql = bq_client._build_scorecard_preview_sql("gemini-4-hydrogen", "MEDIUM")
    assert "endpoint => 'gemini-4-hydrogen'" in sql
    assert '"thinkingLevel": "MEDIUM"' in sql
    assert "endpoint => @model_id" not in sql
    for line_no, line in enumerate(sql.splitlines(), start=1):
        # Count unescaped single quotes per line; every single-quoted SQL string
        # literal in our template must open and close on the same line.
        unescaped_quotes = line.replace("\\'", "").count("'")
        assert unescaped_quotes % 2 == 0, f"Unclosed single-quoted literal on line {line_no}: {line}"


def test_sanitize_model_endpoint_rejects_injection():
    assert bq_client._sanitize_model_endpoint("gemini-4-hydrogen") == "gemini-4-hydrogen"
    try:
        bq_client._sanitize_model_endpoint("gemini-4-hydrogen'; DROP TABLE x; --")
        assert False, "Expected ValueError for unsafe model endpoint"
    except ValueError:
        pass
