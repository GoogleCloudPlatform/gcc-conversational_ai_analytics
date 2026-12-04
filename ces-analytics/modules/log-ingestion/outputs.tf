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

output "raw_dataset_id" {
  description = "BigQuery dataset ID for raw CES/CXAS logs."
  value       = google_bigquery_dataset.raw.dataset_id
}

output "raw_table_id" {
  description = "BigQuery table ID for raw CES/CXAS logs."
  value       = google_bigquery_table.ces_logs.table_id
}

output "ingress_topic_id" {
  description = "Full resource ID of the Pub/Sub ingress topic."
  value       = google_pubsub_topic.ces_ingress.id
}

output "ingress_topic_name" {
  description = "Short name of the Pub/Sub ingress topic."
  value       = google_pubsub_topic.ces_ingress.name
}

output "sink_writer_identities" {
  description = "Map of agent_project_id -> Cloud Logging sink writer_identity."
  value       = { for k, v in google_logging_project_sink.ces_agent_sinks : k => v.writer_identity }
}
