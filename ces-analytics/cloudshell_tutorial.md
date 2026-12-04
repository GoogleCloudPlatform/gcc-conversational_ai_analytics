# CES / CXAS Analytics Suite — Cloud Shell Deployment Walkthrough

Welcome! This guided walkthrough deploys a complete, customer-agnostic analytics
pipeline and reporting suite for **Google Cloud Customer Engagement Suite (CES / CXAS)**
(with optional Dialogflow CX Hybrid support).

---

## Step 1: Select Your Google Cloud Project

Confirm your active GCP project and authenticate if prompted:

```bash
gcloud config list project
```

If you need to switch to your target Analytics / Datalake project:

```bash
gcloud config set project YOUR_ANALYTICS_PROJECT_ID
```

---

## Step 2: Launch the Interactive 1-Click Wizard

Run the deployment wizard from the `ces-analytics/` directory:

```bash
cd ces-analytics
./wizard/deploy.sh
```

The wizard will guide you through:
1. **Project Topology:** Same project vs. cross-project CES/CXAS agent projects.
2. **Ingestion Mode:** Direct Pub/Sub → BigQuery (zero compute cost) or optional `cxas-log-router` + Firestore for custom in-flight decoration and multi-session call stitching.
3. **Hybrid Mode:** Pure CES/CXAS (default) or Hybrid CES + Dialogflow CX migration tracking.
4. **Hosting & Auth:** Enterprise Cloud IAP + HTTPS Load Balancer (`iap`) or zero-LB direct Cloud Run IAM (`cloud_run_iam`).
5. **White-Label Branding & Chat with Data:** Custom app title, logo URL, and Gemini Data Analytics API toggle.
6. **Synthetic Demo Data:** Optionally seed 60 realistic conversations so you can explore all 6 pages immediately.

---

## Step 3: Explore Your Dashboard

When Terraform finishes, open the printed `reporting_url`:
- In **`iap`** mode, wait ~10–15 minutes on first deployment for the Google-managed SSL certificate to become `ACTIVE`, then visit `https://<ip>.nip.io` (or your custom domain).
- In **`cloud_run_iam`** mode, run the printed `gcloud run services proxy` command and open `http://localhost:8080` immediately.

---

## Step 4: Customize Business Heuristics (Optional)

- **In-flight decoration:** Edit `functions/cxas-log-router/custom_hooks.py` (`custom_enricher`) and re-run `terraform apply`.
- **Containment / escalation rules:** Search for `-- CUSTOMIZE:` in `dataform/definitions/conversation_metadata.sqlx` and `stg_ces_transcript.sqlx`.
