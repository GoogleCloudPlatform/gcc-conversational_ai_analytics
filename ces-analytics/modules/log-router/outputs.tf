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

output "router_function_uri" {
  description = "HTTPS endpoint URI of the cxas-log-router Cloud Function."
  value       = google_cloudfunctions2_function.cxas_log_router.service_config[0].uri
}

output "enriched_topic_id" {
  description = "Full resource ID of the enriched Pub/Sub output topic."
  value       = google_pubsub_topic.ces_enriched.id
}

output "router_service_account_email" {
  description = "Runtime Service Account email used by cxas-log-router."
  value       = local.router_sa_email
}
