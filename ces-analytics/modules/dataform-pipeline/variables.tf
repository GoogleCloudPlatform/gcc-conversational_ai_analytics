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

variable "project_id" {
  description = "Analytics / datalake GCP project ID."
  type        = string
}

variable "project_number" {
  description = "Numeric GCP project number."
  type        = string
}

variable "region" {
  description = "GCP region for the Dataform repository."
  type        = string
}

variable "bigquery_location" {
  description = "BigQuery dataset location (e.g., US, EU, us-central1)."
  type        = string
}

variable "raw_dataset_id" {
  description = "Raw BigQuery dataset containing cxas_logs."
  type        = string
}

variable "raw_table_id" {
  description = "Raw CES/CXAS logs table name."
  type        = string
}

variable "analytics_dataset_id" {
  description = "Target BigQuery dataset for materialized Dataform analytics tables."
  type        = string
}

variable "partition_expiration_days" {
  description = "BigQuery partition retention in days."
  type        = number
  default     = 390
}

variable "deletion_protection" {
  description = "Protect BigQuery tables against accidental Terraform destroy."
  type        = bool
  default     = false
}

variable "enable_dfcx_hybrid" {
  description = "Enable Dialogflow CX Hybrid stitching in Dataform."
  type        = bool
  default     = false
}

variable "dfcx_export_table" {
  description = "Dialogflow CX BigQuery export table reference."
  type        = string
}

variable "repository_name" {
  description = "Dataform repository name."
  type        = string
  default     = "ces-analytics"
}

variable "git_remote_url" {
  description = "Optional remote Git repository URL. Leave empty for Git-free Dataform seeding."
  type        = string
  default     = ""
}

variable "git_default_branch" {
  description = "Default Git branch name."
  type        = string
  default     = "main"
}

variable "git_commitish" {
  description = "Git branch, tag, or commit SHA for release compilation."
  type        = string
  default     = "main"
}

variable "git_token_secret_version" {
  description = "Optional Secret Manager secret version resource ID for remote Git authentication."
  type        = string
  default     = ""
}

variable "transcript_cron" {
  description = "UTC cron schedule for core CES analytics tables."
  type        = string
  default     = "*/5 * * * *"
}

variable "scorecards_cron" {
  description = "UTC cron schedule for BQML AI Scorecards evaluation."
  type        = string
  default     = "40 * * * *"
}

variable "seed_dataform_on_apply" {
  description = "Upload bundled SQLX definitions via Dataform API on apply when git_remote_url is empty."
  type        = bool
  default     = true
}

variable "scorecards_timezone" {
  description = "IANA timezone for AI Scorecard daily sampling windows."
  type        = string
  default     = "UTC"
}

variable "gemini_model_id" {
  description = "Vertex AI Gemini model ID for BQML Scorecards."
  type        = string
  default     = "gemini-4-hydrogen"
}

variable "enable_iam_management" {
  description = "Create dedicated Dataform Service Account and IAM bindings inside Terraform."
  type        = bool
  default     = true
}

variable "existing_dataform_sa_email" {
  description = "Pre-created Service Account email when enable_iam_management = false."
  type        = string
  default     = ""
}

variable "dataform_source_dir" {
  description = "Path to local bundled dataform/ directory."
  type        = string
}

variable "seed_script_path" {
  description = "Path to scripts/seed_dataform_workspace.py."
  type        = string
}

variable "labels" {
  description = "Common GCP resource labels."
  type        = map(string)
  default     = {}
}
