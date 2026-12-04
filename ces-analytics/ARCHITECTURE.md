# System Architecture & Technical Design: CES / CXAS Analytics Suite

> **Document Scope:** Authoritative technical design and architecture reference for the open-source **Google Cloud Customer Engagement Suite (CES / CXAS) Analytics Suite** (`ces-analytics/`).
> **Audience:** Cloud Architects, Data Engineers, Conversational AI Engineers, Security Reviewers, and Customer Engineering teams deploying or extending this solution.

---

## 1. Executive Overview

The **CES / CXAS Analytics Suite** is a serverless, customer-agnostic reference architecture and composable Terraform blueprint that converts raw **Google Cloud Customer Engagement Suite (CES / CXAS)** Cloud Logging telemetry — and optionally **Dialogflow CX (DFCX)** BigQuery conversation exports during hybrid migrations — into a partitioned BigQuery analytics mart, automated LLM quality scorecards, and an interactive 6-page reporting and conversational analytics web application.

### Core Design Principles
1. **Zero-Friction Day-1 Adoption:** Works out of the box for any CES/CXAS customer via a 1-click Cloud Shell wizard (`wizard/deploy.sh`) with zero mandatory GitHub forks, zero Personal Access Tokens (PATs), zero telephony prerequisites, and an included synthetic demo data seeder.
2. **Schema-Invariant Toggleability:** Switching between direct zero-compute ingestion (`enable_inflight_router = false`) and in-flight decoration (`enable_inflight_router = true`) preserves the exact same raw BigQuery schema (`ces_exports.cxas_logs`) — requiring zero table recreation or Dataform rewrites.
3. **Unified Conversation Grain:** Standardizes analytics at `conversation_id = COALESCE(external_call_id, session_id)` so pure session-based deployments work immediately while telephony/chat deployments automatically stitch multi-session journeys whenever an external correlation ID is present.
4. **Cost-Engineered BigQuery Serving:** Heavy JSON parsing, span flattening, and rollups execute incrementally in Dataform; the Streamlit UI queries strictly materialized, partitioned, and clustered tables (never raw logs or live staging views) and switches to hourly rollups for multi-week executive trends.
5. **Defense-in-Depth & Enterprise Governance:** Least-privilege dedicated service accounts (`ces-log-router`, `ces-dataform`, `ces-reporting`), optional centralized IAM opt-out (`enable_iam_management = false`), HTTPS-only Cloud IAP with cryptographic ES256 JWT verification, parameterized BigQuery SQL, and read-only SQL + dry-run byte-cap guardrails on natural-language analytics.

---

## 2. End-to-End System Architecture

