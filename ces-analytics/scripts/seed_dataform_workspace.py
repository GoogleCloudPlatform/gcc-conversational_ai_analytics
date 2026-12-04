#!/usr/bin/env python3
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

"""Git-free Dataform repository seeder & compiler using only Python stdlib + gcloud.

Uploads all bundled SQLX/JS/YAML files from `ces-analytics/dataform/` directly
into a GCP Dataform repository's internal `main` branch via the Dataform REST
API, creates a compilation result, and updates the release configuration —
enabling 1-click deployments with zero external Git repository or PAT required.
"""

import argparse
import base64
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from typing import Any, Dict, Optional
import urllib.error
import urllib.parse
import urllib.request

DATAFORM_API_BASE = "https://dataform.googleapis.com/v1beta1"


def get_access_token() -> str:
    """Acquire an OAuth2 access token from gcloud CLI (ADC or active user)."""
    for cmd in (
        ["gcloud", "auth", "print-access-token"],
        ["gcloud", "auth", "application-default", "print-access-token"],
    ):
        try:
            out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True)
            token = out.strip()
            if token:
                return token
        except Exception:
            continue
    raise RuntimeError(
        "Unable to obtain a Google Cloud access token via gcloud. "
        "Run 'gcloud auth login' or 'gcloud auth application-default login'."
    )


def _build_ssl_context() -> ssl.SSLContext:
    """Create a verified TLS context that also works on macOS Python.org installs."""
    candidates = [
        os.environ.get("SSL_CERT_FILE", ""),
        "/etc/ssl/cert.pem",
        "/etc/ssl/certs/ca-certificates.crt",
        "/opt/homebrew/etc/openssl@3/cert.pem",
        "/opt/homebrew/etc/ca-certificates/cert.pem",
        "/usr/local/etc/openssl@3/cert.pem",
    ]
    try:
        import certifi  # noqa: PLC0415

        candidates.insert(0, certifi.where())
    except ImportError:
        pass

    for path in candidates:
        if path and Path(path).is_file():
            return ssl.create_default_context(cafile=path)
    return ssl.create_default_context()


_SSL_CONTEXT = _build_ssl_context()


def api_request(
    method: str,
    url: str,
    token: str,
    body: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute an authenticated JSON HTTP request against Dataform REST API."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url=url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60, context=_SSL_CONTEXT) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Dataform API {method} {url} failed with HTTP {exc.code}: {err_body}"
        ) from exc


