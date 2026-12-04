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

"""Parameterized BigQuery data loaders, schema probing, and AI Scorecard helpers."""

from datetime import date, datetime, timedelta, timezone
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid
from zoneinfo import ZoneInfo

from google.cloud import bigquery
try:
    from google.cloud import bigquery_storage
except ImportError:
    bigquery_storage = None  # type: ignore[assignment]
import pandas as pd
import streamlit as st

from utils.auth import (
    DATASET_ID,
    DEFAULT_TIMEZONE,
    GEMINI_MODEL_ID,
    GEMINI_THINKING_LEVEL,
    HOURLY_ROLLUP_TABLE,
    METADATA_TABLE,
    NODE_TRANSITIONS_TABLE,
    PROJECT_ID,
    SCORECARD_RESULTS_TABLE,
    SCORECARDS_TABLE,
    TOOL_EXECUTIONS_TABLE,
    TRANSCRIPT_TABLE,
    require_bq_principal,
    require_scorecard_editor,
)

logger = logging.getLogger("ces_analytics_reporting")

INTERACTIVE_ROW_CAP = 150000
SCORECARD_MAX_DAILY_SAMPLE_CAP = 10000
SCORECARD_DAILY_BASELINE = int(os.environ.get("SCORECARD_DAILY_BASELINE", "50000"))

TIMEZONE_MAP: Dict[str, Tuple[str, str]] = {
    "UTC": ("UTC", "UTC"),
    "Eastern (ET)": ("America/New_York", "ET"),
    "Central (CT)": ("America/Chicago", "CT"),
    "Mountain (MT)": ("America/Denver", "MT"),
    "Pacific (PT)": ("America/Los_Angeles", "PT"),
    "Europe / London": ("Europe/London", "GMT/BST"),
}


def resolve_active_timezone() -> Tuple[str, str, str]:
    """Return (label, iana_name, abbreviation) for the active display timezone."""
    default_label = "UTC"
    for lbl, (iana, _) in TIMEZONE_MAP.items():
        if iana == DEFAULT_TIMEZONE:
            default_label = lbl
            break
    selected = st.session_state.get("selected_timezone", default_label)
    if selected not in TIMEZONE_MAP:
        selected = default_label
    iana, abbr = TIMEZONE_MAP[selected]
    return selected, iana, abbr


@st.cache_resource(show_spinner=False)
def get_bq_client() -> bigquery.Client:
    return bigquery.Client(project=PROJECT_ID)


@st.cache_resource(show_spinner=False)
def get_bqstorage_client() -> Optional[Any]:
    if bigquery_storage is None:
        return None
    try:
        return bigquery_storage.BigQueryReadClient()
    except Exception:
        return None


def _run_query_df(
    sql: str,
    params: Optional[List[Any]] = None,
    max_bytes_billed: Optional[int] = None,
) -> pd.DataFrame:
    """Execute a parameterized read-only BigQuery query after enforcing auth."""
    require_bq_principal()
    client = get_bq_client()
    job_config = bigquery.QueryJobConfig(
        query_parameters=params or [],
        labels={"solution": "ces_analytics"},
    )
    if max_bytes_billed is not None:
        job_config.maximum_bytes_billed = max_bytes_billed
    job = client.query(sql, job_config=job_config)
    bqs = get_bqstorage_client()
    if bqs is not None:
        try:
            return job.to_dataframe(bqstorage_client=bqs)
        except Exception:
            pass
    return job.to_dataframe()


def _build_window_bounds(
    start_date: date, end_date: date, tz_iana: str
) -> Tuple[datetime, datetime]:
    tz = ZoneInfo(tz_iana)
    start_dt = datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0, tzinfo=tz)
    end_dt = datetime(end_date.year, end_date.month, end_date.day, 0, 0, 0, tzinfo=tz) + timedelta(days=1)
    return start_dt.astimezone(timezone.utc), end_dt.astimezone(timezone.utc)


