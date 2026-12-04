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

"""Page 2: Agent & Tool Telemetry — Sub-Agent Transitions, Latency, Tokens, Guardrails & Tool League Table."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from utils.auth import ENABLE_DFCX_HYBRID
from utils.bq_client import (
    load_conversations_df,
    load_node_transitions_df,
    load_tool_executions_summary_df,
)
from utils.filters import get_applied_filters
from utils.formatting import (
    esc,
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
        "Agent & Tool Telemetry",
        "Sub-agent handoffs, latency SLAs, LLM token consumption, guardrails, and tool/webhook performance",
    ),
    unsafe_allow_html=True,
)

try:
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
    trans_df = load_node_transitions_df(
        f["start_date"],
        f["end_date"],
        f["tz_iana"],
        tuple(f["conversation_types"]),
        tuple(f["channels"]),
        tuple(f["agents"]),
    )
    tools_df = load_tool_executions_summary_df(
        f["start_date"],
        f["end_date"],
        f["tz_iana"],
        tuple(f["conversation_types"]),
        tuple(f["channels"]),
        tuple(f["agents"]),
    )
except Exception as exc:
    st.warning("Unable to load telemetry tables from BigQuery yet.")
    st.caption(f"Diagnostic detail: {type(exc).__name__}")
    st.stop()

if conv_df is None or conv_df.empty:
    st.info("No conversations matched the active filters.")
    st.stop()

# ---------------------------------------------------------------------------
# Telemetry KPI Strip
# ---------------------------------------------------------------------------
p50_lat = safe_float(conv_df["avg_perceived_latency_ms"].quantile(0.50), 0.0)
p95_lat = safe_float(conv_df["avg_perceived_latency_ms"].quantile(0.95), 0.0)
avg_llm = safe_float(conv_df["avg_llm_latency_ms"].mean(), 0.0)
avg_rag = safe_float(conv_df["avg_rag_latency_ms"].mean(), 0.0)
total_tokens = int(conv_df["total_llm_tokens"].fillna(0).sum())
guardrail_hits = int(conv_df["any_guardrail_triggered"].fillna(False).sum())
looping_cnt = int(conv_df["is_looping"].fillna(False).sum())

c1, c2, c3, c4, c5 = st.columns(5)
with c1:
    st.markdown(
        render_kpi_card("P50 Latency", f"{p50_lat:,.0f} ms", f"P95: {p95_lat:,.0f} ms · Perceived", "blue"),
        unsafe_allow_html=True,
    )
with c2:
    st.markdown(
        render_kpi_card("Avg LLM Latency", f"{avg_llm:,.0f} ms", f"Avg RAG: {avg_rag:,.0f} ms", "cyan"),
        unsafe_allow_html=True,
    )
with c3:
    st.markdown(
        render_kpi_card("Total LLM Tokens", f"{total_tokens:,}", "Input + Output + Thought", "purple"),
        unsafe_allow_html=True,
    )
with c4:
    st.markdown(
        render_kpi_card(
            "Guardrail Triggers",
            f"{guardrail_hits:,}",
            f"{(guardrail_hits / max(1, len(conv_df)) * 100):.2f}% of conversations",
            "amber",
        ),
        unsafe_allow_html=True,
    )
with c5:
    st.markdown(
        render_kpi_card(
            "Looping Conversations",
            f"{looping_cnt:,}",
            f"{(looping_cnt / max(1, len(conv_df)) * 100):.2f}% repeated utterances/no-match",
            "red",
        ),
        unsafe_allow_html=True,
    )

# ---------------------------------------------------------------------------
# Sub-Agent Transition Sankey & Latency Distribution
# ---------------------------------------------------------------------------
left, right = st.columns([1.45, 1.0])

with left:
    with st.container(border=True):
        st.markdown(
            '<div class="chart-title">Sub-Agent &amp; Flow Handoff Sankey</div>'
            '<div class="chart-subtitle">Top cross-node transitions across CES sub-agents and delegated flows</div>',
            unsafe_allow_html=True,
        )
        if trans_df is not None and not trans_df.empty:
            top_edges = trans_df.head(20).copy()
            src_labels = [f"{s} (from)" for s in top_edges["source_node"].fillna("Unknown")]
            tgt_labels = [f"{t} (to)" for t in top_edges["target_node"].fillna("Unknown")]
            nodes = list(dict.fromkeys(src_labels + tgt_labels))
            idx_map = {n: i for i, n in enumerate(nodes)}
            fig_sankey = go.Figure(
                data=[
                    go.Sankey(
                        node=dict(
                            pad=14,
                            thickness=18,
                            line=dict(color="rgba(148,163,184,0.35)", width=1),
                            label=[n.replace(" (from)", "").replace(" (to)", "") for n in nodes],
                            color="#1a73e8",
                        ),
                        link=dict(
                            source=[idx_map[s] for s in src_labels],
                            target=[idx_map[t] for t in tgt_labels],
                            value=top_edges["conversations"].tolist(),
                            color="rgba(59,130,246,0.28)",
                        ),
                    )
                ]
            )
            style_plotly_fig(fig_sankey, dark, height=360)
            st.plotly_chart(fig_sankey, use_container_width=True, config={"displayModeBar": False})
        else:
            st.info("No multi-agent handoff transitions recorded in this date window.")

with right:
    with st.container(border=True):
        st.markdown(
            '<div class="chart-title">Perceived Latency Distribution</div>'
            '<div class="chart-subtitle">Conversation average latency histogram with 800ms / 2000ms SLA markers</div>',
            unsafe_allow_html=True,
        )
        lat_series = conv_df["avg_perceived_latency_ms"].dropna()
        if not lat_series.empty:
            fig_hist = px.histogram(
                lat_series.clip(upper=lat_series.quantile(0.99)),
                nbins=30,
                labels={"value": "Avg Perceived Latency (ms)"},
                color_discrete_sequence=["#1a73e8"],
            )
            fig_hist.add_vline(x=800, line_dash="dash", line_color="#16a34a", annotation_text="800ms")
            fig_hist.add_vline(x=2000, line_dash="dash", line_color="#f59e0b", annotation_text="2000ms")
            fig_hist.update_layout(showlegend=False)
            style_plotly_fig(fig_hist, dark, height=360)
            st.plotly_chart(fig_hist, use_container_width=True, config={"displayModeBar": False})
        else:
            st.info("No latency spans available for the selected conversations.")

# ---------------------------------------------------------------------------
# Tools & Webhooks League Table
# ---------------------------------------------------------------------------
st.markdown(
    section_header(
        "Tools & Webhooks League Table",
        "Execution volume, P50/P95 latency, >800ms SLA breaches, and error rates from conversation_tool_executions",
    ),
    unsafe_allow_html=True,
)

if tools_df is not None and not tools_df.empty:
    rows_html = []
    for _, r in tools_df.iterrows():
        err_pct = safe_float(r["error_rate_pct"])
        err_cls = "badge-green" if err_pct == 0 else ("badge-amber" if err_pct < 5 else "badge-red")
        p95_val = safe_float(r["p95_latency_ms"])
        raw_err = str(r["sample_error"] or "").strip()
        short_err = (raw_err[:90] + "...") if len(raw_err) > 90 else (raw_err or "—")
        err_title = f' title="{esc(raw_err[:400])}"' if raw_err else ""
        rows_html.append(
            "<tr>"
            f'<td class="col-wrap" style="width:22%;"><strong>{esc(r["exec_name"])}</strong></td>'
            f'<td class="col-nowrap" style="width:15%;"><span class="badge badge-blue" title="{esc(r["exec_type"])}">{esc(r["exec_type"])}</span></td>'
            f'<td class="col-wrap" style="width:13%;">{esc(r["owning_agent"] or "—")}</td>'
            f'<td class="mono col-nowrap" style="width:6%;">{safe_int(r["total_calls"]):,}</td>'
            f'<td class="mono col-nowrap" style="width:7%;">{safe_float(r["p50_latency_ms"]):,.0f} ms</td>'
            f'<td class="mono col-nowrap" style="width:7%;">{p95_val:,.0f} ms</td>'
            f'<td class="mono col-nowrap" style="width:6%;">{safe_int(r["sla_breaches_gt_800ms"]):,}</td>'
            f'<td class="col-nowrap" style="width:7%;"><span class="badge {err_cls}">{err_pct:.2f}%</span></td>'
            f'<td class="mono col-error" style="width:17%;"{err_title}>{esc(short_err)}</td>'
            "</tr>"
        )
    st.markdown(
        '<div class="table-card" style="max-height:440px;overflow-y:auto;padding-top:0;"><table class="data-table" style="table-layout:fixed;">'
        "<thead><tr>"
        '<th style="width:22%;position:sticky;top:0;z-index:2;">Tool / Webhook</th>'
        '<th style="width:15%;position:sticky;top:0;z-index:2;">Type</th>'
        '<th style="width:13%;position:sticky;top:0;z-index:2;">Owning Sub-Agent</th>'
        '<th style="width:6%;position:sticky;top:0;z-index:2;">Calls</th>'
        '<th style="width:7%;position:sticky;top:0;z-index:2;">P50</th>'
        '<th style="width:7%;position:sticky;top:0;z-index:2;">P95</th>'
        '<th style="width:6%;position:sticky;top:0;z-index:2;">&gt;800ms</th>'
        '<th style="width:7%;position:sticky;top:0;z-index:2;">Error %</th>'
        '<th style="width:17%;position:sticky;top:0;z-index:2;">Sample Error</th>'
        "</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody></table></div>",
        unsafe_allow_html=True,
    )
else:
    st.info("No tool or webhook invocations recorded in the active time window.")

# ---------------------------------------------------------------------------
# Optional Hybrid CES <-> Dialogflow CX Diagnostics Section
# ---------------------------------------------------------------------------
if ENABLE_DFCX_HYBRID:
    st.markdown(
        section_header(
            "Hybrid CES + Dialogflow CX Diagnostics",
            "Comparison of Pure CES, Hybrid (CES + DFCX), and Pure DFCX conversation topologies",
        ),
        unsafe_allow_html=True,
    )
    hyb_summary = (
        conv_df.groupby("conversation_type", as_index=False)
        .agg(
            conversations=("conversation_id", "count"),
            containment_pct=("is_contained", lambda s: float(s.mean()) * 100.0),
            avg_turns=("number_of_turns", "mean"),
            avg_latency_ms=("avg_perceived_latency_ms", "mean"),
            avg_tokens=("total_llm_tokens", "mean"),
        )
    )
    h_rows = []
    for _, r in hyb_summary.iterrows():
        h_rows.append(
            "<tr>"
            f"<td><strong>{esc(r['conversation_type'])}</strong></td>"
            f'<td class="mono">{safe_int(r["conversations"]):,}</td>'
            f'<td class="mono">{safe_float(r["containment_pct"]):.1f}%</td>'
            f'<td class="mono">{safe_float(r["avg_turns"]):.1f}</td>'
            f'<td class="mono">{safe_float(r["avg_latency_ms"]):,.0f} ms</td>'
            f'<td class="mono">{safe_float(r["avg_tokens"]):,.0f}</td>'
            "</tr>"
        )
    st.markdown(
        '<div class="table-card"><table class="data-table">'
        "<thead><tr><th>Topology</th><th>Conversations</th><th>Containment %</th>"
        "<th>Avg Turns</th><th>Avg Latency</th><th>Avg Tokens</th></tr></thead>"
        f"<tbody>{''.join(h_rows)}</tbody></table></div>",
        unsafe_allow_html=True,
    )
