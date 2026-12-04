# Google Cloud CES / CXAS Analytics Suite

[![Open in Cloud Shell](https://gstatic.com/cloudssh/images/open-btn.svg)](https://shell.cloud.google.com/cloudshell/editor?cloudshell_git_repo=https://github.com/GoogleCloudPlatform/gcc-conversational_ai_analytics&cloudshell_git_branch=dev&cloudshell_tutorial=ces-analytics/cloudshell_tutorial.md)

A turnkey, customer-agnostic **Terraform blueprint + 1-click Cloud Shell wizard** that deploys an end-to-end analytics pipeline, Dataform warehouse, AI Scorecards engine, and 6-page white-label Streamlit reporting suite for **Customer Engagement Suite (CES / CXAS)** agents — with optional **Dialogflow CX Hybrid** migration support and an optional pluggable **`cxas-log-router`** for in-flight decoration.

> **Disclaimer:** This is not an officially supported Google product and is provided under the Apache 2.0 license.
>
> **Deep-Dive Design:** For full component architecture, data-flow sequence diagrams, IAM matrix, and security guardrails, see [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## Architecture

```mermaid
flowchart TB
    subgraph Agents["CES / CXAS Agent Project(s) — Single or Cross-Project"]
        CES["CES / CXAS Agents\n(ces.googleapis.com logs)"]
        Sink["Cloud Logging Sink\n(auto-provisioned per agent project)"]
        CES --> Sink
    end

    subgraph Analytics["Analytics / Datalake Project"]
        Ingress["Pub/Sub Topic\nces-logs-ingress"]
        Sink --> Ingress

        DirectSub["Default (enable_inflight_router = false)\nDirect Pub/Sub BigQuery Subscription\n(Zero compute / Firestore cost)"]
        Router["Optional (enable_inflight_router = true)\ncxas-log-router (Cloud Function Gen2) + Firestore\n• Turn-start timestamp normalization\n• Config-driven correlation ID stitching\n• custom_enricher() hook"]

        Ingress --> DirectSub
        Ingress -.-> Router

        RawBQ[("BigQuery Raw Dataset\nces_exports.cxas_logs")]
        DirectSub --> RawBQ
        Router -.-> RawBQ

        DF["Dataform 3.0 Pipeline\n(Git-Free Seeding or Remote Git CI/CD)\n5-min Incremental + Hourly AI Scorecards"]
        MartBQ[("BigQuery Analytics Mart (ces_analytics)\n• conversation_transcript\n• conversation_metadata\n• conversation_hourly_rollup\n• conversation_node_transitions\n• conversation_tool_executions\n• scorecards / scorecard_results")]
        RawBQ --> DF --> MartBQ

        UI["6-Page White-Label Streamlit Suite (Cloud Run)\n• Executive Summary\n• Agent & Tool Telemetry\n• Conversation Sampling\n• Transcript Explorer\n• AI Scorecards (BQML Gemini)\n• Chat with Data (Gemini Data Analytics + Vertex AI Fallback)"]
        MartBQ --> UI
    end
```

---

## Key Capabilities Out of the Box

| Component | Default Behavior | Optional Extensions |
|---|---|---|
| **Log Ingestion (`modules/log-ingestion`)** | Single-project or cross-project (`agent_project_ids`) Cloud Logging sinks → Pub/Sub → Direct BigQuery Subscription (`ces_exports.cxas_logs`). Zero Cloud Function cost. | Toggle `enable_inflight_router = true` anytime with **zero schema changes**. |
| **In-Flight Log Router (`modules/log-router`)** | Disabled by default (`enable_inflight_router = false`). | Lean single-topic `cxas-log-router` + Firestore (`session_mappings`, 24h TTL): turn-start timestamp normalization, config-driven `CORRELATION_ID_KEYS` stitching, and a clean `custom_enricher(payload, session_state)` hook in `functions/cxas-log-router/custom_hooks.py`. |
| **Dataform Pipeline (`modules/dataform-pipeline`)** | **Git-free workspace seeding** via Dataform API (zero GitHub fork or PAT needed). Unified `conversation_id = COALESCE(external_call_id, session_id)` grain + commented generic KPI heuristics. | Set `enable_dfcx_hybrid = true` for unified CES + Dialogflow CX stitching; set `dataform_git_remote_url` for Git-backed CI/CD. |
| **Reporting Suite (`modules/streamlit-reporting`)** | 6 brand-neutral pages (`DM Sans` + `JetBrains Mono`, Light/Dark toggle, white-label `app_title` & `logo_url`). Enterprise **Cloud IAP + HTTPS LB** (`auth_mode = "iap"`). | Switch to `auth_mode = "cloud_run_iam"` for zero-LB instant access via `gcloud run services proxy`. |
| **Chat with Data (`6_Chat_with_Data.py`)** | **Google Cloud Gemini Data Analytics API** primary engine with automatic seamless fallback to **Vertex AI Gemini Text-to-SQL** (read-only SQL validator + 5 GB dry-run cap + Plotly charts). | Toggle `enable_gemini_data_analytics_api` or customize `gemini_model_id`. |
| **Synthetic Demo Generator (`demo/`)** | Included CLI script (`demo/generate_demo_data.py`) + wizard prompt to seed 60 realistic CES/CXAS (and optional Hybrid) conversations and trigger Dataform. | Test-drive all 6 dashboard pages within ~2 minutes before live traffic arrives. |

---

## Quickstart (Option 1: 1-Click Cloud Shell Wizard)

1. Click the **Open in Cloud Shell** button at the top of this README (or clone the repo locally).
2. Run the interactive wizard:

```bash
cd ces-analytics
./wizard/deploy.sh
```

The wizard prompts for your project topology (single vs. cross-project), optional router/hybrid flags, auth mode, and demo data seeding, then writes `terraform.tfvars` and executes Terraform.

---

## Quickstart (Option 2: Standard Terraform)

```bash
cd ces-analytics
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your project_id, agent_project_ids, and iap_members
terraform init
terraform plan
terraform apply
```

### Seed Synthetic Demo Data (Optional)

```bash
python3 demo/generate_demo_data.py \
  --project-id YOUR_ANALYTICS_PROJECT_ID \
  --region us-central1 \
  --count 60 \
  --trigger-dataform
```

---

## Composable Module Structure

```text
ces-analytics/
├── main.tf / variables.tf / outputs.tf   # Composable root blueprint
├── wizard/                               # 1-click interactive CLI wizard + tests
├── modules/
│   ├── log-ingestion/                    # Cloud Logging sinks, Pub/Sub ingress, raw BQ tables, direct BQ sub
│   ├── log-router/                       # Optional cxas-log-router Gen2 Function + Firestore TTL
│   ├── dataform-pipeline/                # Dataform repo, analytics BQ dataset/tables, Git-free seeder & schedules
│   └── streamlit-reporting/              # Cloud Run, least-privilege SA, IAP HTTPS LB or cloud_run_iam mode
├── functions/cxas-log-router/            # Lean router Python code + custom_hooks.py + pytest suite
├── dataform/                             # Dataform 3.0 SQLX models + utterance_normalizer.js
├── apps/streamlit-reporting/             # 6-page white-label Streamlit suite + Chat with Data + pytest suite
├── demo/                                 # Synthetic CES/CXAS conversation generator + tests
└── scripts/                              # Git-free Dataform seeder & OSS hygiene verification script
```

---

## Enterprise IAM Governance Opt-Out

By default (`enable_iam_management = true`), Terraform creates three least-privilege Service Accounts (`ces-log-router`, `ces-dataform`, `ces-reporting`) and binds exact roles.

For locked-down organizations where deployers do not hold `roles/resourcemanager.projectIamAdmin`, set:

```hcl
enable_iam_management       = false
existing_dataform_sa_email  = "ces-dataform@your-project.iam.gserviceaccount.com"
existing_reporting_sa_email = "ces-reporting@your-project.iam.gserviceaccount.com"
existing_pipeline_sa_email  = "ces-log-router@your-project.iam.gserviceaccount.com" # if router enabled
```

---

## Local Verification & Testing

```bash
# Run full Apache 2.0 header, IP sanitization, Python 3.11 compile, and terraform fmt checks
./scripts/verify_oss_hygiene.sh

# Validate Terraform configuration
terraform init -backend=false && terraform validate

# Run unit tests
python3 -m pytest functions/cxas-log-router apps/streamlit-reporting/utils wizard demo
```
