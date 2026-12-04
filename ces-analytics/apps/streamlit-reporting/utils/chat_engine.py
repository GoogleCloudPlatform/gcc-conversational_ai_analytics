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

"""Dual-engine Conversational Analytics backend for the Chat with Data page.

Primary engine:
  Google Cloud Gemini Data Analytics API (`google-cloud-geminidataanalytics` /
  `DataChatServiceClient`) streaming thoughts, generated SQL, tabular answers,
  and follow-up suggestions directly against the materialized `ces_analytics`
  BigQuery tables.

Automatic fallback engine:
  Vertex AI Gemini Text-to-SQL (`google-genai`, Vertex AI mode) when the Gemini
  Data Analytics API is disabled, unavailable in the region, or returns a
  permission/API error. All generated SQL passes a strict read-only validator,
  dataset allowlist check, and BigQuery dry-run byte cap before execution.
"""

from dataclasses import dataclass, field
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from google.cloud import bigquery
import pandas as pd

from utils.auth import (
    DATASET_ID,
    ENABLE_GEMINI_DATA_ANALYTICS,
    GEMINI_MODEL_ID,
    GEMINI_THINKING_LEVEL,
    PROJECT_ID,
    REGION,
    require_bq_principal,
)
from utils.bq_client import get_bq_client

logger = logging.getLogger("ces_analytics_reporting.chat")

MAX_FALLBACK_BYTES_BILLED = 5 * 1024 * 1024 * 1024  # 5 GB guardrail

ANALYTICS_TABLES: Tuple[str, ...] = (
    "conversation_metadata",
    "conversation_hourly_rollup",
    "conversation_node_transitions",
    "conversation_tool_executions",
    "scorecard_results",
)

SEMANTIC_CONTEXT = f"""
You are a senior Conversational AI analytics engineer helping users analyze
Customer Engagement Suite (CES / CXAS) conversation telemetry stored in BigQuery
project `{PROJECT_ID}`, dataset `{DATASET_ID}`.

Available materialized tables (ALWAYS fully qualify as `{PROJECT_ID}.{DATASET_ID}.<table>`):
1. `conversation_metadata` (1 row per conversation_id; partitioned by HOUR on `session_start_time`):
   Columns: conversation_id, session_id, session_count, external_call_id, project_id, agent_id,
   agent_platform ('CES'|'DFCX'), conversation_type ('CES'|'Hybrid'|'DFCX'), channel ('Voice'|'Chat'),
   language_code, session_start_time, handle_time_sec, number_of_turns, ces_turns_count, dfcx_turns_count,
   first_sub_agent, final_sub_agent, initial_intent, final_intent, final_event,
   avg_perceived_latency_ms, max_perceived_latency_ms, avg_ttfa_ms, avg_llm_latency_ms, avg_rag_latency_ms,
   total_llm_tokens, primary_llm_model, total_tool_calls, failed_tool_calls, has_tool_error,
   any_guardrail_triggered, guardrail_trigger_count, is_looping, is_escalated, is_contained, heuristic_outcome.
2. `conversation_hourly_rollup` (partitioned by DAY on `hour_bucket`):
   Hourly pre-aggregated counts and sums for fast multi-week KPIs and volume trends.
3. `conversation_node_transitions` (partitioned by HOUR on `session_start_time`):
   Columns: conversation_id, source_node, target_node, transition_count, conversation_type, channel, heuristic_outcome.
4. `conversation_tool_executions` (partitioned by HOUR on `session_start_time`):
   Columns: conversation_id, exec_name, exec_type, owning_agent, latency_ms, is_failed, sample_error.
5. `scorecard_results` (partitioned by DAY on `call_date`):
   Columns: scorecard_id, version, conversation_id, call_date, answer_value, numeric_value, cited_turn, reasoning, actual_cost_usd.

Rules:
- ALWAYS filter partitioned tables on `session_start_time`, `hour_bucket`, or `call_date` (default last 7 days when unspecified).
- Prefer `conversation_hourly_rollup` for high-level trend/count questions and `conversation_metadata` for granular breakdowns.
- NEVER query `conversation_transcript` unless explicitly asked for individual turn text, and always cap results with LIMIT <= 500.
- Use BigQuery Standard SQL (`SAFE_DIVIDE`, `TIMESTAMP_SUB`, `DATE_SUB`).
""".strip()

