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

# ------------------------------------------------------------------------------
# Core Project & Topology Variables
# ------------------------------------------------------------------------------

variable "project_id" {
  description = "Analytics / datalake GCP project ID where BigQuery, Pub/Sub, Dataform, and the Reporting Suite will be deployed."
  type        = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "project_id must be a valid GCP project ID (6-30 lowercase letters, digits, or hyphens)."
  }
}

variable "region" {
  description = "Primary GCP region for Cloud Run, Cloud Functions, Dataform, and Pub/Sub triggers (e.g., us-central1)."
  type        = string
  default     = "us-central1"
}

variable "bigquery_location" {
  description = "BigQuery multi-region or regional location for datasets (e.g., US, EU, us-central1)."
  type        = string
  default     = "US"
}

variable "agent_project_ids" {
  description = "List of GCP project IDs hosting CES / CXAS agents whose logs should be routed to this analytics project. Defaults to [var.project_id] for single-project deployments."
  type        = list(string)
  default     = []
}

variable "create_log_sinks" {
  description = "Set to true to create Cloud Logging sinks in each project in agent_project_ids. Set to false if sinks are managed separately."
  type        = bool
  default     = true
}

variable "extra_log_sink_writer_identities" {
  description = "Optional list of pre-existing Cloud Logging sink writer identities (e.g., serviceAccount:service-...@gcp-sa-logging.iam.gserviceaccount.com) to grant Pub/Sub publisher on the ingress topic."
  type        = list(string)
  default     = []
}

variable "labels" {
  description = "Common GCP resource labels applied across provisioned resources."
  type        = map(string)
  default = {
    solution   = "ces-analytics"
    managed-by = "terraform"
  }
}

# ------------------------------------------------------------------------------
# IAM Governance Variables
# ------------------------------------------------------------------------------

variable "enable_iam_management" {
  description = "When true (default), Terraform creates dedicated least-privilege Service Accounts and project/resource IAM bindings. Set to false for locked-down enterprise orgs where SAs and project IAM are provisioned centrally."
  type        = bool
  default     = true
}

variable "existing_pipeline_sa_email" {
  description = "Pre-created Service Account email for the ingestion/router pipeline (required only when enable_iam_management = false and enable_inflight_router = true)."
  type        = string
  default     = ""
}

variable "existing_dataform_sa_email" {
  description = "Pre-created Service Account email for Dataform execution (required only when enable_iam_management = false)."
  type        = string
  default     = ""
}

variable "existing_reporting_sa_email" {
  description = "Pre-created Service Account email for the Streamlit Cloud Run reporting service (required only when enable_iam_management = false and enable_streamlit_reporting = true)."
  type        = string
  default     = ""
}

# ------------------------------------------------------------------------------
# BigQuery Datasets & Retention
# ------------------------------------------------------------------------------

variable "raw_dataset_id" {
  description = "BigQuery dataset ID for raw CES/CXAS (and optional DFCX) exported logs."
  type        = string
  default     = "ces_exports"

  validation {
    condition     = can(regex("^[A-Za-z_][A-Za-z0-9_]*$", var.raw_dataset_id)) && length(var.raw_dataset_id) <= 1024
    error_message = "raw_dataset_id must contain only letters, numbers, and underscores (max 1024 chars)."
  }
}

variable "analytics_dataset_id" {
  description = "BigQuery dataset ID where Dataform materializes analytics tables and AI Scorecards."
  type        = string
  default     = "ces_analytics"

  validation {
    condition     = can(regex("^[A-Za-z_][A-Za-z0-9_]*$", var.analytics_dataset_id)) && length(var.analytics_dataset_id) <= 1024
    error_message = "analytics_dataset_id must contain only letters, numbers, and underscores (max 1024 chars)."
  }
}

variable "raw_table_id" {
  description = "Raw CES/CXAS logs table name inside raw_dataset_id."
  type        = string
  default     = "cxas_logs"
}

variable "partition_expiration_days" {
  description = "BigQuery partition retention period in days for raw and materialized tables."
  type        = number
  default     = 390
}

variable "deletion_protection" {
  description = "Set to false to allow Terraform to destroy BigQuery tables during teardown/testing."
  type        = bool
  default     = false
}

