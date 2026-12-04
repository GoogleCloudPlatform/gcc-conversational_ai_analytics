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

locals {
  is_iap_mode = var.auth_mode == "iap"

  reporting_apis = concat(
    [
      "run.googleapis.com",
      "cloudbuild.googleapis.com",
      "artifactregistry.googleapis.com",
      "aiplatform.googleapis.com",
    ],
    local.is_iap_mode ? ["compute.googleapis.com", "iap.googleapis.com"] : [],
    var.enable_gemini_data_analytics_api ? ["geminidataanalytics.googleapis.com"] : []
  )

  reporting_sa_email = var.enable_iam_management ? google_service_account.reporting[0].email : var.existing_reporting_sa_email

  source_hash = sha256(join("", [
    for f in sort(fileset(var.source_dir, "**")) :
    filesha256("${var.source_dir}/${f}")
    if !startswith(f, ".venv/") && !startswith(f, "__pycache__/") && !startswith(f, ".pytest_cache/")
  ]))

  ingress_setting = local.is_iap_mode ? "internal-and-cloud-load-balancing" : "all"

  normalized_iap_members = distinct([
    for m in var.iap_members : (
      can(regex("^(user|group|serviceAccount|domain|principal|principalSet):", trimspace(m)))
      ? trimspace(m)
      : "user:${trimspace(m)}"
    )
    if trimspace(m) != ""
  ])

  env_vars_str = join(",", compact([
    "GCP_PROJECT_ID=${var.project_id}",
    "GCP_PROJECT_NUMBER=${var.project_number}",
    "GCP_REGION=${var.region}",
    "BQ_DATASET_ID=${var.analytics_dataset_id}",
    "AUTH_MODE=${var.auth_mode}",
    "ALLOWED_AUTH_DOMAIN=${var.allowed_auth_domain}",
    "APP_TITLE=${var.app_title}",
    "LOGO_URL=${var.logo_url}",
    "ENABLE_DFCX_HYBRID=${var.enable_dfcx_hybrid ? "true" : "false"}",
    "ENABLE_GEMINI_DATA_ANALYTICS_API=${var.enable_gemini_data_analytics_api ? "true" : "false"}",
    "GEMINI_MODEL_ID=${var.gemini_model_id}",
    "SCORECARD_DAILY_BASELINE=${var.scorecard_daily_baseline}",
    "SCORECARD_AUTHORIZED_EDITORS=${var.scorecard_authorized_editors}",
    "SCORECARDS_TIMEZONE=${var.scorecards_timezone}",
  ]))
}

resource "google_project_service" "reporting_apis" {
  for_each = toset(local.reporting_apis)

  project                    = var.project_id
  service                    = each.value
  disable_dependent_services = false
  disable_on_destroy         = false
}

resource "google_project_service_identity" "iap_sa" {
  count      = local.is_iap_mode ? 1 : 0
  provider   = google-beta
  project    = var.project_id
  service    = "iap.googleapis.com"
  depends_on = [google_project_service.reporting_apis]
}

# ------------------------------------------------------------------------------
# Dedicated Least-Privilege Runtime Service Account & IAM
# ------------------------------------------------------------------------------

resource "google_service_account" "reporting" {
  count = var.enable_iam_management ? 1 : 0

  project      = var.project_id
  account_id   = "ces-reporting"
  display_name = "CES Analytics Streamlit Reporting"
  description  = "Least-privilege read-only BigQuery + Vertex AI runtime identity for the Streamlit Reporting Suite."
}

resource "google_project_iam_member" "reporting_roles" {
  for_each = var.enable_iam_management ? toset([
    "roles/bigquery.jobUser",
    "roles/bigquery.readSessionUser",
    "roles/aiplatform.user",
    "roles/logging.logWriter",
  ]) : toset([])

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${local.reporting_sa_email}"
}

resource "google_bigquery_dataset_iam_member" "reporting_dataset_viewer" {
  count = var.enable_iam_management ? 1 : 0

  project    = var.project_id
  dataset_id = var.analytics_dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${local.reporting_sa_email}"
}

# Narrow table-level write permissions ONLY on the two AI Scorecards tables
resource "google_bigquery_table_iam_member" "reporting_scorecards_editor" {
  count = var.enable_iam_management ? 1 : 0

  project    = var.project_id
  dataset_id = var.analytics_dataset_id
  table_id   = "scorecards"
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${local.reporting_sa_email}"
}

resource "google_bigquery_table_iam_member" "reporting_scorecard_results_editor" {
  count = var.enable_iam_management ? 1 : 0

  project    = var.project_id
  dataset_id = var.analytics_dataset_id
  table_id   = "scorecard_results"
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${local.reporting_sa_email}"
}

# ------------------------------------------------------------------------------
# Cloud Run Service Deployment (Source-Based Build via Cloud Build)
# ------------------------------------------------------------------------------