_DISALLOWED_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|EXECUTE|CALL|EXPORT|LOAD|BEGIN|DECLARE|SET)\b",
    re.IGNORECASE,
)
_TABLE_REF_RE = re.compile(r"`([A-Za-z0-9_.-]+)`")


@dataclass
class ChatTurnResult:
    engine_used: str
    answer_markdown: str
    thoughts: List[str] = field(default_factory=list)
    sql_query: Optional[str] = None
    dataframe: Optional[pd.DataFrame] = None
    chart_spec: Optional[Dict[str, Any]] = None
    suggestions: List[str] = field(default_factory=list)
    fallback_notice: Optional[str] = None
    error: Optional[str] = None


def validate_readonly_sql(
    sql: str,
    allowed_project: str = PROJECT_ID,
    allowed_dataset: str = DATASET_ID,
) -> Tuple[bool, str]:
    """Strictly verify generated SQL is a single read-only SELECT/WITH within allowed dataset."""
    cleaned = (sql or "").strip()
    if not cleaned:
        return False, "Empty SQL statement."
    # Strip leading single-line SQL comments
    lines = [
        line for line in cleaned.splitlines() if not line.strip().startswith("--")
    ]
    body = "\n".join(lines).strip().rstrip(";").strip()
    if ";" in body:
        return False, "Multi-statement SQL is not permitted."
    upper_start = body.lstrip("(").upper()
    if not (upper_start.startswith("SELECT") or upper_start.startswith("WITH")):
        return False, "Only read-only SELECT / WITH queries are permitted."
    if _DISALLOWED_SQL_RE.search(body):
        return False, "Query contains disallowed DDL/DML/scripting keywords."

    allowed_prefix = f"{allowed_project}.{allowed_dataset}."
    refs = _TABLE_REF_RE.findall(body)
    for ref in refs:
        if "." in ref and not ref.startswith(allowed_prefix):
            return (
                False,
                f"Query references table outside the authorized dataset ({allowed_prefix}*).",
            )
    return True, body


def _run_gemini_data_analytics(
    question: str,
    history: List[Dict[str, str]],
) -> ChatTurnResult:
    """Invoke Google Cloud Gemini Data Analytics API (DataChatServiceClient)."""
    from google.cloud import geminidataanalytics_v1beta as gda  # noqa: PLC0415

    client = gda.DataChatServiceClient()
    table_refs = [
        {
            "project_id": PROJECT_ID,
            "dataset_id": DATASET_ID,
            "table_id": tbl,
        }
        for tbl in ANALYTICS_TABLES
    ]
    inline_context = {
        "system_instruction": SEMANTIC_CONTEXT,
        "datasource_references": {"bq": {"table_references": table_refs}},
        "options": {"chart": {"image": {"no_image": {}}}},
    }

    messages = []
    for msg in history[-8:]:
        role = msg.get("role", "")
        content = str(msg.get("content") or "").strip()
        if not content:
            continue
        if role == "user":
            messages.append(
                gda.Message(user_message=gda.UserMessage(text=content))
            )
        elif role == "assistant":
            messages.append(
                gda.Message(
                    system_message=gda.SystemMessage(
                        text=gda.TextMessage(parts=[content])
                    )
                )
            )
    messages.append(gda.Message(user_message=gda.UserMessage(text=question)))

    req = gda.ChatRequest(
        parent=f"projects/{PROJECT_ID}/locations/global",
        messages=messages,
        inline_context=inline_context,
    )

    thoughts: List[str] = []
    final_parts: List[str] = []
    suggestions: List[str] = []
    captured_sql: Optional[str] = None
    captured_df: Optional[pd.DataFrame] = None

    for chunk in client.chat(request=req):
        sys_msg = getattr(chunk, "system_message", None)
        if not sys_msg:
            continue

        # Capture generated SQL or tabular data payloads when present
        data_msg = getattr(sys_msg, "data", None)
        if data_msg:
            gen_sql = getattr(data_msg, "generated_sql", None)
            if gen_sql:
                captured_sql = str(gen_sql).strip()
            result_obj = getattr(data_msg, "result", None)
            if result_obj and getattr(result_obj, "data", None):
                try:
                    rows = [dict(r) for r in result_obj.data]
                    if rows:
                        captured_df = pd.DataFrame(rows)
                except Exception:
                    pass

        if getattr(sys_msg, "suggestions", None):
            for s in sys_msg.suggestions:
                title = getattr(s, "title", None)
                if title and str(title).strip():
                    suggestions.append(str(title).strip())

        text_msg = getattr(sys_msg, "text", None)
        if text_msg and getattr(text_msg, "parts", None):
            raw_type = getattr(sys_msg, "text_type", None) or getattr(
                text_msg, "text_type", None
            )
            type_name = getattr(raw_type, "name", str(raw_type)) if raw_type is not None else ""
            if "UNSPECIFIED" in type_name or raw_type == 0:
                for p in text_msg.parts:
                    if p and str(p).strip():
                        suggestions.append(str(p).strip())
            elif "THOUGHT" in type_name or str(raw_type) == "1":
                joined = "".join(str(p) for p in text_msg.parts).strip()
                if joined:
                    thoughts.append(joined)
            else:
                final_parts.append("".join(str(p) for p in text_msg.parts))

    answer = "\n\n".join(p.strip() for p in final_parts if p.strip())
    if not answer and captured_df is not None:
        answer = f"Returned {len(captured_df):,} row(s) from BigQuery."
    if not answer:
        answer = "Query completed with no text summary returned."

    return ChatTurnResult(
        engine_used="Gemini Data Analytics API",
        answer_markdown=answer,
        thoughts=thoughts,
        sql_query=captured_sql,
        dataframe=captured_df,
        suggestions=list(dict.fromkeys(suggestions))[:4],
    )


