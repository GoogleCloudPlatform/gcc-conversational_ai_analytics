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

"""Unit tests for the interactive CES Analytics deployment wizard."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import deploy  # noqa: E402


def test_validate_project_id():
    assert deploy.validate_project_id("my-ces-analytics-01") is True
    assert deploy.validate_project_id("short") is False
    assert deploy.validate_project_id("Bad_Upper_Case") is False
    assert deploy.validate_project_id("123-starts-with-num") is False


def test_normalize_iam_member():
    assert deploy.normalize_iam_member("alice@example.com") == "user:alice@example.com"
    assert deploy.normalize_iam_member("user:alice@example.com") == "user:alice@example.com"
    assert deploy.normalize_iam_member("group:team@example.com") == "group:team@example.com"
    assert deploy.normalize_iam_member("domain:example.com") == "domain:example.com"


def test_render_tfvars_cross_project_and_router_enabled():
    cfg = deploy.DeploymentConfig(
        project_id="demo-datalake-01",
        region="us-east1",
        bigquery_location="US",
        agent_project_ids=["agent-voice-01", "agent-chat-02"],
        enable_inflight_router=True,
        enable_dfcx_hybrid=True,
        auth_mode="cloud_run_iam",
        iap_members=["user:analyst@example.com"],
        app_title="Acme AI Analytics",
        enable_iam_management=False,
    )
    hcl = deploy.render_tfvars(cfg)
    assert 'project_id        = "demo-datalake-01"' in hcl
    assert 'agent_project_ids = ["agent-voice-01", "agent-chat-02"]' in hcl
    assert "enable_inflight_router = true" in hcl
    assert "enable_dfcx_hybrid = true" in hcl
    assert 'auth_mode                        = "cloud_run_iam"' in hcl
    assert 'app_title                        = "Acme AI Analytics"' in hcl
    assert "enable_iam_management = false" in hcl