def _build_filter_where(
    filters: Dict[str, Any], alias: str = "m"
) -> Tuple[str, List[Any]]:
    """Construct parameterized WHERE clauses from Global Filter Bar selections."""
    start_utc, end_utc = _build_window_bounds(
        filters["start_date"], filters["end_date"], filters["tz_iana"]
    )
    clauses = [
        f"{alias}.session_start_time >= @start_ts",
        f"{alias}.session_start_time < @end_ts",
    ]
    params: List[Any] = [
        bigquery.ScalarQueryParameter("start_ts", "TIMESTAMP", start_utc),
        bigquery.ScalarQueryParameter("end_ts", "TIMESTAMP", end_utc),
    ]

    if filters.get("conversation_types"):
        clauses.append(f"{alias}.conversation_type IN UNNEST(@conv_types)")
        params.append(
            bigquery.ArrayQueryParameter("conv_types", "STRING", filters["conversation_types"])
        )
    if filters.get("channels"):
        clauses.append(f"{alias}.channel IN UNNEST(@channels)")
        params.append(bigquery.ArrayQueryParameter("channels", "STRING", filters["channels"]))
    if filters.get("agents"):
        clauses.append(f"{alias}.agent_id IN UNNEST(@agents)")
        params.append(bigquery.ArrayQueryParameter("agents", "STRING", filters["agents"]))
    if filters.get("sub_agents"):
        clauses.append(f"{alias}.final_sub_agent IN UNNEST(@sub_agents)")
        params.append(
            bigquery.ArrayQueryParameter("sub_agents", "STRING", filters["sub_agents"])
        )
    if filters.get("outcomes"):
        clauses.append(f"{alias}.heuristic_outcome IN UNNEST(@outcomes)")
        params.append(bigquery.ArrayQueryParameter("outcomes", "STRING", filters["outcomes"]))
    conv_id = str(filters.get("conversation_id") or "").strip()
    if conv_id:
        clauses.append(f"({alias}.conversation_id = @conv_id OR {alias}.session_id = @conv_id)")
        params.append(bigquery.ScalarQueryParameter("conv_id", "STRING", conv_id))

    return " AND ".join(clauses), params


@st.cache_data(ttl=300, show_spinner=False)
def load_filter_options() -> Dict[str, List[str]]:
    """Fetch distinct recent values for Global Filter Bar dropdowns."""
    sql = f"""
    SELECT
        ARRAY_AGG(DISTINCT conversation_type IGNORE NULLS ORDER BY conversation_type) AS conversation_types,
        ARRAY_AGG(DISTINCT channel IGNORE NULLS ORDER BY channel) AS channels,
        ARRAY_AGG(DISTINCT agent_id IGNORE NULLS ORDER BY agent_id) AS agents,
        ARRAY_AGG(DISTINCT final_sub_agent IGNORE NULLS ORDER BY final_sub_agent) AS sub_agents,
        ARRAY_AGG(DISTINCT heuristic_outcome IGNORE NULLS ORDER BY heuristic_outcome) AS outcomes
    FROM {METADATA_TABLE}
    WHERE session_start_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 30 DAY)
    """
    try:
        df = _run_query_df(sql)
        if df.empty:
            return {
                "conversation_types": ["CES"],
                "channels": ["Voice", "Chat"],
                "agents": [],
                "sub_agents": [],
                "outcomes": ["CONTAINED", "ESCALATED", "ABANDONED", "DISCONNECTED"],
            }
        row = df.iloc[0]
        return {
            "conversation_types": list(row["conversation_types"] or []),
            "channels": list(row["channels"] or []),
            "agents": list(row["agents"] or []),
            "sub_agents": list(row["sub_agents"] or []),
            "outcomes": list(row["outcomes"] or []),
        }
    except Exception as exc:
        logger.warning("Could not load filter options (tables may not be populated yet): %s", exc)
        return {
            "conversation_types": [],
            "channels": [],
            "agents": [],
            "sub_agents": [],
            "outcomes": [],
        }