def collect_dataform_files(source_dir: Path) -> Dict[str, bytes]:
    """Read all Dataform project files relative to source_dir safely."""
    resolved_root = source_dir.resolve()
    files: Dict[str, bytes] = {}
    for path in sorted(resolved_root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(resolved_root)
        parts = rel.parts
        if any(
            p in (".git", "node_modules", ".df-credentials.json", "__pycache__")
            for p in parts
        ):
            continue
        if path.suffix in (".sqlx", ".js", ".yaml", ".yml", ".json"):
            files[rel.as_posix()] = path.read_bytes()
    return files


def seed_and_compile(
    project_id: str,
    region: str,
    repository: str,
    source_dir: Path,
    release_config: str,
    git_branch: str,
    analytics_dataset: str,
    bigquery_location: str,
    raw_dataset: str,
    raw_table: str,
    enable_dfcx_hybrid: bool,
    dfcx_export_table: str,
    scorecards_timezone: str,
    gemini_model_id: str,
    trigger_initial_run: bool = False,
) -> None:
    """Commit bundled files into the Dataform repository and compile the release."""
    token = get_access_token()
    repo_parent = (
        f"projects/{urllib.parse.quote(project_id, safe='')}"
        f"/locations/{urllib.parse.quote(region, safe='')}"
        f"/repositories/{urllib.parse.quote(repository, safe='')}"
    )

    files = collect_dataform_files(source_dir)
    if not files:
        raise RuntimeError(f"No Dataform files found in {source_dir}")

    # Rewrite workflow_settings.yaml defaults for this target project/location/dataset
    ws_content = (
        f"defaultProject: {project_id}\n"
        f"defaultLocation: {bigquery_location}\n"
        f"defaultDataset: {analytics_dataset}\n"
        f"defaultAssertionDataset: {analytics_dataset}_assertions\n"
        f"dataformCoreVersion: 3.0.27\n"
        f"vars:\n"
        f"  rawDataset: {raw_dataset}\n"
        f"  rawTable: {raw_table}\n"
        f'  enableDfcxHybrid: "{"true" if enable_dfcx_hybrid else "false"}"\n'
        f"  dfcxExportTable: {dfcx_export_table}\n"
        f'  backfillStartTime: ""\n'
        f'  backfillEndTime: ""\n'
        f"  scorecardsTimezone: {scorecards_timezone}\n"
        f"  geminiModelEndpoint: {gemini_model_id}\n"
    )
    files["workflow_settings.yaml"] = ws_content.encode("utf-8")

    # 1. Commit all bundled files directly to the repository's internal Git branch
    commit_url = f"{DATAFORM_API_BASE}/{repo_parent}:commit"
    file_operations: Dict[str, Any] = {}
    for rel_path, content_bytes in files.items():
        file_operations[rel_path] = {
            "writeFile": {
                "contents": base64.b64encode(content_bytes).decode("ascii"),
            }
        }

    # Fetch current HEAD commit SHA if branch already exists
    commit_metadata = {
        "author": {
            "name": "CES Analytics Deployer",
            "emailAddress": "ces-analytics-deployer@local",
        },
        "commitMessage": "Seed CES/CXAS Analytics Dataform pipeline",
    }
    commit_body: Dict[str, Any] = {
        "commitMetadata": commit_metadata,
        "fileOperations": file_operations,
    }

    try:
        api_request("POST", commit_url, token, body=commit_body)
        print(f"Committed {len(files)} Dataform files to {repository} ({git_branch}).")
    except RuntimeError as exc:
        # Handle repositories that require workspace-based commit
        print(f"Direct repository commit returned warning ({exc}); falling back to workspace seeding...")
        ws_id = "bootstrap-seeder"
        ws_url = f"{DATAFORM_API_BASE}/{repo_parent}/workspaces?workspaceId={ws_id}"
        try:
            api_request("POST", ws_url, token, body={})
        except RuntimeError:
            pass
        ws_path = f"{repo_parent}/workspaces/{ws_id}"
        for rel_path, content_bytes in files.items():
            api_request(
                "POST",
                f"{DATAFORM_API_BASE}/{ws_path}:writeFile",
                token,
                body={
                    "path": rel_path,
                    "contents": base64.b64encode(content_bytes).decode("ascii"),
                },
            )
        api_request(
            "POST",
            f"{DATAFORM_API_BASE}/{ws_path}:commit",
            token,
            body={"author": commit_metadata["author"], "commitMessage": commit_metadata["commitMessage"]},
        )
        print(f"Seeded {len(files)} files via workspace '{ws_id}'.")

    # 2. Create compilation result pinned to release_config
    comp_url = f"{DATAFORM_API_BASE}/{repo_parent}/compilationResults"
    comp_resp = api_request(
        "POST",
        comp_url,
        token,
        body={
            "releaseConfig": f"{repo_parent}/releaseConfigs/{release_config}",
        },
    )
    comp_name = comp_resp.get("name", "")
    comp_errors = comp_resp.get("compilationErrors") or []
    if comp_errors:
        raise RuntimeError(f"Dataform compilation failed: {json.dumps(comp_errors, indent=2)}")
    print(f"Created Dataform compilation result: {comp_name}")

    # 3. Update release config to point to latest compilation result
    if comp_name:
        patch_url = (
            f"{DATAFORM_API_BASE}/{repo_parent}/releaseConfigs/{release_config}"
            "?updateMask=releaseCompilationResult"
        )
        api_request(
            "PATCH",
            patch_url,
            token,
            body={
                "gitCommitish": git_branch,
                "releaseCompilationResult": comp_name,
            },
        )
        print(f"Updated release config '{release_config}' to {comp_name}.")

    # 4. Optional immediate workflow invocation (e.g., after demo data seeding)
    if trigger_initial_run and comp_name:
        inv_url = f"{DATAFORM_API_BASE}/{repo_parent}/workflowInvocations"
        inv_resp = api_request(
            "POST",
            inv_url,
            token,
            body={
                "compilationResult": comp_name,
                "invocationConfig": {
                    "includedTags": ["ces-analytics"],
                    "transitiveDependenciesIncluded": True,
                },
            },
        )
        print(f"Triggered Dataform workflow invocation: {inv_resp.get('name', '')}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed and compile Dataform pipeline without Git.")
    parser.add_argument("--project-id", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--source-dir", required=True)
    parser.add_argument("--release-config", default="production")
    parser.add_argument("--git-branch", default="main")
    parser.add_argument("--analytics-dataset", default="ces_analytics")
    parser.add_argument("--bigquery-location", default="US")
    parser.add_argument("--raw-dataset", default="ces_exports")
    parser.add_argument("--raw-table", default="cxas_logs")
    parser.add_argument("--enable-dfcx-hybrid", default="false")
    parser.add_argument("--dfcx-export-table", default="ces_exports.conversation_logs")
    parser.add_argument("--scorecards-timezone", default="UTC")
    parser.add_argument("--gemini-model-id", default="gemini-4-hydrogen")
    parser.add_argument("--trigger-run", action="store_true")
    args = parser.parse_args()

    seed_and_compile(
        project_id=args.project_id,
        region=args.region,
        repository=args.repository,
        source_dir=Path(args.source_dir),
        release_config=args.release_config,
        git_branch=args.git_branch,
        analytics_dataset=args.analytics_dataset,
        bigquery_location=args.bigquery_location,
        raw_dataset=args.raw_dataset,
        raw_table=args.raw_table,
        enable_dfcx_hybrid=str(args.enable_dfcx_hybrid).lower() == "true",
        dfcx_export_table=args.dfcx_export_table,
        scorecards_timezone=args.scorecards_timezone,
        gemini_model_id=args.gemini_model_id,
        trigger_initial_run=args.trigger_run,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
