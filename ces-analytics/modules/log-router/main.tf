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
  router_apis = [
    "cloudfunctions.googleapis.com",
    "cloudbuild.googleapis.com",
    "run.googleapis.com",
    "artifactregistry.googleapis.com",
    "firestore.googleapis.com",
    "storage.googleapis.com",
  ]

  router_sa_email = var.enable_iam_management ? google_service_account.router[0].email : var.existing_pipeline_sa_email
}

resource "google_project_service" "router_apis" {
  for_each = toset(local.router_apis)

  project                    = var.project_id
  service                    = each.value
  disable_dependent_services = false
  disable_on_destroy         = false
}

# ------------------------------------------------------------------------------
# Dedicated Least-Privilege Service Account & IAM
# ------------------------------------------------------------------------------

resource "google_service_account" "router" {
  count = var.enable_iam_management ? 1 : 0

  project      = var.project_id
  account_id   = "ces-log-router"
  display_name = "CES Analytics In-Flight Log Router"
  description  = "Least-privilege runtime identity for cxas-log-router (Firestore session stitching & Pub/Sub forwarding)."
}

resource "google_project_iam_member" "router_firestore_user" {
  count = var.enable_iam_management ? 1 : 0

  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${local.router_sa_email}"
}

resource "google_project_iam_member" "router_log_writer" {
  count = var.enable_iam_management ? 1 : 0

  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${local.router_sa_email}"
}

# ------------------------------------------------------------------------------
# Firestore Native Database & 24-Hour Session TTL Policy
# ------------------------------------------------------------------------------

resource "google_firestore_database" "sessions" {
  count = var.create_firestore_database ? 1 : 0

  project     = var.project_id
  name        = var.firestore_database_name
  location_id = var.firestore_location
  type        = "FIRESTORE_NATIVE"

  depends_on = [google_project_service.router_apis]
}

resource "google_firestore_field" "session_mappings_ttl" {
  project    = var.project_id
  database   = var.firestore_database_name
  collection = "session_mappings"
  field      = "expireAt"

  ttl_config {}

  depends_on = [
    google_project_service.router_apis,
    google_firestore_database.sessions,
  ]
}

# ------------------------------------------------------------------------------
# Enriched Pub/Sub Topic (Single Topic — No Regional Fan-Out) -> BigQuery Sub
# ------------------------------------------------------------------------------

resource "google_pubsub_topic" "ces_enriched" {
  project = var.project_id
  name    = "ces-logs-enriched"
  labels  = var.labels
}

resource "google_pubsub_topic_iam_member" "router_enriched_publisher" {
  count = var.enable_iam_management ? 1 : 0

  project = var.project_id
  topic   = google_pubsub_topic.ces_enriched.name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${local.router_sa_email}"
}

resource "google_pubsub_subscription" "enriched_bq_subscription" {
  project = var.project_id
  name    = "ces-logs-enriched-bq-sub"
  topic   = google_pubsub_topic.ces_enriched.name
  labels  = var.labels

  bigquery_config {
    table            = "${var.project_id}.${var.raw_dataset_id}.${var.raw_table_id}"
    use_topic_schema = false
    write_metadata   = true
  }
}

# ------------------------------------------------------------------------------
# Cloud Function Gen2 Source Packaging & Deployment
# ------------------------------------------------------------------------------

resource "google_storage_bucket" "router_source" {
  project                     = var.project_id
  name                        = "${var.project_id}-ces-router-src"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  labels                      = var.labels

  depends_on = [google_project_service.router_apis]
}

data "archive_file" "router_zip" {
  type        = "zip"
  source_dir  = var.source_dir
  output_path = "${path.module}/.build/cxas_log_router.zip"
  excludes = [
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "test_main.py",
    "README.md",
  ]
}

resource "google_storage_bucket_object" "router_zip_object" {
  name   = "cxas_log_router-${data.archive_file.router_zip.output_md5}.zip"
  bucket = google_storage_bucket.router_source.name
  source = data.archive_file.router_zip.output_path
}

resource "google_cloudfunctions2_function" "cxas_log_router" {
  project     = var.project_id
  name        = var.router_function_name
  location    = var.region
  description = "Optional in-flight CES/CXAS log decorator (timestamp normalization, correlation ID stitching, and custom_enricher hook)."
  labels      = var.labels

  build_config {
    runtime     = "python311"
    entry_point = "process"
    source {
      storage_source {
        bucket = google_storage_bucket.router_source.name
        object = google_storage_bucket_object.router_zip_object.name
      }
    }
  }

  service_config {
    min_instance_count               = var.min_instances
    max_instance_count               = var.max_instances
    available_cpu                    = "1"
    available_memory                 = "512Mi"
    max_instance_request_concurrency = 40
    timeout_seconds                  = 60
    service_account_email            = local.router_sa_email
    ingress_settings                 = "ALLOW_INTERNAL_ONLY"

    environment_variables = {
      PUBSUB_PROJECT                = var.project_id
      OUTPUT_PUBSUB_TOPIC           = google_pubsub_topic.ces_enriched.name
      FIRESTORE_PROJECT             = var.project_id
      FIRESTORE_DATABASE            = var.firestore_database_name
      CORRELATION_ID_KEYS           = jsonencode(var.correlation_id_keys)
      MAPPING_RETRY_MAX_AGE_SECONDS = "60"
      FIRESTORE_RPC_TIMEOUT         = "4.0"
      PUBSUB_PUBLISH_TIMEOUT        = "10.0"
    }
  }

  depends_on = [
    google_project_service.router_apis,
    google_firestore_field.session_mappings_ttl,
    google_pubsub_topic_iam_member.router_enriched_publisher,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "router_invoker" {
  count = var.enable_iam_management ? 1 : 0

  project  = var.project_id
  location = var.region
  name     = google_cloudfunctions2_function.cxas_log_router.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${local.router_sa_email}"
}

resource "google_pubsub_subscription" "ingress_to_router" {
  project              = var.project_id
  name                 = "ces-logs-router-push-sub"
  topic                = var.ingress_topic_name
  ack_deadline_seconds = 60
  labels               = var.labels

  retry_policy {
    minimum_backoff = "2s"
    maximum_backoff = "15s"
  }

  push_config {
    push_endpoint = google_cloudfunctions2_function.cxas_log_router.service_config[0].uri

    oidc_token {
      service_account_email = local.router_sa_email
    }
  }

  depends_on = [google_cloud_run_v2_service_iam_member.router_invoker]
}
