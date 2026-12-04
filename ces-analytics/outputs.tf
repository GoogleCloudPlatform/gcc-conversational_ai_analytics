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

output "analytics_project_id" {
  description = "GCP project hosting the CES Analytics pipeline and warehouse."
  value       = var.project_id
}

output "raw_dataset_id" {
  description = "BigQuery dataset receiving raw CES/CXAS logs."
  value       = module.log_ingestion.raw_dataset_id
}

output "raw_table_fqn" {
  description = "Fully qualified BigQuery table receiving raw CES/CXAS logs."
  value       = "${var.project_id}.${module.log_ingestion.raw_dataset_id}.${module.log_ingestion.raw_table_id}"
}

output "analytics_dataset_id" {
  description = "BigQuery dataset containing materialized Dataform analytics tables."
  value       = var.enable_dataform_pipeline ? module.dataform_pipeline[0].analytics_dataset_id : var.analytics_dataset_id
}

output "ingress_pubsub_topic" {
  description = "Ingress Pub/Sub topic receiving Cloud Logging sink entries from CES/CXAS agent projects."
  value       = module.log_ingestion.ingress_topic_id
}

output "log_sink_writer_identities" {
  description = "Writer identities for each created Cloud Logging sink keyed by agent project ID."
  value       = module.log_ingestion.sink_writer_identities
}

output "inflight_router_uri" {
  description = "Cloud Function Gen2 URI for the optional cxas-log-router (null when disabled)."
  value       = var.enable_inflight_router ? module.log_router[0].router_function_uri : null
}

output "dataform_repository_id" {
  description = "Dataform repository resource ID (null when Dataform module is disabled)."
  value       = var.enable_dataform_pipeline ? module.dataform_pipeline[0].repository_id : null
}

output "reporting_url" {
  description = "HTTPS endpoint for the Streamlit Reporting Suite (Load Balancer URL in 'iap' mode, or Cloud Run proxy instructions in 'cloud_run_iam' mode)."
  value       = var.enable_streamlit_reporting ? module.streamlit_reporting[0].reporting_url : null
}

output "reporting_cloud_run_service" {
  description = "Cloud Run service name for the Streamlit Reporting Suite."
  value       = var.enable_streamlit_reporting ? module.streamlit_reporting[0].service_name : null
}

output "demo_data_command" {
  description = "Command to populate realistic synthetic CES/CXAS conversations for immediate dashboard exploration."
  value       = "python3 demo/generate_demo_data.py --project-id ${var.project_id} --raw-dataset ${module.log_ingestion.raw_dataset_id} --raw-table ${module.log_ingestion.raw_table_id} --analytics-dataset ${var.analytics_dataset_id} --region ${var.region} --dataform-repo ${var.dataform_repository_name}"
}