resource "null_resource" "deploy_reporting" {
  count = var.deploy_container ? 1 : 0

  triggers = {
    source_hash     = local.source_hash
    project_id      = var.project_id
    region          = var.region
    service_name    = var.service_name
    service_account = local.reporting_sa_email
    ingress         = local.ingress_setting
    env_vars        = local.env_vars_str
    cpu             = var.cpu
    memory          = var.memory
  }

  provisioner "local-exec" {
    command = <<-EOT
      gcloud run deploy "${var.service_name}" \
        --source="${var.source_dir}" \
        --project="${var.project_id}" \
        --region="${var.region}" \
        --service-account="${local.reporting_sa_email}" \
        --ingress="${local.ingress_setting}" \
        --no-allow-unauthenticated \
        --cpu="${var.cpu}" \
        --memory="${var.memory}" \
        --timeout=3600 \
        --set-env-vars="^|^${replace(local.env_vars_str, ",", "|")}" \
        --quiet
    EOT
  }

  depends_on = [
    google_project_service.reporting_apis,
    google_project_iam_member.reporting_roles,
    google_bigquery_dataset_iam_member.reporting_dataset_viewer,
  ]
}

# ------------------------------------------------------------------------------
# Mode A: Cloud Run IAM Direct Access (Zero Load Balancer, Fast Start)
# ------------------------------------------------------------------------------

resource "google_cloud_run_v2_service_iam_member" "direct_invokers" {
  for_each = !local.is_iap_mode && var.deploy_container ? toset(local.normalized_iap_members) : toset([])

  project  = var.project_id
  location = var.region
  name     = var.service_name
  role     = "roles/run.invoker"
  member   = each.value

  depends_on = [null_resource.deploy_reporting]
}

# ------------------------------------------------------------------------------
# Mode B: External HTTPS Load Balancer + Cloud IAP (Enterprise Default)
# ------------------------------------------------------------------------------

resource "google_cloud_run_v2_service_iam_binding" "iap_invoker" {
  count = local.is_iap_mode && var.deploy_container ? 1 : 0

  project  = var.project_id
  location = var.region
  name     = var.service_name
  role     = "roles/run.invoker"
  members = [
    "serviceAccount:service-${var.project_number}@gcp-sa-iap.iam.gserviceaccount.com"
  ]

  depends_on = [
    google_project_service_identity.iap_sa,
    null_resource.deploy_reporting,
  ]
}

resource "google_compute_global_address" "reporting_ip" {
  count      = local.is_iap_mode ? 1 : 0
  project    = var.project_id
  name       = "${var.service_name}-ip"
  depends_on = [google_project_service.reporting_apis]
}

resource "google_compute_region_network_endpoint_group" "reporting_neg" {
  count                 = local.is_iap_mode ? 1 : 0
  project               = var.project_id
  name                  = "${var.service_name}-neg"
  network_endpoint_type = "SERVERLESS"
  region                = var.region

  cloud_run {
    service = var.service_name
  }

  depends_on = [
    google_project_service.reporting_apis,
    null_resource.deploy_reporting,
  ]
}

resource "google_compute_backend_service" "reporting_backend" {
  count                 = local.is_iap_mode ? 1 : 0
  project               = var.project_id
  name                  = "${var.service_name}-backend"
  protocol              = "HTTP"
  port_name             = "http"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  timeout_sec           = 30

  backend {
    group = google_compute_region_network_endpoint_group.reporting_neg[0].id
  }

  iap {
    enabled = true
  }

  depends_on = [google_project_service.reporting_apis]
}

resource "google_iap_web_backend_service_iam_binding" "iap_access" {
  count = local.is_iap_mode && length(local.normalized_iap_members) > 0 ? 1 : 0

  project             = var.project_id
  web_backend_service = google_compute_backend_service.reporting_backend[0].name
  role                = "roles/iap.httpsResourceAccessor"
  members             = local.normalized_iap_members
}

locals {
  effective_domain = local.is_iap_mode ? (
    var.custom_domain != "" ? var.custom_domain : "${google_compute_global_address.reporting_ip[0].address}.nip.io"
  ) : ""
}

resource "google_compute_managed_ssl_certificate" "reporting_ssl" {
  count   = local.is_iap_mode ? 1 : 0
  project = var.project_id
  name    = "${var.service_name}-ssl-cert"

  managed {
    domains = [local.effective_domain]
  }
}

resource "google_compute_url_map" "reporting_url_map" {
  count           = local.is_iap_mode ? 1 : 0
  project         = var.project_id
  name            = "${var.service_name}-url-map"
  default_service = google_compute_backend_service.reporting_backend[0].id
}

resource "google_compute_target_https_proxy" "reporting_https_proxy" {
  count            = local.is_iap_mode ? 1 : 0
  project          = var.project_id
  name             = "${var.service_name}-https-proxy"
  url_map          = google_compute_url_map.reporting_url_map[0].id
  ssl_certificates = [google_compute_managed_ssl_certificate.reporting_ssl[0].id]
}

resource "google_compute_global_forwarding_rule" "reporting_https_rule" {
  count                 = local.is_iap_mode ? 1 : 0
  project               = var.project_id
  name                  = "${var.service_name}-https-rule"
  ip_protocol           = "TCP"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  port_range            = "443"
  target                = google_compute_target_https_proxy.reporting_https_proxy[0].id
  ip_address            = google_compute_global_address.reporting_ip[0].id
}
