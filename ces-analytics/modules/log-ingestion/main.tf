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
  partition_expiration_ms = var.partition_expiration_days * 24 * 60 * 60 * 1000
  pubsub_service_agent    = "serviceAccount:service-${var.project_number}@gcp-sa-pubsub.iam.gserviceaccount.com"
  agent_projects_set      = var.create_log_sinks ? toset(var.agent_project_ids) : toset([])
}

# ------------------------------------------------------------------------------
# BigQuery Raw Dataset & Tables
# ------------------------------------------------------------------------------

resource "google_bigquery_dataset" "raw" {
  project                    = var.project_id
  dataset_id                 = var.raw_dataset_id
  friendly_name              = "CES / CXAS Raw Log Exports"
  description                = "Raw conversation logs exported from Customer Engagement Suite (CES/CXAS) and optional Dialogflow CX agents."
  location                   = var.bigquery_location
  delete_contents_on_destroy = !var.deletion_protection
  labels                     = var.labels
}

resource "google_bigquery_table" "ces_logs" {
  project                  = var.project_id
  dataset_id               = google_bigquery_dataset.raw.dataset_id
  table_id                 = var.raw_table_id
  friendly_name            = var.raw_table_id
  description              = "Raw CES/CXAS interaction logs streamed via Pub/Sub BigQuery Subscription (direct or decorated by cxas-log-router)."
  deletion_protection      = var.deletion_protection
  require_partition_filter = true
  labels                   = var.labels

  time_partitioning {
    type          = "HOUR"
    field         = "publish_time"
    expiration_ms = local.partition_expiration_ms
  }

  schema = jsonencode([
    {
      name        = "data"
      type        = "JSON"
      mode        = "NULLABLE"
      description = "Raw or decorated CES/CXAS Cloud Logging JSON payload."
    },
    {
      name        = "publish_time"
      type        = "TIMESTAMP"
      mode        = "REQUIRED"
      description = "Timestamp when the message was published to Pub/Sub (hourly partition key)."
    },
    {
      name        = "message_id"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Unique Pub/Sub message ID."
    },
    {
      name        = "attributes"
      type        = "JSON"
      mode        = "NULLABLE"
      description = "Pub/Sub message attributes."
    },
    {
      name        = "subscription_name"
      type        = "STRING"
      mode        = "REQUIRED"
      description = "Pub/Sub BigQuery subscription resource name."
    }
  ])
}

resource "google_bigquery_table" "dfcx_conversation_logs" {
  count = var.enable_dfcx_hybrid && var.create_dfcx_export_table ? 1 : 0

  project                  = var.project_id
  dataset_id               = google_bigquery_dataset.raw.dataset_id
  table_id                 = "conversation_logs"
  friendly_name            = "Dialogflow CX Conversation Logs"
  description              = "Optional Dialogflow CX BigQuery export table for Hybrid CES/CXAS + DFCX analytics."
  deletion_protection      = var.deletion_protection
  require_partition_filter = false
  labels                   = var.labels

  time_partitioning {
    type          = "DAY"
    field         = "request_time"
    expiration_ms = local.partition_expiration_ms
  }

  schema = jsonencode([
    { name = "project_id", type = "STRING", mode = "NULLABLE" },
    { name = "agent_id", type = "STRING", mode = "NULLABLE" },
    { name = "conversation_name", type = "STRING", mode = "NULLABLE" },
    { name = "turn_position", type = "INTEGER", mode = "NULLABLE" },
    { name = "request_time", type = "TIMESTAMP", mode = "NULLABLE" },
    { name = "insertion_time", type = "TIMESTAMP", mode = "NULLABLE" },
    { name = "language_code", type = "STRING", mode = "NULLABLE" },
    { name = "request", type = "JSON", mode = "NULLABLE" },
    { name = "response", type = "JSON", mode = "NULLABLE" },
    { name = "partial_responses", type = "JSON", mode = "NULLABLE" },
    { name = "derived_data", type = "JSON", mode = "NULLABLE" },
    { name = "conversation_signals", type = "JSON", mode = "NULLABLE" }
  ])
}

# ------------------------------------------------------------------------------
# Pub/Sub Ingress Topic & Cloud Logging Sinks (Single or Cross-Project)
# ------------------------------------------------------------------------------

resource "google_pubsub_topic" "ces_ingress" {
  project = var.project_id
  name    = "ces-logs-ingress"
  labels  = var.labels
}

resource "google_logging_project_sink" "ces_agent_sinks" {
  for_each = local.agent_projects_set

  project                = each.value
  name                   = "ces-analytics-log-sink"
  description            = "Routes Customer Engagement Suite (CES/CXAS) interaction logs to the analytics Pub/Sub ingress topic."
  destination            = "pubsub.googleapis.com/${google_pubsub_topic.ces_ingress.id}"
  filter                 = <<-EOT
    logName:("ces.googleapis.com")
    AND jsonPayload.diagnosticInfo:*
  EOT
  unique_writer_identity = true
}

resource "google_pubsub_topic_iam_member" "sink_publishers" {
  for_each = var.enable_iam_management ? google_logging_project_sink.ces_agent_sinks : {}

  project = var.project_id
  topic   = google_pubsub_topic.ces_ingress.name
  role    = "roles/pubsub.publisher"
  member  = each.value.writer_identity
}

resource "google_pubsub_topic_iam_member" "extra_sink_publishers" {
  for_each = var.enable_iam_management ? toset(var.extra_log_sink_writer_identities) : toset([])

  project = var.project_id
  topic   = google_pubsub_topic.ces_ingress.name
  role    = "roles/pubsub.publisher"
  member  = each.value
}

# ------------------------------------------------------------------------------
# Pub/Sub Service Agent BigQuery Grants & Direct BigQuery Subscription
# ------------------------------------------------------------------------------

resource "google_bigquery_dataset_iam_member" "pubsub_bq_editor" {
  count = var.enable_iam_management ? 1 : 0

  project    = var.project_id
  dataset_id = google_bigquery_dataset.raw.dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = local.pubsub_service_agent
}

resource "google_bigquery_dataset_iam_member" "pubsub_bq_metadata" {
  count = var.enable_iam_management ? 1 : 0

  project    = var.project_id
  dataset_id = google_bigquery_dataset.raw.dataset_id
  role       = "roles/bigquery.metadataViewer"
  member     = local.pubsub_service_agent
}

resource "google_pubsub_subscription" "direct_bq_subscription" {
  count = var.enable_direct_bq_subscription ? 1 : 0

  project = var.project_id
  name    = "ces-logs-direct-bq-sub"
  topic   = google_pubsub_topic.ces_ingress.name
  labels  = var.labels

  bigquery_config {
    table            = "${var.project_id}.${google_bigquery_dataset.raw.dataset_id}.${google_bigquery_table.ces_logs.table_id}"
    use_topic_schema = false
    write_metadata   = true
  }

  depends_on = [
    google_bigquery_table.ces_logs,
    google_bigquery_dataset_iam_member.pubsub_bq_editor,
    google_bigquery_dataset_iam_member.pubsub_bq_metadata,
  ]
}