@st.cache_data(ttl=300, show_spinner=False)
def load_conversations_df(
    start_date: date,
    end_date: date,
    tz_iana: str,
    conversation_types: Tuple[str, ...],
    channels: Tuple[str, ...],
    agents: Tuple[str, ...],
    sub_agents: Tuple[str, ...],
    outcomes: Tuple[str, ...],
    conversation_id: str = "",
) -> pd.DataFrame:
    """Load conversation-grain metadata (excluding full transcript until lazy-hydrated)."""
    filters = {
        "start_date": start_date,
        "end_date": end_date,
        "tz_iana": tz_iana,
        "conversation_types": list(conversation_types),
        "channels": list(channels),
        "agents": list(agents),
        "sub_agents": list(sub_agents),
        "outcomes": list(outcomes),
        "conversation_id": conversation_id,
    }
    where_sql, params = _build_filter_where(filters, alias="m")
    sql = f"""
    SELECT
        m.conversation_id,
        m.session_id,
        m.session_count,
        m.external_call_id,
        m.project_id,
        m.location,
        m.agent_id,
        m.agent_platform,
        m.conversation_type,
        m.channel,
        m.language_code,
        m.session_start_time,
        m.handle_time_sec,
        m.number_of_turns,
        m.ces_turns_count,
        m.dfcx_turns_count,
        m.user_turns_count,
        m.no_input_count,
        m.no_match_count,
        m.first_sub_agent,
        m.final_sub_agent,
        m.initial_intent,
        m.final_intent,
        m.final_event,
        m.opening_user_utterance,
        m.avg_perceived_latency_ms,
        m.max_perceived_latency_ms,
        m.avg_ttfa_ms,
        m.avg_llm_latency_ms,
        m.avg_rag_latency_ms,
        m.total_llm_input_tokens,
        m.total_llm_output_tokens,
        m.total_llm_thought_tokens,
        m.total_llm_tokens,
        m.primary_llm_model,
        m.total_tool_calls,
        m.failed_tool_calls,
        m.has_tool_error,
        m.any_guardrail_triggered,
        m.guardrail_trigger_count,
        m.has_barge_in,
        m.is_dfcx_delegated,
        m.is_looping,
        m.is_escalated,
        m.is_contained,
        m.heuristic_outcome
    FROM {METADATA_TABLE} AS m
    WHERE {where_sql}
    ORDER BY m.session_start_time DESC
    LIMIT {INTERACTIVE_ROW_CAP}
    """
    return _run_query_df(sql, params=params)


@st.cache_data(ttl=300, show_spinner=False)
def load_hourly_rollup_df(
    start_date: date,
    end_date: date,
    tz_iana: str,
    conversation_types: Tuple[str, ...],
    channels: Tuple[str, ...],
    agents: Tuple[str, ...],
    sub_agents: Tuple[str, ...],
    outcomes: Tuple[str, ...],
) -> pd.DataFrame:
    """Load exact uncapped hourly rollup KPIs from conversation_hourly_rollup."""
    start_utc, end_utc = _build_window_bounds(start_date, end_date, tz_iana)
    clauses = ["hour_bucket >= @start_ts", "hour_bucket < @end_ts"]
    params: List[Any] = [
        bigquery.ScalarQueryParameter("start_ts", "TIMESTAMP", start_utc),
        bigquery.ScalarQueryParameter("end_ts", "TIMESTAMP", end_utc),
    ]
    if conversation_types:
        clauses.append("conversation_type IN UNNEST(@conv_types)")
        params.append(bigquery.ArrayQueryParameter("conv_types", "STRING", list(conversation_types)))
    if channels:
        clauses.append("channel IN UNNEST(@channels)")
        params.append(bigquery.ArrayQueryParameter("channels", "STRING", list(channels)))
    if agents:
        clauses.append("agent_id IN UNNEST(@agents)")
        params.append(bigquery.ArrayQueryParameter("agents", "STRING", list(agents)))
    if sub_agents:
        clauses.append("final_sub_agent IN UNNEST(@sub_agents)")
        params.append(bigquery.ArrayQueryParameter("sub_agents", "STRING", list(sub_agents)))
    if outcomes:
        clauses.append("heuristic_outcome IN UNNEST(@outcomes)")
        params.append(bigquery.ArrayQueryParameter("outcomes", "STRING", list(outcomes)))

    sql = f"""
    SELECT
        hour_bucket,
        agent_platform,
        conversation_type,
        channel,
        final_sub_agent,
        heuristic_outcome,
        SUM(total_conversations) AS total_conversations,
        SUM(total_sessions) AS total_sessions,
        SUM(contained_conversations) AS contained_conversations,
        SUM(escalated_conversations) AS escalated_conversations,
        SUM(looping_conversations) AS looping_conversations,
        SUM(guardrail_conversations) AS guardrail_conversations,
        SUM(tool_error_conversations) AS tool_error_conversations,
        SUM(total_tool_calls) AS total_tool_calls,
        SUM(failed_tool_calls) AS failed_tool_calls,
        SUM(handle_time_sum_sec) AS handle_time_sum_sec,
        SUM(handle_time_cnt) AS handle_time_cnt,
        SUM(turns_sum) AS turns_sum,
        SUM(perceived_latency_sum_ms) AS perceived_latency_sum_ms,
        SUM(perceived_latency_cnt) AS perceived_latency_cnt,
        SUM(total_llm_tokens) AS total_llm_tokens
    FROM {HOURLY_ROLLUP_TABLE}
    WHERE {" AND ".join(clauses)}
    GROUP BY hour_bucket, agent_platform, conversation_type, channel, final_sub_agent, heuristic_outcome
    ORDER BY hour_bucket ASC
    """
    return _run_query_df(sql, params=params)