# ------------------------------------------------------------------------------
# Optional In-Flight Log Router (cxas-log-router)
# ------------------------------------------------------------------------------

variable "enable_inflight_router" {
  description = "When false (default), logs flow directly from Pub/Sub into BigQuery via a Pub/Sub BigQuery Subscription (zero compute/Firestore cost). When true, deploys the lean cxas-log-router Cloud Function + Firestore for turn-start timestamp normalization, correlation ID stitching, and custom_enricher() hooks."
  type        = bool
  default     = false
}

variable "firestore_location" {
  description = "Firestore Native database location used when enable_inflight_router = true (e.g., nam5, eur3, us-central1)."
  type        = string
  default     = "nam5"
}

variable "firestore_database_name" {
  description = "Named Firestore Native database created for session correlation state when enable_inflight_router = true. Using a dedicated named database avoids colliding with an existing '(default)' Firestore database."
  type        = string
  default     = "ces-analytics-sessions"
}

variable "create_firestore_database" {
  description = "Set to false if var.firestore_database_name already exists in var.project_id."
  type        = bool
  default     = true
}

variable "router_function_name" {
  description = "Cloud Function Gen2 name for the optional in-flight log router."
  type        = string
  default     = "ces-log-router"
}

variable "correlation_id_keys" {
  description = "Ordered list of JSON payload key names (case-insensitive) searched by cxas-log-router to stitch multi-session calls via external_call_id."
  type        = list(string)
  default     = ["contextId", "conversationId", "callId", "correlationId"]
}

variable "router_min_instances" {
  description = "Minimum warm instances for cxas-log-router (set to 1 for latency-sensitive production workloads)."
  type        = number
  default     = 0
}

variable "router_max_instances" {
  description = "Maximum autoscaled instances for cxas-log-router."
  type        = number
  default     = 100
}

# ------------------------------------------------------------------------------
# Optional Dialogflow CX Hybrid Support
# ------------------------------------------------------------------------------

variable "enable_dfcx_hybrid" {
  description = "When true, enables unified Dialogflow CX + CES/CXAS stitching across Dataform models and lights up Hybrid CES<->DFCX telemetry views in the reporting suite."
  type        = bool
  default     = false
}

variable "dfcx_export_table" {
  description = "Fully qualified or dataset.table reference to the Dialogflow CX BigQuery export table (used only when enable_dfcx_hybrid = true). Defaults to <raw_dataset_id>.conversation_logs."
  type        = string
  default     = ""
}

variable "create_dfcx_export_table" {
  description = "When enable_dfcx_hybrid = true and dfcx_export_table is empty, creates a starter conversation_logs table in raw_dataset_id if it does not exist."
  type        = bool
  default     = true
}

# ------------------------------------------------------------------------------
# Dataform Pipeline Configuration
# ------------------------------------------------------------------------------

variable "enable_dataform_pipeline" {
  description = "Deploy Dataform repository, scheduled workflows, and bundled CES/CXAS SQLX models."
  type        = bool
  default     = true
}

variable "dataform_repository_name" {
  description = "Name of the GCP Dataform repository to create."
  type        = string
  default     = "ces-analytics"
}

variable "dataform_git_remote_url" {
  description = "Optional remote Git URL for enterprise Git-backed Dataform CI/CD. Leave empty (default) for zero-friction Git-free Workspace seeding."
  type        = string
  default     = ""
}

variable "dataform_git_default_branch" {
  description = "Git branch used when dataform_git_remote_url is set (or internal workspace branch name)."
  type        = string
  default     = "main"
}

variable "dataform_git_commitish" {
  description = "Git branch, tag, or commit SHA to pin the Dataform release configuration to."
  type        = string
  default     = "main"
}

variable "dataform_git_token_secret_version" {
  description = "Optional Secret Manager secret version resource ID (projects/.../secrets/.../versions/latest) for private Git authentication when dataform_git_remote_url is set."
  type        = string
  default     = ""
}

variable "dataform_transcript_cron" {
  description = "Cron schedule (UTC) for the incremental CES transcript & metadata pipeline."
  type        = string
  default     = "*/5 * * * *"
}