def _run_vertex_text_to_sql_fallback(
    question: str,
    history: List[Dict[str, str]],
    fallback_reason: Optional[str] = None,
) -> ChatTurnResult:
    """Automatic fallback using Vertex AI Gemini to synthesize safe read-only BigQuery SQL."""
    from google import genai  # noqa: PLC0415
    from google.genai import types  # noqa: PLC0415

    client = genai.Client(vertexai=True, project=PROJECT_ID, location=REGION)

    history_text = "\n".join(
        f"{m.get('role', 'user').upper()}: {str(m.get('content', ''))[:400]}"
        for m in history[-6:]
    )
    prompt = f"""
{SEMANTIC_CONTEXT}

Conversation history:
{history_text or "(none)"}

User question: {question}

Respond strictly as a JSON object with keys:
- "sql": BigQuery Standard SQL read-only SELECT query answering the question (LIMIT <= 500).
- "explanation": 1-2 sentence plain-English explanation of what the query computes.
- "chart": optional object {{"type": "bar"|"line"|"pie"|"none", "x": "<col>", "y": "<col>", "title": "<title>"}}.
- "follow_ups": array of 2-3 concise suggested follow-up questions.
"""
    thinking_enum = getattr(types, "ThinkingLevel", None)
    thinking_val = (
        getattr(thinking_enum, GEMINI_THINKING_LEVEL, GEMINI_THINKING_LEVEL)
        if thinking_enum is not None
        else GEMINI_THINKING_LEVEL
    )
    gen_config_kwargs: Dict[str, Any] = {
        "response_mime_type": "application/json",
    }
    if hasattr(types, "ThinkingConfig"):
        gen_config_kwargs["thinking_config"] = types.ThinkingConfig(
            thinking_level=thinking_val,
        )
    resp = client.models.generate_content(
        model=GEMINI_MODEL_ID,
        contents=prompt,
        config=types.GenerateContentConfig(**gen_config_kwargs),
    )
    raw_text = (getattr(resp, "text", None) or "").strip()
    parsed = json.loads(raw_text)
    sql = str(parsed.get("sql") or "").strip()
    explanation = str(parsed.get("explanation") or "").strip()
    chart_spec = parsed.get("chart") if isinstance(parsed.get("chart"), dict) else None
    follow_ups = [
        str(s).strip()
        for s in (parsed.get("follow_ups") or [])
        if isinstance(s, str) and s.strip()
    ][:3]

    engine_label = f"Vertex AI Gemini ({GEMINI_MODEL_ID} · {GEMINI_THINKING_LEVEL}) Fallback"
    is_safe, clean_or_err = validate_readonly_sql(sql)
    if not is_safe:
        return ChatTurnResult(
            engine_used=engine_label,
            answer_markdown="The generated SQL was blocked by the read-only safety guardrail.",
            sql_query=sql,
            fallback_notice=fallback_reason,
            error=clean_or_err,
        )

    bq_client = get_bq_client()
    # Dry-run byte check before execution
    dry_job = bq_client.query(
        clean_or_err,
        job_config=bigquery.QueryJobConfig(
            dry_run=True,
            use_query_cache=False,
            labels={"solution": "ces_analytics"},
        ),
    )
    est_bytes = int(dry_job.total_bytes_processed or 0)
    if est_bytes > MAX_FALLBACK_BYTES_BILLED:
        return ChatTurnResult(
            engine_used=engine_label,
            answer_markdown=(
                f"Query dry-run estimated {est_bytes / (1024**3):.2f} GB, which exceeds "
                f"the {MAX_FALLBACK_BYTES_BILLED / (1024**3):.0f} GB safety cap. "
                "Please narrow your date window."
            ),
            sql_query=clean_or_err,
            fallback_notice=fallback_reason,
        )

    df = bq_client.query(
        clean_or_err,
        job_config=bigquery.QueryJobConfig(
            maximum_bytes_billed=MAX_FALLBACK_BYTES_BILLED,
            labels={"solution": "ces_analytics"},
        ),
    ).to_dataframe()

    summary_md = explanation or f"Returned **{len(df):,}** row(s) from BigQuery."
    if not df.empty and len(df) == 1 and len(df.columns) <= 6:
        kv_pairs = " | ".join(
            f"**{col}**: `{df.iloc[0][col]}`" for col in df.columns
        )
        summary_md = f"{summary_md}\n\n{kv_pairs}"

    return ChatTurnResult(
        engine_used=engine_label,
        answer_markdown=summary_md,
        thoughts=[f"Validated read-only SQL (estimated scan: {est_bytes / (1024**2):.2f} MB)."],
        sql_query=clean_or_err,
        dataframe=df,
        chart_spec=chart_spec,
        suggestions=follow_ups,
        fallback_notice=fallback_reason,
    )


