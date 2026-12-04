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

output "service_name" {
  description = "Cloud Run service name for the Streamlit Reporting Suite."
  value       = var.service_name
}

output "reporting_service_account_email" {
  description = "Runtime Service Account email for the Reporting Suite."
  value       = local.reporting_sa_email
}

output "reporting_url" {
  description = "HTTPS Load Balancer URL in 'iap' mode, or gcloud proxy command in 'cloud_run_iam' mode."
  value = local.is_iap_mode ? (
    "https://${local.effective_domain}"
    ) : (
    "gcloud run services proxy ${var.service_name} --project=${var.project_id} --region=${var.region} --port=8080"
  )
}