variable "dataform_scorecards_cron" {
  description = "Cron schedule (UTC) for the BQML AI Scorecards evaluation workflow."
  type        = string
  default     = "40 * * * *"
}

variable "seed_dataform_on_apply" {
  description = "When true and dataform_git_remote_url is empty, uploads the bundled dataform/ SQLX definitions via Dataform API and triggers initial compilation during terraform apply."
  type        = bool
  default     = true
}

variable "scorecards_timezone" {
  description = "IANA timezone used for daily deterministic AI Scorecard sampling windows (e.g., UTC, America/New_York, America/Chicago)."
  type        = string
  default     = "UTC"
}

# ------------------------------------------------------------------------------
# Streamlit Reporting Suite Configuration
# ------------------------------------------------------------------------------

variable "enable_streamlit_reporting" {
  description = "Deploy the 6-page white-label Streamlit Reporting Suite on Cloud Run."
  type        = bool
  default     = true
}

variable "reporting_service_name" {
  description = "Cloud Run service name for the Streamlit Reporting Suite."
  type        = string
  default     = "ces-analytics-reporting"
}

variable "auth_mode" {
  description = "Hosting & authentication preset: 'iap' (External HTTPS Load Balancer + Cloud IAP + Google-managed SSL cert) or 'cloud_run_iam' (direct Cloud Run with IAM invoker check, zero LB cost, instant startup)."
  type        = string
  default     = "iap"

  validation {
    condition     = contains(["iap", "cloud_run_iam"], var.auth_mode)
    error_message = "auth_mode must be either 'iap' or 'cloud_run_iam'."
  }
}

variable "iap_members" {
  description = "List of IAM principals granted access to the Reporting Suite (e.g., ['user:alice@example.com', 'group:analytics@example.com', 'domain:example.com']). Used for Cloud IAP in 'iap' mode or Cloud Run Invoker in 'cloud_run_iam' mode."
  type        = list(string)
  default     = []
}

variable "allowed_auth_domain" {
  description = "Optional email domain allowlist enforced inside Streamlit on top of Cloud IAP JWT verification (e.g., 'example.com'). Leave empty to allow any IAP-authorized Google identity."
  type        = string
  default     = ""
}

variable "custom_domain" {
  description = "Optional custom FQDN for the HTTPS Load Balancer SSL certificate in 'iap' mode (e.g., 'ces-analytics.example.com'). When empty, automatically uses '<static-ip>.nip.io' for zero-DNS quickstart."
  type        = string
  default     = ""
}

variable "app_title" {
  description = "White-label application title shown in the browser tab and dashboard header."
  type        = string
  default     = "CES Analytics Suite"
}

variable "logo_url" {
  description = "Optional HTTPS URL to a customer logo displayed in the dashboard header. Leave empty to use the default brand-neutral icon."
  type        = string
  default     = ""
}

variable "enable_gemini_data_analytics_api" {
  description = "Enable Google Cloud Gemini Data Analytics API (geminidataanalytics.googleapis.com) as the primary engine for the Chat with Data page (falls back automatically to Vertex AI Gemini Text-to-SQL if disabled or unavailable)."
  type        = bool
  default     = true
}

variable "gemini_model_id" {
  description = "Vertex AI Gemini model ID used for AI Scorecards (BQML) and Chat with Data fallback."
  type        = string
  default     = "gemini-4-hydrogen"
}

variable "scorecard_daily_baseline" {
  description = "Expected daily conversation volume used by the Scorecards page live cost calculator."
  type        = number
  default     = 50000
}

variable "scorecard_authorized_editors" {
  description = "Optional comma-separated list of user emails allowed to create/edit AI Scorecards. Leave empty to allow any authenticated dashboard user."
  type        = string
  default     = ""
}

variable "reporting_cpu" {
  description = "vCPU allocation for the Streamlit Cloud Run service."
  type        = string
  default     = "2"
}

variable "reporting_memory" {
  description = "Memory allocation for the Streamlit Cloud Run service."
  type        = string
  default     = "2Gi"
}

variable "deploy_reporting_container" {
  description = "When true, runs gcloud run deploy --source during terraform apply to build and publish the Streamlit container image automatically."
  type        = bool
  default     = true
}
