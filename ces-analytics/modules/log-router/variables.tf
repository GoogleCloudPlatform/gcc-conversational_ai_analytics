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
  description = "GCP region where the cxas-log-router Cloud Function (Gen2) is deployed."
  type        = string
}

variable "ingress_topic_name" {
  description = "Ingress Pub/Sub topic name receiving raw CES/CXAS Cloud Logging entries."
  type        = string
}

variable "raw_dataset_id" {
  description = "BigQuery dataset ID where raw/decorated logs land."
  type        = string
}

variable "raw_table_id" {
  description = "BigQuery table ID where raw/decorated logs land."
  type        = string
}

variable "router_function_name" {
  description = "Cloud Function Gen2 name for the in-flight log router."
  type        = string
  default     = "ces-log-router"
}

variable "firestore_location" {
  description = "Firestore Native database location (e.g., nam5, eur3, us-central1)."
  type        = string
  default     = "nam5"
}

variable "firestore_database_name" {
  description = "Named Firestore Native database for session correlation state."
  type        = string
  default     = "ces-analytics-sessions"
}

variable "create_firestore_database" {
  description = "Create var.firestore_database_name if it does not already exist."
  type        = bool
  default     = true
}

variable "correlation_id_keys" {
  description = "Ordered list of JSON keys searched for external call/correlation IDs."
  type        = list(string)
  default     = ["contextId", "conversationId", "callId", "correlationId"]
}

variable "min_instances" {
  description = "Minimum warm Cloud Function instances."
  type        = number
  default     = 0
}

variable "max_instances" {
  description = "Maximum autoscaled Cloud Function instances."
  type        = number
  default     = 100
}

variable "enable_iam_management" {
  description = "Create dedicated Service Account and bind IAM roles inside Terraform."
  type        = bool
  default     = true
}

variable "existing_pipeline_sa_email" {
  description = "Pre-created Service Account email when enable_iam_management = false."
  type        = string
  default     = ""
}

variable "source_dir" {
  description = "Filesystem path to the cxas-log-router Cloud Function Python source directory."
  type        = string
}

variable "labels" {
  description = "Common resource labels."
  type        = map(string)
  default     = {}
}