```mermaid
flowchart TB
    subgraph AgentProjects["1. Agent Project(s) — Single-Project or Cross-Project"]
        CES["CES / CXAS Agents\n(ces.googleapis.com logs)"]
        DFCX["Optional: Dialogflow CX\n(BigQuery Export Table)"]
        Sink["Cloud Logging Sink\nces-analytics-log-sink\n(per project in agent_project_ids)"]
        CES --> Sink
    end

    subgraph AnalyticsProject["2. Analytics / Datalake GCP Project"]
        Ingress["Pub/Sub Ingress Topic\nces-logs-ingress"]
        Sink -->|"roles/pubsub.publisher"| Ingress

        subgraph DirectMode["Default Mode: enable_inflight_router = false (Zero Compute)"]
            DirectSub["Pub/Sub BigQuery Subscription\nces-logs-direct-bq-sub"]
        end

        subgraph RouterMode["Optional Mode: enable_inflight_router = true"]
            PushSub["Pub/Sub Push Sub\nces-logs-router-push-sub\n(OIDC Auth + 2s-15s Backoff)"]
            Router["Cloud Function Gen2\nces-log-router (Python 3.11)\n• Turn-start timestamp normalization\n• Config-driven correlation ID stitching\n• Fail-open custom_enricher() hook"]
            FS[("Firestore Native DB\nces-analytics-sessions\nCollection: session_mappings\n24h TTL on expireAt")]
            EnrichedTopic["Pub/Sub Topic\nces-logs-enriched"]
            EnrichedSub["Pub/Sub BigQuery Subscription\nces-logs-enriched-bq-sub"]
            PushSub --> Router
            Router <--> FS
            Router --> EnrichedTopic --> EnrichedSub
        end

        Ingress --> DirectSub
        Ingress -.-> PushSub

        subgraph RawLayer["3. Raw Landing Layer (BigQuery: ces_exports)"]
            RawCES[("cxas_logs\nHourly Partitioned (publish_time)\nJSON data + Pub/Sub metadata")]
            RawDFCX[("conversation_logs (Optional)\nDaily Partitioned (request_time)")]
        end

        DirectSub --> RawCES
        EnrichedSub -.-> RawCES
        DFCX -.->|"enable_dfcx_hybrid = true"| RawDFCX

        subgraph TransformLayer["4. Transformation Layer (Dataform 3.0)"]
            Seeder["Git-Free Workspace Seeder\n(or Remote Git CI/CD)"]
            DF["Dataform Repo: ces-analytics\n• ces-analytics-5min (Incremental)\n• ces-scorecards-hourly (BQML)"]
            Seeder --> DF
        end

        subgraph MartLayer["5. Analytics Mart (BigQuery: ces_analytics)"]
            Views["Staging Views\nstg_ces_transcript\nstg_dfcx_transcript"]
            CoreTables["Core Incremental Tables\n• conversation_transcript\n• conversation_metadata\n• conversation_hourly_rollup\n• conversation_node_transitions\n• conversation_tool_executions"]
            ScoreTables["AI Scorecard Tables\n• scorecards\n• scorecard_results"]
            Views --> CoreTables --> ScoreTables
        end

        RawCES --> Views
        RawDFCX -.-> Views
        DF --> MartLayer

        subgraph ServingLayer["6. Reporting & Conversational Analytics Layer"]
            Auth["Access Gate\n• auth_mode='iap': External HTTPS LB (443)\n  + Google-Managed SSL + Cloud IAP\n• auth_mode='cloud_run_iam': Direct Cloud Run IAM"]
            CR["Cloud Run Service: ces-analytics-reporting\nPython 3.11 Slim (Non-Root, XSRF Enabled)\nSA: ces-reporting (Read-Only BQ + Scorecard Tables)"]
            Pages["6-Page White-Label Streamlit Suite\n1. Executive Summary\n2. Agent & Tool Telemetry\n3. Conversation Sampling\n4. Transcript Explorer\n5. AI Scorecards\n6. Chat with Data"]
            Auth --> CR --> Pages
        end

        subgraph AILayer["7. AI / ML Services"]
            GDA["Gemini Data Analytics API\n(Primary Chat with Data Engine)"]
            Vertex["Vertex AI Gemini\n(BQML AI.GENERATE Scorecards +\nChat with Data Fallback)"]
        end

        MartLayer -->|"Parameterized SQL +\nStorage Read API"| CR
        CR <--> GDA
        CR <--> Vertex
        ScoreTables <-->|"BQML AI.GENERATE"| Vertex
    end
```

---

## 3. Component Technical Design

### 3.1 Log Ingestion (`modules/log-ingestion`)
- **Topology Support:** `var.agent_project_ids` accepts 1 to N GCP project IDs (defaulting to `[var.project_id]`). When `create_log_sinks = true`, Terraform provisions a Cloud Logging sink (`ces-analytics-log-sink`) in each agent project filtering:
  ```text
  logName:("ces.googleapis.com")
  AND jsonPayload.diagnosticInfo:*
  ```
- **Cross-Project IAM:** Each sink creates a `unique_writer_identity` that is granted `roles/pubsub.publisher` on the analytics project's `ces-logs-ingress` topic.
- **Raw BigQuery Table (`ces_exports.cxas_logs`):**
  - Hourly partitioned on `publish_time` with `require_partition_filter = true` and configurable retention (`partition_expiration_days = 390`).
  - Uses `use_topic_schema = false` and `write_metadata = true` so the complete raw JSON payload lands in `data JSON` without brittle schema drift failures as CES evolves.

