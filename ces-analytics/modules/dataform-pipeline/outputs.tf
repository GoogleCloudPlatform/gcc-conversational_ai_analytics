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

output "repository_id" {
  description = "Full resource ID of the Dataform repository."
  value       = google_dataform_repository.repo.id
}

output "repository_name" {
  description = "Short name of the Dataform repository."
  value       = google_dataform_repository.repo.name
}

output "analytics_dataset_id" {
  description = "BigQuery dataset ID containing materialized Dataform analytics tables."
  value       = google_bigquery_dataset.analytics.dataset_id
}

output "dataform_service_account_email" {
  description = "Service account email executing Dataform pipelines."
  value       = local.dataform_sa_email
}
