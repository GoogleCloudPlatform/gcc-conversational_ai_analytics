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

provider "google" {
  project = var.project_id
  region  = var.region
}

provider "google-beta" {
  project = var.project_id
  region  = var.region
}

data "google_project" "analytics" {
  project_id = var.project_id
}

locals {
  effective_agent_project_ids = length(var.agent_project_ids) > 0 ? distinct(var.agent_project_ids) : [var.project_id]
  effective_dfcx_export_table = var.dfcx_export_table != "" ? var.dfcx_export_table : "${var.raw_dataset_id}.conversation_logs"

  base_apis = [
    "bigquery.googleapis.com",
    "pubsub.googleapis.com",
    "logging.googleapis.com",
    "iam.googleapis.com",
    "cloudresourcemanager.googleapis.com",
  ]
}

resource "google_project_service" "core_apis" {
  for_each = toset(local.base_apis)

  project                    = var.project_id
  service                    = each.value
  disable_dependent_services = false
  disable_on_destroy         = false
}

# ------------------------------------------------------------------------------
# 1. Log Ingestion Module (Always Enabled)
# ------------------------------------------------------------------------------
module "log_ingestion" {
  source = "./modules/log-ingestion"

  project_id                       = var.project_id
  project_number                   = data.google_project.analytics.number
  region                           = var.region
  bigquery_location                = var.bigquery_location
  agent_project_ids                = local.effective_agent_project_ids
  create_log_sinks                 = var.create_log_sinks
  extra_log_sink_writer_identities = var.extra_log_sink_writer_identities
  raw_dataset_id                   = var.raw_dataset_id
  raw_table_id                     = var.raw_table_id
  partition_expiration_days        = var.partition_expiration_days
  deletion_protection              = var.deletion_protection
  enable_direct_bq_subscription    = !var.enable_inflight_router
  enable_dfcx_hybrid               = var.enable_dfcx_hybrid
  create_dfcx_export_table         = var.enable_dfcx_hybrid && var.create_dfcx_export_table && var.dfcx_export_table == ""
  enable_iam_management            = var.enable_iam_management
  labels                           = var.labels

  depends_on = [google_project_service.core_apis]
}

# ------------------------------------------------------------------------------
# 2. Optional In-Flight Log Router Module (cxas-log-router + Firestore)
# ------------------------------------------------------------------------------
module "log_router" {
  count  = var.enable_inflight_router ? 1 : 0
  source = "./modules/log-router"

  project_id                 = var.project_id
  project_number             = data.google_project.analytics.number
  region                     = var.region
  ingress_topic_name         = module.log_ingestion.ingress_topic_name
  raw_dataset_id             = module.log_ingestion.raw_dataset_id
  raw_table_id               = module.log_ingestion.raw_table_id
  router_function_name       = var.router_function_name
  firestore_location         = var.firestore_location
  firestore_database_name    = var.firestore_database_name
  create_firestore_database  = var.create_firestore_database
  correlation_id_keys        = var.correlation_id_keys
  min_instances              = var.router_min_instances
  max_instances              = var.router_max_instances
  enable_iam_management      = var.enable_iam_management
  existing_pipeline_sa_email = var.existing_pipeline_sa_email
  source_dir                 = "${path.module}/functions/cxas-log-router"
  labels                     = var.labels

  depends_on = [module.log_ingestion]
}

# ------------------------------------------------------------------------------
# 3. Dataform Transformation Pipeline Module
# ------------------------------------------------------------------------------
module "dataform_pipeline" {
  count  = var.enable_dataform_pipeline ? 1 : 0
  source = "./modules/dataform-pipeline"

  project_id                 = var.project_id
  project_number             = data.google_project.analytics.number
  region                     = var.region
  bigquery_location          = var.bigquery_location
  raw_dataset_id             = module.log_ingestion.raw_dataset_id
  raw_table_id               = module.log_ingestion.raw_table_id
  analytics_dataset_id       = var.analytics_dataset_id
  partition_expiration_days  = var.partition_expiration_days
  deletion_protection        = var.deletion_protection
  enable_dfcx_hybrid         = var.enable_dfcx_hybrid
  dfcx_export_table          = local.effective_dfcx_export_table
  repository_name            = var.dataform_repository_name
  git_remote_url             = var.dataform_git_remote_url
  git_default_branch         = var.dataform_git_default_branch
  git_commitish              = var.dataform_git_commitish
  git_token_secret_version   = var.dataform_git_token_secret_version
  transcript_cron            = var.dataform_transcript_cron
  scorecards_cron            = var.dataform_scorecards_cron
  seed_dataform_on_apply     = var.seed_dataform_on_apply
  scorecards_timezone        = var.scorecards_timezone
  gemini_model_id            = var.gemini_model_id
  enable_iam_management      = var.enable_iam_management
  existing_dataform_sa_email = var.existing_dataform_sa_email
  dataform_source_dir        = "${path.module}/dataform"
  seed_script_path           = "${path.module}/scripts/seed_dataform_workspace.py"
  labels                     = var.labels

  depends_on = [module.log_ingestion]
}

# ------------------------------------------------------------------------------
# 4. Streamlit Reporting Suite Module (Cloud Run + IAP or Cloud Run IAM)
# ------------------------------------------------------------------------------
module "streamlit_reporting" {
  count  = var.enable_streamlit_reporting ? 1 : 0
  source = "./modules/streamlit-reporting"

  project_id                       = var.project_id
  project_number                   = data.google_project.analytics.number
  region                           = var.region
  service_name                     = var.reporting_service_name
  analytics_dataset_id             = var.enable_dataform_pipeline ? module.dataform_pipeline[0].analytics_dataset_id : var.analytics_dataset_id
  auth_mode                        = var.auth_mode
  iap_members                      = var.iap_members
  allowed_auth_domain              = var.allowed_auth_domain
  custom_domain                    = var.custom_domain
  app_title                        = var.app_title
  logo_url                         = var.logo_url
  enable_dfcx_hybrid               = var.enable_dfcx_hybrid
  enable_gemini_data_analytics_api = var.enable_gemini_data_analytics_api
  gemini_model_id                  = var.gemini_model_id
  scorecard_daily_baseline         = var.scorecard_daily_baseline
  scorecard_authorized_editors     = var.scorecard_authorized_editors
  scorecards_timezone              = var.scorecards_timezone
  cpu                              = var.reporting_cpu
  memory                           = var.reporting_memory
  deploy_container                 = var.deploy_reporting_container
  enable_iam_management            = var.enable_iam_management
  existing_reporting_sa_email      = var.existing_reporting_sa_email
  source_dir                       = "${path.module}/apps/streamlit-reporting"
  labels                           = var.labels

  depends_on = [module.dataform_pipeline]
}