### 3.2 Optional In-Flight Log Router (`modules/log-router` + `functions/cxas-log-router`)
Enabled via `enable_inflight_router = true` when a customer needs stateful, real-time log decoration before BigQuery landing:
- **Zero-Collision Defaults:** Uses a dedicated Cloud Function name (`router_function_name = "ces-log-router"`) and a dedicated **named Firestore Native database** (`firestore_database_name = "ces-analytics-sessions"`) so it never collides with an existing `(default)` Firestore database.
- **Single-Topic Architecture:** Deliberately omits regional fan-out topics (`ces-logs-ingress` → `ces-log-router` → `ces-logs-enriched` → BigQuery Subscription) to minimize Pub/Sub overhead and operational complexity.
- **Processing Pipeline (`main.py`):**
  1. **Input & Envelope Validation:** Rejects malformed Pub/Sub push payloads with HTTP `204` (preventing poison-pill retry storms) and enforces strict allowlist sanitization (`^[A-Za-z0-9._:-]+$`) on session/correlation IDs to mitigate path traversal (CWE-22).
  2. **Correlation ID Extraction & Write-Once Firestore Stitching:** Searches `CORRELATION_ID_KEYS` breadth-first (skipping `toolCall`/`toolResponse`/JSON-RPC envelopes), writes the canonical `external_call_id` atomically via `doc_ref.create()` with a 24-hour `expireAt` TTL, and resolves out-of-order Turn 2+ arrivals via Tier-1 fast in-thread polling (`0.35s + 0.65s`) followed by bounded Tier-2 Pub/Sub `503` retries (`MAPPING_RETRY_MAX_AGE_SECONDS = 60`).
  3. **Turn-Start Timestamp Normalization:** Extracts the earliest `eventTime` from `jsonPayload.diagnosticInfo.messages` and promotes it to top-level `timestamp` (preserving original log write time in `originalTimestamp`) so turn timelines sort accurately across CES and DFCX.
  4. **Customer Hook (`custom_hooks.py`):** Invokes `custom_enricher(payload, session_state)` fail-open, allowing customers to attach custom tags or persist cross-turn state without modifying core router logic.

### 3.3 Dataform 3.0 Transformation Pipeline (`modules/dataform-pipeline` + `dataform/`)
- **Git-Free Default + Enterprise Git Option:**
  - When `dataform_git_remote_url == ""` (default), `scripts/seed_dataform_workspace.py` uploads all bundled `.sqlx`/`.js`/`.yaml` files directly via the Dataform REST API (`:commit` with automatic workspace fallback), compiles the `production` release config, and pins `releaseCompilationResult` — zero GitHub fork or PAT required.
  - When `dataform_git_remote_url != ""`, Terraform configures `git_remote_settings` with optional Secret Manager PAT authentication.
- **DAG & Materialization Strategy:**

```mermaid
flowchart LR
    RawCES[("ces_exports.cxas_logs")] --> StgCES["stg_ces_transcript\n(VIEW)"]
    RawDFCX[("ces_exports.conversation_logs\n(Optional Hybrid)")] -.-> StgDFCX["stg_dfcx_transcript\n(VIEW — 0 rows if disabled)"]

    StgCES --> Tx["conversation_transcript\n(INCREMENTAL · HOUR)\n1 row / (session_id, position)"]
    StgDFCX --> Tx

    Tx --> Meta["conversation_metadata\n(INCREMENTAL · HOUR)\n1 row / conversation_id"]
    Tx --> Trans["conversation_node_transitions\n(INCREMENTAL · HOUR)\nSub-agent handoff edges"]
    Tx --> Tools["conversation_tool_executions\n(INCREMENTAL · HOUR)\nUnrolled tool/webhook spans"]

    Meta --> Rollup["conversation_hourly_rollup\n(INCREMENTAL · DAY)\nUncapped KPI trends"]
    Meta --> SCRes["scorecard_results\n(INCREMENTAL · DAY)\nBQML AI.GENERATE"]
    SCDef[("scorecards\n(DECLARATION)")] --> SCRes
```

- **Incremental Watermarking & Cost Control:**
  - Every incremental model uses explicit partition-pruned lookbacks (`updatePartitionFilter`) and `pre_operations` temp tables so 5-minute runs scan only recently inserted partitions.
  - `stg_dfcx_transcript.sqlx` compiles to a typed `WHERE FALSE` empty view when `enableDfcxHybrid = "false"`, guaranteeing pure CES customers never need Dialogflow CX tables.
  - Generic business KPI heuristics (`is_escalated`, `is_contained`, `heuristic_outcome`) live in clearly marked `-- CUSTOMIZE:` blocks in `conversation_metadata.sqlx` and `stg_ces_transcript.sqlx`.

