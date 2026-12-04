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

"""Page 1: Executive Summary — Headline KPIs, Daily Volume Trends & Sub-Agent Performance."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from utils.auth import ENABLE_DFCX_HYBRID
from utils.bq_client import load_conversations_df, load_hourly_rollup_df
from utils.filters import get_applied_filters
from utils.formatting import (
    esc,
    format_duration,
    is_dark_mode,
    render_kpi_card,
    safe_float,
    safe_int,
    section_header,
    style_plotly_fig,
)

dark = is_dark_mode()
f = get_applied_filters()

st.markdown(
    section_header(
        "Executive Summary",
        f"Window: {f['start_date']} to {f['end_date']} ({f['tz_abbr']}) · Unified conversation grain",
    ),
    unsafe_allow_html=True,
)

try:
    rollup_df = load_hourly_rollup_df(
        f["start_date"],
        f["end_date"],
        f["tz_iana"],
        tuple(f["conversation_types"]),
        tuple(f["channels"]),
        tuple(f["agents"]),
        tuple(f["sub_agents"]),
        tuple(f["outcomes"]),
    )
    conv_df = load_conversations_df(
        f["start_date"],
        f["end_date"],
        f["tz_iana"],
        tuple(f["conversation_types"]),
        tuple(f["channels"]),
        tuple(f["agents"]),
        tuple(f["sub_agents"]),
        tuple(f["outcomes"]),
        f.get("conversation_id", ""),
    )
except Exception as exc:
    st.warning(
        "Analytics tables are not populated yet or BigQuery access is still propagating. "
        "Run the Dataform pipeline or seed synthetic demo data with `demo/generate_demo_data.py`."
    )
    st.caption(f"Diagnostic detail: {type(exc).__name__}")
    st.stop()

if (rollup_df is None or rollup_df.empty) and (conv_df is None or conv_df.empty):
    st.info(
        "No conversations matched the active date window and filters. "
        "Expand the date range above or run `python3 demo/generate_demo_data.py` to populate sample data."
    )
    st.stop()

# Prefer exact uncapped hourly rollup when no conversation_id filter is active
use_rollup = (
    not f.get("conversation_id")
    and rollup_df is not None
    and not rollup_df.empty
)

if use_rollup:
    total_convs = int(rollup_df["total_conversations"].sum())
    total_sessions = int(rollup_df["total_sessions"].sum())
    contained = int(rollup_df["contained_conversations"].sum())
    escalated = int(rollup_df["escalated_conversations"].sum())
    ht_sum = float(rollup_df["handle_time_sum_sec"].sum())
    ht_cnt = max(1, int(rollup_df["handle_time_cnt"].sum()))
    avg_ht = ht_sum / ht_cnt
    lat_sum = float(rollup_df["perceived_latency_sum_ms"].sum())
    lat_cnt = max(1, int(rollup_df["perceived_latency_cnt"].sum()))
    avg_lat = lat_sum / lat_cnt
    total_tools = int(rollup_df["total_tool_calls"].sum())
    failed_tools = int(rollup_df["failed_tool_calls"].sum())
else:
    total_convs = len(conv_df)
    total_sessions = int(conv_df["session_count"].fillna(1).sum())
    contained = int(conv_df["is_contained"].fillna(False).sum())
    escalated = int(conv_df["is_escalated"].fillna(False).sum())
    avg_ht = safe_float(conv_df["handle_time_sec"].mean(), 0.0)
    avg_lat = safe_float(conv_df["avg_perceived_latency_ms"].mean(), 0.0)
    total_tools = int(conv_df["total_tool_calls"].fillna(0).sum())
    failed_tools = int(conv_df["failed_tool_calls"].fillna(0).sum())

contain_pct = (contained / total_convs * 100.0) if total_convs else 0.0
escal_pct = (escalated / total_convs * 100.0) if total_convs else 0.0
tool_ok_pct = (
    ((total_tools - failed_tools) / total_tools * 100.0) if total_tools else 100.0
)

k1, k2, k3, k4, k5, k6 = st.columns(6)
with k1:
    st.markdown(
        render_kpi_card(
            "Conversations",
            f"{total_convs:,}",
            f"{total_sessions:,} constituent sessions",
            "blue",
        ),
        unsafe_allow_html=True,
    )
with k2:
    st.markdown(
        render_kpi_card(
            "Containment Rate",
            f"{contain_pct:.1f}%",
            f"{contained:,} contained in agent",
            "green",
        ),
        unsafe_allow_html=True,
    )
with k3:
    st.markdown(
        render_kpi_card(
            "Escalation Rate",
            f"{escal_pct:.1f}%",
            f"{escalated:,} escalated / handoff",
            "amber",
        ),
        unsafe_allow_html=True,
    )
with k4:
    st.markdown(
        render_kpi_card(
            "Avg Latency",
            f"{avg_lat:,.0f} ms",
            "Perceived turn latency",
            "cyan",
        ),
        unsafe_allow_html=True,
    )
with k5:
    st.markdown(
        render_kpi_card(
            "Avg Handle Time",
            format_duration(avg_ht),
            "End-to-end wall clock",
            "purple",
        ),
        unsafe_allow_html=True,
    )
with k6:
    st.markdown(
        render_kpi_card(
            "Tool Success Rate",
            f"{tool_ok_pct:.1f}%",
            f"{total_tools:,} calls ({failed_tools:,} errors)",
            "green" if tool_ok_pct >= 98.0 else "red",
        ),
        unsafe_allow_html=True,
    )

# ---------------------------------------------------------------------------
# Row 2: Daily Volume & Containment Trend + Outcome Distribution
# ---------------------------------------------------------------------------
c_left, c_right = st.columns([1.8, 1.0])

with c_left:
    with st.container(border=True):
        st.markdown(
            '<div class="chart-title">Daily Conversation Volume &amp; Containment Trend</div>'
            '<div class="chart-subtitle">Conversations grouped by local date with containment percentage overlay</div>',
            unsafe_allow_html=True,
        )
        if use_rollup:
            ts_df = rollup_df.copy()
            ts_df["local_day"] = (
                pd.to_datetime(ts_df["hour_bucket"], utc=True)
                .dt.tz_convert(f["tz_iana"])
                .dt.strftime("%Y-%m-%d")
            )
            daily = (
                ts_df.groupby("local_day", as_index=False)
                .agg(
                    conversations=("total_conversations", "sum"),
                    contained=("contained_conversations", "sum"),
                    escalated=("escalated_conversations", "sum"),
                )
                .sort_values("local_day")
            )
        else:
            ts_df = conv_df.copy()
            ts_df["local_day"] = (
                pd.to_datetime(ts_df["session_start_time"], utc=True)
                .dt.tz_convert(f["tz_iana"])
                .dt.strftime("%Y-%m-%d")
            )
            daily = (
                ts_df.groupby("local_day", as_index=False)
                .agg(
                    conversations=("conversation_id", "count"),
                    contained=("is_contained", "sum"),
                    escalated=("is_escalated", "sum"),
                )
                .sort_values("local_day")
            )

        daily["containment_pct"] = (
            daily["contained"] / daily["conversations"].replace(0, 1) * 100.0
        )

        fig_trend = go.Figure()
        fig_trend.add_trace(
            go.Bar(
                x=daily["local_day"],
                y=daily["contained"],
                name="Contained",
                marker_color="#16a34a",
            )
        )
        fig_trend.add_trace(
            go.Bar(
                x=daily["local_day"],
                y=daily["escalated"],
                name="Escalated",
                marker_color="#f59e0b",
            )
        )
        fig_trend.add_trace(
            go.Scatter(
                x=daily["local_day"],
                y=daily["containment_pct"],
                name="Containment %",
                yaxis="y2",
                mode="lines+markers",
                line=dict(color="#1a73e8", width=2.5),
            )
        )
        fig_trend.update_layout(
            barmode="stack",
            xaxis=dict(type="category"),
            yaxis2=dict(
                overlaying="y",
                side="right",
                range=[0, 105],
                ticksuffix="%",
                showgrid=False,
            ),
        )
        style_plotly_fig(fig_trend, dark, height=330)
        st.plotly_chart(fig_trend, use_container_width=True, config={"displayModeBar": False})

with c_right:
    with st.container(border=True):
        st.markdown(
            '<div class="chart-title">Heuristic Outcome Mix</div>'
            '<div class="chart-subtitle">Distribution across standard CES/CXAS outcome classifications</div>',
            unsafe_allow_html=True,
        )
        if use_rollup:
            out_df = (
                rollup_df.groupby("heuristic_outcome", as_index=False)["total_conversations"]
                .sum()
                .rename(columns={"total_conversations": "count"})
            )
        else:
            out_df = (
                conv_df["heuristic_outcome"]
                .fillna("UNKNOWN")
                .value_counts()
                .reset_index()
            )
            out_df.columns = ["heuristic_outcome", "count"]

        color_map = {
            "CONTAINED": "#16a34a",
            "ESCALATED": "#f59e0b",
            "ABANDONED": "#ef4444",
            "DISCONNECTED": "#dc2626",
            "INCOMPLETE": "#64748b",
        }
        fig_out = px.pie(
            out_df,
            names="heuristic_outcome",
            values="count",
            hole=0.58,
            color="heuristic_outcome",
            color_discrete_map=color_map,
        )
        style_plotly_fig(fig_out, dark, height=330)
        st.plotly_chart(fig_out, use_container_width=True, config={"displayModeBar": False})

# ---------------------------------------------------------------------------
# Row 3: Channel & Topology Split + Sub-Agent Performance Table
# ---------------------------------------------------------------------------
b1, b2 = st.columns([1.0, 1.6])

with b1:
    with st.container(border=True):
        st.markdown(
            '<div class="chart-title">Channel &amp; Platform Split</div>'
            '<div class="chart-subtitle">Voice vs. Chat breakdown by conversation topology</div>',
            unsafe_allow_html=True,
        )
        if use_rollup:
            ch_df = (
                rollup_df.groupby(["channel", "conversation_type"], as_index=False)["total_conversations"]
                .sum()
                .rename(columns={"total_conversations": "conversations"})
            )
        else:
            ch_df = (
                conv_df.groupby(["channel", "conversation_type"], as_index=False)["conversation_id"]
                .count()
                .rename(columns={"conversation_id": "conversations"})
            )
        fig_ch = px.bar(
            ch_df,
            x="channel",
            y="conversations",
            color="conversation_type",
            barmode="group",
            color_discrete_map={"CES": "#1a73e8", "Hybrid": "#7c3aed", "DFCX": "#0891b2"},
        )
        style_plotly_fig(fig_ch, dark, height=230)
        st.plotly_chart(fig_ch, use_container_width=True, config={"displayModeBar": False})

    with st.container(border=True):
        st.markdown(
            '<div class="chart-title">Hourly Traffic Pattern</div>'
            f'<div class="chart-subtitle">Conversation volume by hour of day ({f["tz_abbr"]})</div>',
            unsafe_allow_html=True,
        )
        if use_rollup:
            hr_df = rollup_df.copy()
            hr_df["local_hour"] = (
                pd.to_datetime(hr_df["hour_bucket"], utc=True)
                .dt.tz_convert(f["tz_iana"])
                .dt.hour
            )
            hourly = (
                hr_df.groupby("local_hour", as_index=False)["total_conversations"]
                .sum()
                .rename(columns={"total_conversations": "conversations"})
            )
        else:
            hr_df = conv_df.copy()
            hr_df["local_hour"] = (
                pd.to_datetime(hr_df["session_start_time"], utc=True)
                .dt.tz_convert(f["tz_iana"])
                .dt.hour
            )
            hourly = (
                hr_df.groupby("local_hour", as_index=False)["conversation_id"]
                .count()
                .rename(columns={"conversation_id": "conversations"})
            )
        all_hours = pd.DataFrame({"local_hour": list(range(24))})
        hourly = all_hours.merge(hourly, on="local_hour", how="left").fillna({"conversations": 0})
        hourly["hour_label"] = hourly["local_hour"].map(lambda h: f"{h:02d}:00")
        fig_hr = px.bar(
            hourly,
            x="hour_label",
            y="conversations",
            color_discrete_sequence=["#1a73e8"],
            labels={"hour_label": f"Hour ({f['tz_abbr']})", "conversations": "Conversations"},
        )
        fig_hr.update_layout(
            showlegend=False,
            xaxis=dict(type="category", dtick=3),
        )
        style_plotly_fig(fig_hr, dark, height=225)
        st.plotly_chart(fig_hr, use_container_width=True, config={"displayModeBar": False})

with b2:
    with st.container(border=True, height=655):
        st.markdown(
            '<div class="chart-title">Sub-Agent Performance Leaderboard</div>'
            '<div class="chart-subtitle">Volume, containment, escalation, and average perceived latency by final sub-agent</div>',
            unsafe_allow_html=True,
        )
        if use_rollup:
            sub_df = (
                rollup_df.groupby("final_sub_agent", as_index=False)
                .agg(
                    conversations=("total_conversations", "sum"),
                    contained=("contained_conversations", "sum"),
                    escalated=("escalated_conversations", "sum"),
                    lat_sum=("perceived_latency_sum_ms", "sum"),
                    lat_cnt=("perceived_latency_cnt", "sum"),
                    tokens=("total_llm_tokens", "sum"),
                )
                .sort_values("conversations", ascending=False)
                .head(15)
            )
            sub_df["avg_lat_ms"] = sub_df["lat_sum"] / sub_df["lat_cnt"].replace(0, 1)
        else:
            sub_df = (
                conv_df.groupby("final_sub_agent", dropna=False, as_index=False)
                .agg(
                    conversations=("conversation_id", "count"),
                    contained=("is_contained", "sum"),
                    escalated=("is_escalated", "sum"),
                    avg_lat_ms=("avg_perceived_latency_ms", "mean"),
                    tokens=("total_llm_tokens", "sum"),
                )
                .sort_values("conversations", ascending=False)
                .head(15)
            )

        rows_html = []
        for _, r in sub_df.iterrows():
            cnt = safe_int(r["conversations"])
            c_pct = (safe_int(r["contained"]) / cnt * 100.0) if cnt else 0.0
            e_pct = (safe_int(r["escalated"]) / cnt * 100.0) if cnt else 0.0
            lat = safe_float(r["avg_lat_ms"])
            tok = safe_int(r["tokens"])
            sub_name = esc(r["final_sub_agent"] or "Unassigned")
            rows_html.append(
                f"<tr>"
                f"<td><strong>{sub_name}</strong></td>"
                f'<td class="mono">{cnt:,}</td>'
                f'<td class="mono">{c_pct:.1f}%</td>'
                f'<td class="mono">{e_pct:.1f}%</td>'
                f'<td class="mono">{lat:,.0f} ms</td>'
                f'<td class="mono">{tok:,}</td>'
                f"</tr>"
            )
        table_html = (
            '<table class="data-table">'
            "<thead><tr><th>Final Sub-Agent</th><th>Conversations</th><th>Containment</th>"
            "<th>Escalation</th><th>Avg Latency</th><th>LLM Tokens</th></tr></thead>"
            f"<tbody>{''.join(rows_html)}</tbody></table>"
        )
        st.markdown(table_html, unsafe_allow_html=True)

if ENABLE_DFCX_HYBRID and conv_df is not None and not conv_df.empty:
    hybrid_cnt = int((conv_df["conversation_type"] == "Hybrid").sum())
    st.caption(
        f"Hybrid CES + Dialogflow CX mode active: {hybrid_cnt:,} hybrid conversations in current window. "
        "Inspect cross-platform handoffs in Agent & Tool Telemetry."
    )
