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
  dataform_apis = [
    "dataform.googleapis.com",
    "aiplatform.googleapis.com",
    "secretmanager.googleapis.com",
  ]

  dataform_sa_email       = var.enable_iam_management ? google_service_account.dataform[0].email : var.existing_dataform_sa_email
  dataform_service_agent  = "service-${var.project_number}@gcp-sa-dataform.iam.gserviceaccount.com"
  partition_expiration_ms = var.partition_expiration_days * 24 * 60 * 60 * 1000

  dataform_files_hash = sha256(join("", [
    for f in sort(fileset(var.dataform_source_dir, "**")) :
    filesha256("${var.dataform_source_dir}/${f}")
    if !startswith(f, "node_modules/") && !startswith(f, ".git/")
  ]))
}

resource "google_project_service" "dataform_apis" {
  for_each = toset(local.dataform_apis)

  project                    = var.project_id
  service                    = each.value
  disable_dependent_services = false
  disable_on_destroy         = false
}

resource "google_project_service_identity" "dataform_agent" {
  provider   = google-beta
  project    = var.project_id
  service    = "dataform.googleapis.com"
  depends_on = [google_project_service.dataform_apis]
}

# ------------------------------------------------------------------------------
# Dedicated Dataform Execution Service Account & IAM
# ------------------------------------------------------------------------------

resource "google_service_account" "dataform" {
  count = var.enable_iam_management ? 1 : 0

  project      = var.project_id
  account_id   = "ces-dataform"
  display_name = "CES Analytics Dataform Executor"
  description  = "Dedicated execution identity for CES/CXAS Dataform SQLX pipelines and BQML AI Scorecards."
}

resource "google_project_iam_member" "dataform_bq_job_user" {
  count = var.enable_iam_management ? 1 : 0

  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${local.dataform_sa_email}"
}

resource "google_project_iam_member" "dataform_aiplatform_user" {
  count = var.enable_iam_management ? 1 : 0

  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${local.dataform_sa_email}"
}

resource "google_service_account_iam_member" "dataform_agent_token_creator" {
  count = var.enable_iam_management ? 1 : 0

  service_account_id = google_service_account.dataform[0].name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:${local.dataform_service_agent}"

  depends_on = [google_project_service_identity.dataform_agent]
}

resource "google_service_account_iam_member" "dataform_agent_sa_user" {
  count = var.enable_iam_management ? 1 : 0

  service_account_id = google_service_account.dataform[0].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${local.dataform_service_agent}"

  depends_on = [google_project_service_identity.dataform_agent]
}

# ------------------------------------------------------------------------------
# BigQuery Analytics Dataset & Starter Scorecard Tables
# ------------------------------------------------------------------------------

resource "google_bigquery_dataset" "analytics" {
  project                    = var.project_id
  dataset_id                 = var.analytics_dataset_id
  friendly_name              = "CES / CXAS Analytics Mart"
  description                = "Materialized conversation transcripts, conversation-grain KPIs, telemetry rollups, and AI Scorecards built by Dataform."
  location                   = var.bigquery_location
  delete_contents_on_destroy = !var.deletion_protection
  labels                     = var.labels
}

resource "google_bigquery_dataset_iam_member" "dataform_raw_viewer" {
  count = var.enable_iam_management ? 1 : 0

  project    = var.project_id
  dataset_id = var.raw_dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${local.dataform_sa_email}"
}

resource "google_bigquery_dataset_iam_member" "dataform_analytics_editor" {
  count = var.enable_iam_management ? 1 : 0

  project    = var.project_id
  dataset_id = google_bigquery_dataset.analytics.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${local.dataform_sa_email}"
}