### 3.4 Streamlit Reporting Suite (`modules/streamlit-reporting` + `apps/streamlit-reporting/`)
- **Design System:** Brand-neutral Google Cloud enterprise theme (`DM Sans` prose + `JetBrains Mono` metrics/IDs, Light/Dark mode toggle, strictly zero emojis, HTML-escaped rendering via `esc()`). White-labelable via `APP_TITLE` and HTTPS-validated `LOGO_URL`.
- **6 Application Pages:**
  1. **Executive Summary:** Exact uncapped KPIs from `conversation_hourly_rollup`, daily volume + containment trend, outcome mix, channel/topology split, and sub-agent leaderboard.
  2. **Agent & Tool Telemetry:** Sub-agent handoff Sankey (`conversation_node_transitions`), perceived latency histogram with 800ms/2000ms SLA markers, LLM token & guardrail KPIs, Tools & Webhooks League Table (`conversation_tool_executions` with P50/P95/error rates), and optional Hybrid CES ↔ DFCX comparison table.
  3. **Conversation Sampling:** 6-dimension in-memory cross-filtering, cohort KPIs, lazy on-demand transcript hydration (`load_transcripts_batch`), CSV export, and jump links into Transcript Explorer.
  4. **Transcript Explorer:** Multi-session chronological timeline, turn latency/token/tool/guardrail badges, expandable tool & `updatedVariables` JSON inspectors, and direct deep links to Conversational Agents Console and Cloud Logging.
  5. **AI Scorecards:** Plain-English LLM evaluation authoring (`BOOLEAN`, `CATEGORICAL`, `SCALE_1_5`, `NUMERIC`), live Gemini 2.5 Flash cost estimator, deterministic `FARM_FINGERPRINT(conversation_id)` 25-conversation BQML preview runner, and cited turn evidence audit.
  6. **Chat with Data:** Dual-engine natural-language analytics (`utils/chat_engine.py`):

```mermaid
sequenceDiagram
    actor User
    participant UI as Streamlit Page 6<br/>(6_Chat_with_Data.py)
    participant Engine as chat_engine.py
    participant GDA as Gemini Data Analytics API<br/>(Primary)
    participant Vertex as Vertex AI Gemini<br/>(Fallback)
    participant BQ as BigQuery<br/>(Read-Only SA)

    User->>UI: Ask natural-language analytics question
    UI->>Engine: ask_conversational_analytics(question, history)
    alt ENABLE_GEMINI_DATA_ANALYTICS_API = true
        Engine->>GDA: DataChatServiceClient.chat(inline_context + 5 BQ table refs)
        alt API Enabled & Accessible
            GDA-->>Engine: Stream thoughts, generated SQL, rows, suggestions
            Engine-->>UI: ChatTurnResult (engine="Gemini Data Analytics API")
        else API Disabled / Region Unsupported / Error
            GDA--xEngine: Exception (graceful catch)
            Engine->>Vertex: Generate JSON {sql, explanation, chart, follow_ups}
            Vertex-->>Engine: Structured SQL + chart spec
            Engine->>Engine: validate_readonly_sql() (SELECT/WITH only + dataset allowlist)
            Engine->>BQ: Dry-run byte check (cap <= 5 GB)
            BQ-->>Engine: Estimated bytes OK
            Engine->>BQ: Execute read-only query (maximum_bytes_billed = 5 GB)
            BQ-->>Engine: Result DataFrame
            Engine-->>UI: ChatTurnResult + Plotly chart + fallback notice
        end
    end
    UI-->>User: Render summary, Plotly chart, table, collapsible SQL & follow-up chips
```

---

## 4. Security, Networking & IAM Architecture

### 4.1 Hosting & Authentication Modes (`var.auth_mode`)
| Mode | Topology | Authentication Enforcement | Best For |
|---|---|---|---|
| **`iap`** (Default) | External Managed HTTPS LB (Port 443 only, no Port 80) → Google-Managed SSL (`<IP>.nip.io` or custom domain) → Cloud IAP → Serverless NEG → Cloud Run (`--ingress=internal-and-cloud-load-balancing`, `--no-allow-unauthenticated`) | Authoritative `roles/run.invoker` granted **only** to `service-<num>@gcp-sa-iap.iam.gserviceaccount.com` + cryptographic ES256 verification of `X-Goog-IAP-JWT-Assertion` (hardcoded `alg == "ES256"`, `iss`, `aud`, `exp`, optional `ALLOWED_AUTH_DOMAIN`) inside `utils/auth.py`. | Enterprise team deployments requiring browser SSO login. |
| **`cloud_run_iam`** | Direct Cloud Run (`--no-allow-unauthenticated`) | IAM `roles/run.invoker` bound to `var.iap_members`; accessed locally via `gcloud run services proxy`. Zero Load Balancer cost and instant startup (no 15-minute SSL cert wait). | Rapid POCs, sandbox validation, and cost-sensitive teams. |