@st.cache_data(ttl=300, show_spinner=False)
def load_node_transitions_df(
    start_date: date,
    end_date: date,
    tz_iana: str,
    conversation_types: Tuple[str, ...],
    channels: Tuple[str, ...],
    agents: Tuple[str, ...],
) -> pd.DataFrame:
    """Load aggregated sub-agent / flow handoff transitions."""
    start_utc, end_utc = _build_window_bounds(start_date, end_date, tz_iana)
    clauses = ["session_start_time >= @start_ts", "session_start_time < @end_ts"]
    params: List[Any] = [
        bigquery.ScalarQueryParameter("start_ts", "TIMESTAMP", start_utc),
        bigquery.ScalarQueryParameter("end_ts", "TIMESTAMP", end_utc),
    ]
    if conversation_types:
        clauses.append("conversation_type IN UNNEST(@conv_types)")
        params.append(bigquery.ArrayQueryParameter("conv_types", "STRING", list(conversation_types)))
    if channels:
        clauses.append("channel IN UNNEST(@channels)")
        params.append(bigquery.ArrayQueryParameter("channels", "STRING", list(channels)))
    if agents:
        clauses.append("agent_id IN UNNEST(@agents)")
        params.append(bigquery.ArrayQueryParameter("agents", "STRING", list(agents)))

    sql = f"""
    SELECT
        source_node,
        target_node,
        COUNT(DISTINCT conversation_id) AS conversations,
        SUM(transition_count) AS total_transitions
    FROM {NODE_TRANSITIONS_TABLE}
    WHERE {" AND ".join(clauses)}
    GROUP BY source_node, target_node
    ORDER BY conversations DESC
    LIMIT 60
    """
    return _run_query_df(sql, params=params)


@st.cache_data(ttl=300, show_spinner=False)
def load_tool_executions_summary_df(
    start_date: date,
    end_date: date,
    tz_iana: str,
    conversation_types: Tuple[str, ...],
    channels: Tuple[str, ...],
    agents: Tuple[str, ...],
) -> pd.DataFrame:
    """Load Tool & Webhook League Table metrics (P50, P95, >800ms breaches, error rate)."""
    start_utc, end_utc = _build_window_bounds(start_date, end_date, tz_iana)
    clauses = ["session_start_time >= @start_ts", "session_start_time < @end_ts"]
    params: List[Any] = [
        bigquery.ScalarQueryParameter("start_ts", "TIMESTAMP", start_utc),
        bigquery.ScalarQueryParameter("end_ts", "TIMESTAMP", end_utc),
    ]
    if conversation_types:
        clauses.append("conversation_type IN UNNEST(@conv_types)")
        params.append(bigquery.ArrayQueryParameter("conv_types", "STRING", list(conversation_types)))
    if channels:
        clauses.append("channel IN UNNEST(@channels)")
        params.append(bigquery.ArrayQueryParameter("channels", "STRING", list(channels)))
    if agents:
        clauses.append("agent_id IN UNNEST(@agents)")
        params.append(bigquery.ArrayQueryParameter("agents", "STRING", list(agents)))

    sql = f"""
    SELECT
        exec_name,
        exec_type,
        owning_agent,
        COUNT(*) AS total_calls,
        COUNT(DISTINCT conversation_id) AS unique_conversations,
        SUM(is_failed) AS failed_calls,
        SAFE_DIVIDE(SUM(is_failed), COUNT(*)) * 100.0 AS error_rate_pct,
        AVG(latency_ms) AS avg_latency_ms,
        APPROX_QUANTILES(latency_ms, 100)[SAFE_OFFSET(50)] AS p50_latency_ms,
        APPROX_QUANTILES(latency_ms, 100)[SAFE_OFFSET(95)] AS p95_latency_ms,
        COUNTIF(latency_ms > 800) AS sla_breaches_gt_800ms,
        ANY_VALUE(sample_error) AS sample_error
    FROM {TOOL_EXECUTIONS_TABLE}
    WHERE {" AND ".join(clauses)}
    GROUP BY exec_name, exec_type, owning_agent
    ORDER BY total_calls DESC
    LIMIT 100
    """
    return _run_query_df(sql, params=params)