resource "google_bigquery_table" "scorecards" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.analytics.dataset_id
  table_id            = "scorecards"
  friendly_name       = "AI Conversation Scorecards"
  description         = "Versioned plain-English AI Conversation Scorecard definitions managed via the Streamlit Reporting Suite."
  deletion_protection = var.deletion_protection
  labels              = var.labels

  schema = jsonencode([
    { name = "scorecard_id", type = "STRING", mode = "REQUIRED" },
    { name = "version", type = "INT64", mode = "REQUIRED" },
    { name = "is_latest_version", type = "BOOL", mode = "REQUIRED" },
    { name = "title", type = "STRING", mode = "REQUIRED" },
    { name = "question", type = "STRING", mode = "REQUIRED" },
    { name = "answer_type", type = "STRING", mode = "REQUIRED" },
    { name = "possible_answers", type = "STRING", mode = "REPEATED" },
    { name = "allow_na", type = "BOOL", mode = "NULLABLE" },
    { name = "sample_mode", type = "STRING", mode = "NULLABLE" },
    { name = "sample_value", type = "FLOAT64", mode = "NULLABLE" },
    { name = "effective_daily_sample", type = "INT64", mode = "NULLABLE" },
    { name = "est_daily_cost_usd", type = "FLOAT64", mode = "NULLABLE" },
    { name = "start_date", type = "DATE", mode = "NULLABLE" },
    { name = "end_date", type = "DATE", mode = "NULLABLE" },
    { name = "filter_platform", type = "STRING", mode = "NULLABLE" },
    { name = "filter_sub_agent", type = "STRING", mode = "NULLABLE" },
    { name = "min_turns", type = "INT64", mode = "NULLABLE" },
    { name = "model_endpoint", type = "STRING", mode = "NULLABLE" },
    { name = "status", type = "STRING", mode = "NULLABLE" },
    { name = "created_by", type = "STRING", mode = "NULLABLE" },
    { name = "created_at", type = "TIMESTAMP", mode = "NULLABLE" },
    { name = "updated_at", type = "TIMESTAMP", mode = "NULLABLE" }
  ])
}

resource "google_bigquery_table" "scorecard_results" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.analytics.dataset_id
  table_id            = "scorecard_results"
  friendly_name       = "AI Scorecard Results"
  description         = "BQML Gemini evaluation results for AI Conversation Scorecards."
  deletion_protection = var.deletion_protection
  clustering          = ["scorecard_id", "version", "conversation_id"]
  labels              = var.labels

  time_partitioning {
    type          = "DAY"
    field         = "call_date"
    expiration_ms = local.partition_expiration_ms
  }

  schema = jsonencode([
    { name = "scorecard_id", type = "STRING", mode = "REQUIRED" },
    { name = "version", type = "INT64", mode = "REQUIRED" },
    { name = "conversation_id", type = "STRING", mode = "REQUIRED" },
    { name = "session_id", type = "STRING", mode = "NULLABLE" },
    { name = "session_start_time", type = "TIMESTAMP", mode = "NULLABLE" },
    { name = "call_date", type = "DATE", mode = "REQUIRED" },
    { name = "sample_hash_rank", type = "INT64", mode = "NULLABLE" },
    { name = "agent_platform", type = "STRING", mode = "NULLABLE" },
    { name = "final_sub_agent", type = "STRING", mode = "NULLABLE" },
    { name = "heuristic_outcome", type = "STRING", mode = "NULLABLE" },
    { name = "number_of_turns", type = "INT64", mode = "NULLABLE" },
    { name = "answer_value", type = "STRING", mode = "NULLABLE" },
    { name = "numeric_value", type = "FLOAT64", mode = "NULLABLE" },
    { name = "cited_turn", type = "INT64", mode = "NULLABLE" },
    { name = "reasoning", type = "STRING", mode = "NULLABLE" },
    { name = "prompt_tokens", type = "INT64", mode = "NULLABLE" },
    { name = "output_tokens", type = "INT64", mode = "NULLABLE" },
    { name = "actual_cost_usd", type = "FLOAT64", mode = "NULLABLE" },
    { name = "execution_mode", type = "STRING", mode = "NULLABLE" },
    { name = "scored_at", type = "TIMESTAMP", mode = "NULLABLE" }
  ])
}

# ------------------------------------------------------------------------------
# Dataform Repository, Release Config & Scheduled Workflows
# ------------------------------------------------------------------------------