### 4.2 Least-Privilege Service Accounts (`enable_iam_management`)
| Service Account | Project-Level Roles | Resource-Level Roles |
|---|---|---|
| `ces-log-router` (optional) | `roles/datastore.user`, `roles/logging.logWriter` | `roles/pubsub.publisher` on `ces-logs-enriched`; `roles/run.invoker` on router function |
| `ces-dataform` | `roles/bigquery.jobUser`, `roles/aiplatform.user` | `roles/bigquery.dataViewer` on `ces_exports`; `roles/bigquery.dataEditor` on `ces_analytics` |
| `ces-reporting` | `roles/bigquery.jobUser`, `roles/bigquery.readSessionUser`, `roles/aiplatform.user`, `roles/logging.logWriter` | `roles/bigquery.dataViewer` on `ces_analytics`; narrow table-level `roles/bigquery.dataEditor` **only** on `scorecards` and `scorecard_results` |

When `enable_iam_management = false`, Terraform skips all Service Account creation and project-level IAM bindings and consumes pre-provisioned SA emails (`existing_*_sa_email`), supporting enterprise environments where deployers do not hold `roles/resourcemanager.projectIamAdmin`.

### 4.3 Application Security Guardrails
- **Parameterized BigQuery SQL:** Every static query in `utils/bq_client.py` uses `ScalarQueryParameter` / `ArrayQueryParameter`; project/dataset identifiers are regex-validated at startup.
- **Dynamic Text-to-SQL Guardrails:** `validate_readonly_sql()` strips comments, blocks multi-statement SQL (`;`), rejects all DDL/DML/scripting keywords (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `DROP`, `ALTER`, `CREATE`, `TRUNCATE`, `EXECUTE`, `CALL`, etc.), restricts table references to `${PROJECT_ID}.${DATASET_ID}.*`, and enforces a 5 GB BigQuery dry-run byte cap.
- **Container & Web Hardening:** Non-root `appuser` in `python:3.11-slim`, `--server.enableXsrfProtection=true`, `--server.enableCORS=true`, HTTPS-only `LOGO_URL` validation, and universal HTML escaping (`esc()`).

---

## 5. Deployment, Operations & Cost Profile

### 5.1 Deployment Paths
1. **1-Click Cloud Shell Wizard:** `./wizard/deploy.sh` (pure Python stdlib) — discovers active `gcloud` project/account, prompts for single- vs. cross-project topology and feature toggles, generates `terraform.tfvars`, runs `terraform init/plan/apply`, and optionally runs `demo/generate_demo_data.py`.
2. **Standard Terraform / CI-CD:** Copy `terraform.tfvars.example` → `terraform.tfvars` and run `terraform init && terraform apply`, or compose individual modules from `ces-analytics/modules/*` into an existing enterprise Terraform root.

### 5.2 Cost Optimization Levers
- **Direct Ingestion Default:** `enable_inflight_router = false` incurs \$0 for Cloud Functions and Firestore.
- **Zero-LB Mode:** `auth_mode = "cloud_run_iam"` eliminates the ~\$18/month External HTTPS Load Balancer forwarding rule cost.
- **Partition Pruning & Rollups:** Hourly/daily partitioning + `require_partition_filter = true` + `conversation_hourly_rollup` prevent full-table scans.
- **Deterministic Scorecard Budget Cap:** `SCORECARD_MAX_DAILY_SAMPLE_CAP = 10,000` conversations/day with live cost preview before saving.

### 5.3 Quality & Hygiene Verification
Run `./scripts/verify_oss_hygiene.sh` before any PR to enforce:
1. Zero customer-specific identifiers, domains, or PII.
2. Apache 2.0 license headers on all `.tf`, `.py`, `.sh`, `.js`, and `.sqlx` files.
3. Zero emojis/pictographs in the Streamlit enterprise UI.
4. Python 3.11 bytecode compilation compatibility across all `.py` files.
5. `terraform fmt -check -recursive` compliance.
