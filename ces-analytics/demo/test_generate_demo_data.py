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

"""Unit tests verifying synthetic demo payloads conform to stg_ces_transcript expectations."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate_demo_data  # noqa: E402


def test_build_synthetic_rows_matches_raw_bq_and_ces_schema():
    rows = generate_demo_data.build_synthetic_rows(
        project_id="demo-proj-123",
        count=10,
        days_back=3,
        include_hybrid=True,
        seed=7,
    )
    assert len(rows) >= 20
    required_bq_cols = {"data", "publish_time", "message_id", "attributes", "subscription_name"}
    saw_hybrid = False
    saw_guardrail = False
    saw_tool_error = False

    for row in rows:
        assert set(row.keys()) == required_bq_cols
        payload = json.loads(row["data"])
        assert payload["labels"]["session_id"].startswith("demo-sess-")
        assert payload["external_call_id"].startswith("demo-call-")
        jp = payload["jsonPayload"]
        assert isinstance(jp["turnIndex"], int)
        diag = jp["diagnosticInfo"]
        assert "rootSpan" in diag and "messages" in diag
        for span in diag["rootSpan"]["childSpans"]:
            if span["name"] == "Dialogflow":
                saw_hybrid = True
            if span["name"] == "Guardrail" and span["attributes"].get("triggered") == "true":
                saw_guardrail = True
            if span["name"] == "Tool" and span["attributes"].get("error"):
                saw_tool_error = True

    assert saw_hybrid is True
    assert saw_guardrail is True
    assert saw_tool_error is True