resource "google_dataform_repository" "repo" {
  provider        = google-beta
  project         = var.project_id
  region          = var.region
  name            = var.repository_name
  display_name    = var.repository_name
  service_account = local.dataform_sa_email
  deletion_policy = var.deletion_protection ? "DELETE" : "FORCE"
  labels          = var.labels

  dynamic "git_remote_settings" {
    for_each = var.git_remote_url != "" ? [1] : []
    content {
      url                                 = var.git_remote_url
      default_branch                      = var.git_default_branch
      authentication_token_secret_version = var.git_token_secret_version != "" ? var.git_token_secret_version : null
    }
  }

  workspace_compilation_overrides {
    default_database = var.project_id
    schema_suffix    = ""
  }

  depends_on = [
    google_project_service.dataform_apis,
    google_service_account_iam_member.dataform_agent_token_creator,
    google_service_account_iam_member.dataform_agent_sa_user,
  ]
}

resource "google_dataform_repository_release_config" "production" {
  provider      = google-beta
  project       = var.project_id
  region        = var.region
  repository    = google_dataform_repository.repo.name
  name          = "production"
  git_commitish = var.git_commitish
  time_zone     = "UTC"

  code_compilation_config {
    default_database = var.project_id
    default_schema   = google_bigquery_dataset.analytics.dataset_id
    default_location = var.bigquery_location
    vars = {
      rawDataset          = var.raw_dataset_id
      rawTable            = var.raw_table_id
      enableDfcxHybrid    = var.enable_dfcx_hybrid ? "true" : "false"
      dfcxExportTable     = var.dfcx_export_table
      scorecardsTimezone  = var.scorecards_timezone
      geminiModelEndpoint = var.gemini_model_id
    }
  }
}

resource "google_dataform_repository_workflow_config" "ces_analytics" {
  provider       = google-beta
  project        = var.project_id
  region         = var.region
  repository     = google_dataform_repository.repo.name
  name           = "ces-analytics-5min"
  release_config = google_dataform_repository_release_config.production.id
  cron_schedule  = var.transcript_cron
  time_zone      = "UTC"

  invocation_config {
    included_tags                            = ["ces-analytics"]
    transitive_dependencies_included         = true
    transitive_dependents_included           = false
    fully_refresh_incremental_tables_enabled = false
  }
}

resource "google_dataform_repository_workflow_config" "scorecards" {
  provider       = google-beta
  project        = var.project_id
  region         = var.region
  repository     = google_dataform_repository.repo.name
  name           = "ces-scorecards-hourly"
  release_config = google_dataform_repository_release_config.production.id
  cron_schedule  = var.scorecards_cron
  time_zone      = "UTC"

  invocation_config {
    included_tags                            = ["scorecards"]
    transitive_dependencies_included         = false
    transitive_dependents_included           = false
    fully_refresh_incremental_tables_enabled = false
  }
}

# Git-free workspace seeder (runs only when no external Git remote is configured)
resource "null_resource" "seed_dataform_workspace" {
  count = var.git_remote_url == "" && var.seed_dataform_on_apply ? 1 : 0

  triggers = {
    source_hash        = local.dataform_files_hash
    repository_id      = google_dataform_repository.repo.id
    release_config_id  = google_dataform_repository_release_config.production.id
    enable_dfcx_hybrid = tostring(var.enable_dfcx_hybrid)
  }

  provisioner "local-exec" {
    command = <<-EOT
      python3 "${var.seed_script_path}" \
        --project-id "${var.project_id}" \
        --region "${var.region}" \
        --repository "${google_dataform_repository.repo.name}" \
        --source-dir "${var.dataform_source_dir}" \
        --release-config "${google_dataform_repository_release_config.production.name}" \
        --git-branch "${var.git_default_branch}" \
        --analytics-dataset "${google_bigquery_dataset.analytics.dataset_id}" \
        --bigquery-location "${var.bigquery_location}" \
        --raw-dataset "${var.raw_dataset_id}" \
        --raw-table "${var.raw_table_id}" \
        --enable-dfcx-hybrid "${var.enable_dfcx_hybrid ? "true" : "false"}" \
        --dfcx-export-table "${var.dfcx_export_table}" \
        --scorecards-timezone "${var.scorecards_timezone}" \
        --gemini-model-id "${var.gemini_model_id}"
    EOT
  }

  depends_on = [
    google_dataform_repository_release_config.production,
    google_bigquery_table.scorecards,
    google_bigquery_table.scorecard_results,
    google_bigquery_dataset_iam_member.dataform_raw_viewer,
    google_bigquery_dataset_iam_member.dataform_analytics_editor,
  ]
}