def ask_conversational_analytics(
    question: str,
    history: List[Dict[str, str]],
) -> ChatTurnResult:
    """Run Gemini Data Analytics API first; fall back seamlessly to Vertex AI Text-to-SQL."""
    require_bq_principal()
    cleaned_q = (question or "").strip()
    if not cleaned_q:
        return ChatTurnResult(
            engine_used="None",
            answer_markdown="Please enter a question about your CES/CXAS analytics data.",
        )

    fallback_reason: Optional[str] = None
    if ENABLE_GEMINI_DATA_ANALYTICS:
        try:
            return _run_gemini_data_analytics(cleaned_q, history)
        except Exception as exc:
            logger.info(
                "Gemini Data Analytics API unavailable (%s); falling back to Vertex AI Gemini.",
                exc,
            )
            fallback_reason = (
                "Gemini Data Analytics API is not enabled or accessible in this project; "
                f"seamlessly switched to Vertex AI {GEMINI_MODEL_ID} Text-to-SQL."
            )
    else:
        fallback_reason = (
            f"Running in Vertex AI {GEMINI_MODEL_ID} Text-to-SQL mode "
            "(ENABLE_GEMINI_DATA_ANALYTICS_API=false)."
        )

    try:
        return _run_vertex_text_to_sql_fallback(cleaned_q, history, fallback_reason)
    except Exception as exc:
        logger.error("Conversational Analytics fallback failed: %s", exc)
        return ChatTurnResult(
            engine_used=f"Vertex AI Gemini ({GEMINI_MODEL_ID}) Fallback",
            answer_markdown=(
                "Unable to complete the natural-language query. Verify that BigQuery "
                "analytics tables are populated and Vertex AI (`roles/aiplatform.user`) "
                "is enabled for the reporting service account."
            ),
            fallback_notice=fallback_reason,
            error=type(exc).__name__,
        )
