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
  description = "Cloud Run deployment region."
  type        = string
}

variable "service_name" {
  description = "Cloud Run service name."
  type        = string
  default     = "ces-analytics-reporting"
}

variable "analytics_dataset_id" {
  description = "BigQuery analytics dataset queried by Streamlit."
  type        = string
}

variable "auth_mode" {
  description = "'iap' (External HTTPS Load Balancer + Cloud IAP) or 'cloud_run_iam' (direct Cloud Run with IAM invoker)."
  type        = string
  default     = "iap"
}

variable "iap_members" {
  description = "IAM principals granted access to the Reporting Suite."
  type        = list(string)
  default     = []
}

variable "allowed_auth_domain" {
  description = "Optional email domain allowlist enforced inside Streamlit."
  type        = string
  default     = ""
}

variable "custom_domain" {
  description = "Optional custom domain for Google-managed SSL cert in 'iap' mode (falls back to <IP>.nip.io)."
  type        = string
  default     = ""
}

variable "app_title" {
  description = "White-label dashboard title."
  type        = string
  default     = "CES Analytics Suite"
}

variable "logo_url" {
  description = "Optional HTTPS URL for custom logo."
  type        = string
  default     = ""
}

variable "enable_dfcx_hybrid" {
  description = "Show Hybrid CES <-> Dialogflow CX diagnostics panels."
  type        = bool
  default     = false
}

variable "enable_gemini_data_analytics_api" {
  description = "Enable Google Cloud Gemini Data Analytics API for Chat with Data."
  type        = bool
  default     = true
}

variable "gemini_model_id" {
  description = "Vertex AI Gemini model ID."
  type        = string
  default     = "gemini-4-hydrogen"
}

variable "scorecard_daily_baseline" {
  description = "Daily conversation baseline for Scorecards cost calculator."
  type        = number
  default     = 50000
}

variable "scorecard_authorized_editors" {
  description = "Optional comma-separated emails permitted to mutate Scorecards."
  type        = string
  default     = ""
}

variable "scorecards_timezone" {
  description = "Default IANA timezone."
  type        = string
  default     = "UTC"
}

variable "cpu" {
  description = "Cloud Run vCPU count."
  type        = string
  default     = "2"
}

variable "memory" {
  description = "Cloud Run memory allocation."
  type        = string
  default     = "2Gi"
}

variable "deploy_container" {
  description = "Build and deploy the Streamlit Cloud Run container via gcloud run deploy --source."
  type        = bool
  default     = true
}

variable "enable_iam_management" {
  description = "Create least-privilege reporting SA and IAM bindings inside Terraform."
  type        = bool
  default     = true
}

variable "existing_reporting_sa_email" {
  description = "Pre-created Service Account email when enable_iam_management = false."
  type        = string
  default     = ""
}

variable "source_dir" {
  description = "Local filesystem path to apps/streamlit-reporting."
  type        = string
}

variable "labels" {
  description = "Common GCP resource labels."
  type        = map(string)
  default     = {}
}