@st.cache_data(ttl=300, show_spinner=False)
def load_transcripts_batch(conversation_ids: Tuple[str, ...]) -> Dict[str, str]:
    """Lazy-load stitched full transcripts strictly for displayed sample rows."""
    if not conversation_ids:
        return {}
    sql = f"""
    SELECT conversation_id, full_conversation_transcript
    FROM {METADATA_TABLE}
    WHERE session_start_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 90 DAY)
      AND conversation_id IN UNNEST(@ids)
    """
    df = _run_query_df(
        sql,
        params=[bigquery.ArrayQueryParameter("ids", "STRING", list(conversation_ids))],
    )
    return dict(zip(df["conversation_id"], df["full_conversation_transcript"]))


@st.cache_data(ttl=120, show_spinner=False)
def load_conversation_detail(lookup_id: str) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Fetch conversation metadata + ordered turn-by-turn rows for Transcript Explorer."""
    cleaned = lookup_id.strip()
    if not cleaned:
        return pd.DataFrame(), pd.DataFrame()
    meta_sql = f"""
    SELECT *
    FROM {METADATA_TABLE}
    WHERE session_start_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 180 DAY)
      AND (conversation_id = @id OR session_id = @id OR external_call_id = @id)
    ORDER BY session_start_time DESC
    LIMIT 1
    """
    meta_df = _run_query_df(
        meta_sql, params=[bigquery.ScalarQueryParameter("id", "STRING", cleaned)]
    )
    if meta_df.empty:
        return meta_df, pd.DataFrame()

    conv_id = str(meta_df.iloc[0]["conversation_id"])
    turns_sql = f"""
    SELECT
        session_id,
        position,
        agent_platform,
        request_time,
        source_node,
        target_node,
        target_page,
        intent_name,
        match_type,
        event,
        user_utterance,
        optional_dtmf_digits,
        agent_response,
        perceived_latency_ms,
        time_to_first_audio_ms,
        llm_model,
        llm_total_tokens,
        llm_latency_ms,
        rag_latency_ms,
        any_guardrail_triggered,
        guardrails,
        tools,
        agent_transfers,
        TO_JSON_STRING(session_parameters) AS session_parameters_json
    FROM {TRANSCRIPT_TABLE}
    WHERE session_start_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 180 DAY)
      AND conversation_id = @conv_id
    ORDER BY request_time ASC, session_id ASC, position ASC
    """
    turns_df = _run_query_df(
        turns_sql, params=[bigquery.ScalarQueryParameter("conv_id", "STRING", conv_id)]
    )
    return meta_df, turns_df


# ---------------------------------------------------------------------------
# AI Conversation Scorecards Helpers
# ---------------------------------------------------------------------------

def estimate_scorecard_cost(
    sample_mode: str,
    sample_value: float,
    start_date_val: date,
    end_date_val: date,
) -> Dict[str, Any]:
    """Estimate Gemini 2.5 Flash BQML scoring cost against SCORECARD_DAILY_BASELINE."""
    # ~1,000 input tokens ($0.30/1M) + ~120 output tokens ($2.50/1M) per conversation
    per_conv_usd = (1000.0 / 1_000_000.0) * 0.30 + (120.0 / 1_000_000.0) * 2.50
    num_days = max(1, (end_date_val - start_date_val).days + 1)
    if sample_mode == "PERCENTAGE":
        raw_daily = int(round(SCORECARD_DAILY_BASELINE * (float(sample_value) / 100.0)))
    else:
        raw_daily = int(round(float(sample_value)))
    effective_daily = max(1, min(SCORECARD_MAX_DAILY_SAMPLE_CAP, raw_daily))
    daily_usd = round(effective_daily * per_conv_usd, 4)
    full_usd = round(SCORECARD_DAILY_BASELINE * per_conv_usd, 2)
    return {
        "raw_daily": raw_daily,
        "effective_daily_sample": effective_daily,
        "is_capped": raw_daily > SCORECARD_MAX_DAILY_SAMPLE_CAP,
        "est_daily_cost_usd": daily_usd,
        "full_volume_daily_cost_usd": full_usd,
        "est_window_cost_usd": round(daily_usd * num_days, 2),
        "est_window_calls": effective_daily * num_days,
        "num_days": num_days,
    }


@st.cache_data(ttl=120, show_spinner=False)
def load_scorecards_df(include_archived: bool = False) -> pd.DataFrame:
    status_clause = "" if include_archived else "WHERE UPPER(COALESCE(s.status, 'ACTIVE')) != 'ARCHIVED'"
    sql = f"""
    SELECT
        s.*,
        COALESCE(r.scored_count, 0) AS scored_calls_count,
        COALESCE(r.total_cost, 0.0) AS total_actual_cost_usd
    FROM {SCORECARDS_TABLE} AS s
    LEFT JOIN (
        SELECT
            scorecard_id,
            version,
            COUNT(*) AS scored_count,
            SUM(COALESCE(actual_cost_usd, 0.0)) AS total_cost
        FROM {SCORECARD_RESULTS_TABLE}
        GROUP BY scorecard_id, version
    ) AS r
        ON s.scorecard_id = r.scorecard_id AND s.version = r.version
    {status_clause}
    ORDER BY s.updated_at DESC, s.version DESC
    """
    return _run_query_df(sql)


@st.cache_data(ttl=120, show_spinner=False)
def load_scorecard_results_df(scorecard_id: str, version: int) -> pd.DataFrame:
    sql = f"""
    SELECT *
    FROM {SCORECARD_RESULTS_TABLE}
    WHERE scorecard_id = @sc_id AND version = @ver
    ORDER BY call_date DESC, sample_hash_rank ASC
    LIMIT 2000
    """
    return _run_query_df(
        sql,
        params=[
            bigquery.ScalarQueryParameter("sc_id", "STRING", scorecard_id),
            bigquery.ScalarQueryParameter("ver", "INT64", int(version)),
        ],
    )


def save_scorecard(
    title: str,
    question: str,
    answer_type: str,
    possible_answers: List[str],
    allow_na: bool,
    sample_mode: str,
    sample_value: float,
    start_date_str: str,
    end_date_str: str,
    filter_platform: str,
    filter_sub_agent: str,
    min_turns: int,
) -> Tuple[str, int]:
    """Persist a new AI Conversation Scorecard definition safely via parameterized DML."""
    principal = require_scorecard_editor()
    slug = re.sub(r"[^a-z0-9]+", "_", title.lower().strip()).strip("_")[:36] or "scorecard"
    scorecard_id = f"{slug}_{uuid.uuid4().hex[:6]}"
    version = 1
    cost_info = estimate_scorecard_cost(
        sample_mode,
        sample_value,
        date.fromisoformat(start_date_str),
        date.fromisoformat(end_date_str),
    )

    sql = f"""
    INSERT INTO {SCORECARDS_TABLE} (
        scorecard_id, version, is_latest_version, title, question, answer_type,
        possible_answers, allow_na, sample_mode, sample_value, effective_daily_sample,
        est_daily_cost_usd, start_date, end_date, filter_platform, filter_sub_agent,
        min_turns, model_endpoint, status, created_by, created_at, updated_at
    )
    VALUES (
        @scorecard_id, @version, TRUE, @title, @question, @answer_type,
        @possible_answers, @allow_na, @sample_mode, @sample_value, @effective_daily_sample,
        @est_daily_cost_usd, @start_date, @end_date, @filter_platform, @filter_sub_agent,
        @min_turns, @model_endpoint, 'ACTIVE', @created_by, CURRENT_TIMESTAMP(), CURRENT_TIMESTAMP()
    )
    """
    params = [
        bigquery.ScalarQueryParameter("scorecard_id", "STRING", scorecard_id),
        bigquery.ScalarQueryParameter("version", "INT64", version),
        bigquery.ScalarQueryParameter("title", "STRING", title.strip()),
        bigquery.ScalarQueryParameter("question", "STRING", question.strip()),
        bigquery.ScalarQueryParameter("answer_type", "STRING", answer_type),
        bigquery.ArrayQueryParameter("possible_answers", "STRING", possible_answers),
        bigquery.ScalarQueryParameter("allow_na", "BOOL", bool(allow_na)),
        bigquery.ScalarQueryParameter("sample_mode", "STRING", sample_mode),
        bigquery.ScalarQueryParameter("sample_value", "FLOAT64", float(sample_value)),
        bigquery.ScalarQueryParameter(
            "effective_daily_sample", "INT64", int(cost_info["effective_daily_sample"])
        ),
        bigquery.ScalarQueryParameter(
            "est_daily_cost_usd", "FLOAT64", float(cost_info["est_daily_cost_usd"])
        ),
        bigquery.ScalarQueryParameter("start_date", "DATE", start_date_str),
        bigquery.ScalarQueryParameter("end_date", "DATE", end_date_str),
        bigquery.ScalarQueryParameter("filter_platform", "STRING", filter_platform),
        bigquery.ScalarQueryParameter("filter_sub_agent", "STRING", filter_sub_agent),
        bigquery.ScalarQueryParameter("min_turns", "INT64", int(min_turns)),
        bigquery.ScalarQueryParameter("model_endpoint", "STRING", GEMINI_MODEL_ID),
        bigquery.ScalarQueryParameter("created_by", "STRING", principal),
    ]
    client = get_bq_client()
    job = client.query(
        sql,
        job_config=bigquery.QueryJobConfig(
            query_parameters=params,
            labels={"solution": "ces_analytics"},
        ),
    )
    job.result()
    load_scorecards_df.clear()
    return scorecard_id, version


def _sanitize_model_endpoint(model_endpoint: str) -> str:
    """Validate a Vertex AI / BQML Gemini model identifier for literal SQL interpolation."""
    candidate = (model_endpoint or "").strip()
    if not candidate or not re.fullmatch(r"[A-Za-z0-9._/-]+", candidate):
        raise ValueError("Invalid Gemini model endpoint identifier.")
    return candidate


def _build_scorecard_preview_sql(
    model_endpoint: str,
    thinking_level: str = GEMINI_THINKING_LEVEL,
) -> str:
    """Build parameterized DML for on-demand BQML AI.GENERATE scorecard previews."""
    safe_model_id = _sanitize_model_endpoint(model_endpoint)
    safe_thinking = (thinking_level or "MEDIUM").strip().upper()
    if safe_thinking not in {"LOW", "MEDIUM", "HIGH", "XHIGH"}:
        safe_thinking = "MEDIUM"
    return f"""
    INSERT INTO {SCORECARD_RESULTS_TABLE} (
        scorecard_id, version, conversation_id, session_id, session_start_time,
        call_date, sample_hash_rank, agent_platform, final_sub_agent, heuristic_outcome,
        number_of_turns, answer_value, numeric_value, cited_turn, reasoning,
        prompt_tokens, output_tokens, actual_cost_usd, execution_mode, scored_at
    )
    WITH sc AS (
        SELECT * FROM {SCORECARDS_TABLE}
        WHERE scorecard_id = @sc_id AND version = @ver
        LIMIT 1
    ),
    candidates AS (
        SELECT
            sc.scorecard_id, sc.version, sc.question, sc.answer_type, sc.possible_answers, sc.allow_na,
            m.conversation_id, m.session_id, m.session_start_time,
            DATE(m.session_start_time, @tz) AS call_date,
            m.agent_platform, m.conversation_type, m.final_sub_agent,
            m.heuristic_outcome, m.number_of_turns, m.full_conversation_transcript,
            ROW_NUMBER() OVER (
                PARTITION BY DATE(m.session_start_time, @tz)
                ORDER BY FARM_FINGERPRINT(m.conversation_id) ASC
            ) AS sample_hash_rank
        FROM sc
        INNER JOIN {METADATA_TABLE} AS m
            ON DATE(m.session_start_time, @tz) BETWEEN sc.start_date AND sc.end_date
            AND m.number_of_turns >= COALESCE(sc.min_turns, 1)
            AND m.full_conversation_transcript IS NOT NULL
            AND (UPPER(sc.filter_platform) IN ('ALL', 'ALL CES') OR UPPER(m.conversation_type) = UPPER(sc.filter_platform))
            AND (UPPER(sc.filter_sub_agent) = 'ALL' OR m.final_sub_agent = sc.filter_sub_agent)
        WHERE NOT EXISTS (
            SELECT 1 FROM {SCORECARD_RESULTS_TABLE} AS ex
            WHERE ex.scorecard_id = sc.scorecard_id
              AND ex.version = sc.version
              AND ex.conversation_id = m.conversation_id
        )
        ORDER BY sample_hash_rank ASC, m.session_start_time DESC
        LIMIT @max_rows
    ),
    evaluated AS (
        SELECT
            c.*,
            AI.GENERATE(
                prompt => CONCAT(
                    'Evaluate this customer conversation transcript against the question.\\n',
                    'Question: ', c.question, '\\n',
                    'Answer type: ', c.answer_type,
                    ' | Allowed options: [', ARRAY_TO_STRING(c.possible_answers, ', '), ']\\n',
                    'Provide concise 1-sentence reasoning and cite turn number.\\n\\n',
                    SUBSTR(c.full_conversation_transcript, 1, 10000)
                ),
                endpoint => '{safe_model_id}',
                model_params => JSON '{{"generationConfig": {{"maxOutputTokens": 2048, "thinkingConfig": {{"thinkingLevel": "{safe_thinking}"}}}}}}',
                output_schema => 'answer_value STRING, numeric_value FLOAT64, cited_turn INT64, reasoning STRING'
            ) AS llm_out
        FROM candidates AS c
    )
    SELECT
        e.scorecard_id, e.version, e.conversation_id, e.session_id, e.session_start_time,
        e.call_date, e.sample_hash_rank, e.agent_platform, e.final_sub_agent,
        e.heuristic_outcome, e.number_of_turns,
        COALESCE(NULLIF(TRIM(e.llm_out.answer_value), ''), IF(e.allow_na, 'N/A', 'UNPARSEABLE')),
        e.llm_out.numeric_value,
        COALESCE(e.llm_out.cited_turn, 1),
        NULLIF(TRIM(e.llm_out.reasoning), ''),
        SAFE_CAST(JSON_VALUE(e.llm_out.full_response, '$.usage_metadata.prompt_token_count') AS INT64),
        SAFE_CAST(JSON_VALUE(e.llm_out.full_response, '$.usage_metadata.candidates_token_count') AS INT64),
        ROUND(
            (COALESCE(SAFE_CAST(JSON_VALUE(e.llm_out.full_response, '$.usage_metadata.prompt_token_count') AS FLOAT64), 0.0) / 1000000.0) * 0.30
            + (COALESCE(SAFE_CAST(JSON_VALUE(e.llm_out.full_response, '$.usage_metadata.candidates_token_count') AS FLOAT64), 0.0) / 1000000.0) * 2.50,
            6
        ),
        'PREVIEW',
        CURRENT_TIMESTAMP()
    FROM evaluated AS e
    WHERE e.llm_out.full_response IS NOT NULL
    """


def run_scorecard_preview(
    scorecard_id: str,
    version: int,
    max_conversations: int = 25,
) -> int:
    """Execute an on-demand BQML AI.GENERATE preview over deterministic sample rows."""
    require_scorecard_editor()
    safe_limit = max(1, min(250, int(max_conversations)))
    tz = DEFAULT_TIMEZONE
    sql = _build_scorecard_preview_sql(GEMINI_MODEL_ID)
    client = get_bq_client()
    job = client.query(
        sql,
        job_config=bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("sc_id", "STRING", scorecard_id),
                bigquery.ScalarQueryParameter("ver", "INT64", int(version)),
                bigquery.ScalarQueryParameter("tz", "STRING", tz),
                bigquery.ScalarQueryParameter("max_rows", "INT64", safe_limit),
            ],
            labels={"solution": "ces_analytics"},
        ),
    )
    job.result()
    load_scorecards_df.clear()
    load_scorecard_results_df.clear()
    return int(job.num_dml_affected_rows or 0)


def update_scorecard_status(scorecard_id: str, version: int, new_status: str) -> None:
    """Update a scorecard's lifecycle status (ACTIVE, PAUSED, or ARCHIVED)."""
    require_scorecard_editor()
    normalized = (new_status or "").strip().upper()
    if normalized not in {"ACTIVE", "PAUSED", "ARCHIVED"}:
        raise ValueError(f"Unsupported scorecard status: {new_status}")
    sql = f"""
    UPDATE {SCORECARDS_TABLE}
    SET status = @new_status, updated_at = CURRENT_TIMESTAMP()
    WHERE scorecard_id = @sc_id AND version = @ver
    """
    client = get_bq_client()
    job = client.query(
        sql,
        job_config=bigquery.QueryJobConfig(
            query_parameters=[
                bigquery.ScalarQueryParameter("new_status", "STRING", normalized),
                bigquery.ScalarQueryParameter("sc_id", "STRING", scorecard_id),
                bigquery.ScalarQueryParameter("ver", "INT64", int(version)),
            ],
            labels={"solution": "ces_analytics"},
        ),
    )
    job.result()
    load_scorecards_df.clear()


def delete_scorecard(scorecard_id: str, version: int) -> None:
    """Permanently delete a scorecard definition and its evaluated preview/batch rows."""
    require_scorecard_editor()
    client = get_bq_client()
    params = [
        bigquery.ScalarQueryParameter("sc_id", "STRING", scorecard_id),
        bigquery.ScalarQueryParameter("ver", "INT64", int(version)),
    ]
    for table in (SCORECARD_RESULTS_TABLE, SCORECARDS_TABLE):
        sql = f"""
        DELETE FROM {table}
        WHERE scorecard_id = @sc_id AND version = @ver
        """
        job = client.query(
            sql,
            job_config=bigquery.QueryJobConfig(
                query_parameters=params,
                labels={"solution": "ces_analytics"},
            ),
        )
        job.result()
    load_scorecards_df.clear()
    load_scorecard_results_df.clear()
