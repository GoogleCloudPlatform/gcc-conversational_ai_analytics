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
  description = "Numeric project number for var.project_id."
  type        = string
}

variable "region" {
  description = "Primary GCP region."
  type        = string
}

variable "bigquery_location" {
  description = "BigQuery location (e.g., US, EU, us-central1)."
  type        = string
}

variable "agent_project_ids" {
  description = "List of GCP project IDs hosting CES/CXAS agents whose logs are routed to Pub/Sub."
  type        = list(string)
}

variable "create_log_sinks" {
  description = "Create Cloud Logging sinks in each agent project."
  type        = bool
  default     = true
}

variable "extra_log_sink_writer_identities" {
  description = "Additional pre-existing Cloud Logging sink writer identities granted Pub/Sub Publisher on the ingress topic."
  type        = list(string)
  default     = []
}

variable "raw_dataset_id" {
  description = "BigQuery dataset ID for raw CES/CXAS logs."
  type        = string
}

variable "raw_table_id" {
  description = "Raw CES/CXAS logs table name."
  type        = string
  default     = "cxas_logs"
}

variable "partition_expiration_days" {
  description = "BigQuery partition retention in days."
  type        = number
  default     = 390
}

variable "deletion_protection" {
  description = "Protect BigQuery raw tables against accidental Terraform destroy."
  type        = bool
  default     = false
}

variable "enable_direct_bq_subscription" {
  description = "When true, creates a direct Pub/Sub BigQuery Subscription from the ingress topic to the raw BigQuery table (zero compute cost). Set to false when cxas-log-router sits in-flight."
  type        = bool
  default     = true
}

variable "enable_dfcx_hybrid" {
  description = "Enable optional Dialogflow CX Hybrid export support."
  type        = bool
  default     = false
}

variable "create_dfcx_export_table" {
  description = "Create a starter Dialogflow CX conversation_logs table inside raw_dataset_id."
  type        = bool
  default     = false
}

variable "enable_iam_management" {
  description = "Manage Pub/Sub and BigQuery IAM bindings inside Terraform."
  type        = bool
  default     = true
}

variable "labels" {
  description = "Common labels applied to resources."
  type        = map(string)
  default     = {}
}
