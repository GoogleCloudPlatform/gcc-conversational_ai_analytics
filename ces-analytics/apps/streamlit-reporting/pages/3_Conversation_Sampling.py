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

"""Page 3: Conversation Sampling — Interactive Cross-Filter Grid, Sample Audit & CSV Export."""

import pandas as pd
import streamlit as st

from utils.bq_client import load_conversations_df, load_transcripts_batch
from utils.filters import get_applied_filters
from utils.formatting import (
    esc,
    format_duration,
    render_kpi_card,
    render_outcome_badge,
    render_platform_badge,
    render_transcript_lines,
    safe_float,
    safe_int,
    safe_str,
    section_header,
)

f = get_applied_filters()

st.markdown(
    section_header(
        "Conversation Sampling Workbench",
        "Interactive in-memory cross-filtering across key CES dimensions with lazy transcript preview and CSV export",
    ),
    unsafe_allow_html=True,
)

try:
    base_df = load_conversations_df(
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
    st.warning("Unable to query conversation_metadata from BigQuery.")
    st.caption(f"Diagnostic detail: {type(exc).__name__}")
    st.stop()

if base_df is None or base_df.empty:
    st.info("No conversations matched the active Global Filters.")
    st.stop()

# ---------------------------------------------------------------------------
# In-Memory Cross-Filtering Controls (6 Generic CES Dimensions)
# ---------------------------------------------------------------------------
def _sorted_opts(df: pd.DataFrame, col: str) -> list:
    if col not in df.columns:
        return []
    return sorted(
        [str(x) for x in df[col].dropna().unique().tolist() if str(x).strip()]
    )


r1 = st.columns(3)
with r1[0]:
    cf_outcome = st.multiselect("Heuristic Outcome", _sorted_opts(base_df, "heuristic_outcome"))
with r1[1]:
    cf_sub = st.multiselect("Final Sub-Agent", _sorted_opts(base_df, "final_sub_agent"))
with r1[2]:
    cf_intent = st.multiselect("Final Intent", _sorted_opts(base_df, "final_intent"))

r2 = st.columns(3)
with r2[0]:
    cf_event = st.multiselect("Final Event", _sorted_opts(base_df, "final_event"))
with r2[1]:
    cf_channel = st.multiselect("Channel", _sorted_opts(base_df, "channel"))
with r2[2]:
    cf_flags = st.multiselect(
        "Diagnostic Flags",
        options=["Has Tool Error", "Guardrail Triggered", "Looping", "Escalated"],
    )

filtered = base_df.copy()
if cf_outcome:
    filtered = filtered[filtered["heuristic_outcome"].astype(str).isin(cf_outcome)]
if cf_sub:
    filtered = filtered[filtered["final_sub_agent"].astype(str).isin(cf_sub)]
if cf_intent:
    filtered = filtered[filtered["final_intent"].astype(str).isin(cf_intent)]
if cf_event:
    filtered = filtered[filtered["final_event"].astype(str).isin(cf_event)]
if cf_channel:
    filtered = filtered[filtered["channel"].astype(str).isin(cf_channel)]
if "Has Tool Error" in cf_flags:
    filtered = filtered[filtered["has_tool_error"] == True]
if "Guardrail Triggered" in cf_flags:
    filtered = filtered[filtered["any_guardrail_triggered"] == True]
if "Looping" in cf_flags:
    filtered = filtered[filtered["is_looping"] == True]
if "Escalated" in cf_flags:
    filtered = filtered[filtered["is_escalated"] == True]

# Matched Cohort Strip
m_cnt = len(filtered)
m_contain = (float(filtered["is_contained"].mean()) * 100.0) if m_cnt else 0.0
m_turns = safe_float(filtered["number_of_turns"].mean(), 0.0) if m_cnt else 0.0
m_lat = safe_float(filtered["avg_perceived_latency_ms"].mean(), 0.0) if m_cnt else 0.0

k1, k2, k3, k4 = st.columns(4)
with k1:
    st.markdown(render_kpi_card("Matched Cohort", f"{m_cnt:,}", f"of {len(base_df):,} loaded", "blue"), unsafe_allow_html=True)
with k2:
    st.markdown(render_kpi_card("Cohort Containment", f"{m_contain:.1f}%", "Not escalated", "green"), unsafe_allow_html=True)
with k3:
    st.markdown(render_kpi_card("Avg Turns", f"{m_turns:.1f}", "Per conversation", "purple"), unsafe_allow_html=True)
with k4:
    st.markdown(render_kpi_card("Avg Latency", f"{m_lat:,.0f} ms", "Perceived latency", "cyan"), unsafe_allow_html=True)

if filtered.empty:
    st.info("No conversations match the current cross-filter combination.")
    st.stop()

# ---------------------------------------------------------------------------
# Sample Size, CSV Export & Lazy Transcript Hydration
# ---------------------------------------------------------------------------
ctrl_l, ctrl_r = st.columns([2.5, 1.0], vertical_alignment="bottom")
with ctrl_l:
    sample_n = st.slider("Displayed Sample Size", min_value=5, max_value=100, value=25, step=5)
sample_df = filtered.head(sample_n).copy()
export_df = filtered.head(500).copy()

with ctrl_r:
    st.download_button(
        label=f"Export CSV ({len(export_df):,} rows)",
        data=export_df.to_csv(index=False).encode("utf-8"),
        file_name=f"ces_conversation_sample_{f['start_date']}_{f['end_date']}.csv",
        mime="text/csv",
        type="primary",
        use_container_width=True,
    )

tx_map = load_transcripts_batch(tuple(sample_df["conversation_id"].astype(str).tolist()))

st.markdown(
    section_header(
        f"Sampled Conversations ({len(sample_df):,})",
        "Expand any conversation row below to inspect the stitched transcript or jump to Transcript Explorer",
    ),
    unsafe_allow_html=True,
)

for _, row in sample_df.iterrows():
    cid = safe_str(row["conversation_id"])
    ts = pd.to_datetime(row["session_start_time"], utc=True).tz_convert(f["tz_iana"]).strftime("%Y-%m-%d %H:%M")
    sub = safe_str(row["final_sub_agent"], "Unassigned")
    out = safe_str(row["heuristic_outcome"], "UNKNOWN")
    utt = safe_str(row["opening_user_utterance"], "—")[:90]
    label = f"{ts} ({f['tz_abbr']}) | {cid} | {out} | {sub} | \"{utt}\""
    with st.expander(label, expanded=False):
        badges = (
            f"{render_platform_badge(row['conversation_type'])} "
            f"{render_outcome_badge(row['heuristic_outcome'])} "
            f'<span class="badge badge-neutral">{esc(row["channel"])}</span> '
            f'<span class="badge badge-neutral">{safe_int(row["number_of_turns"])} turns</span> '
            f'<span class="badge badge-neutral">{format_duration(row["handle_time_sec"])}</span> '
            f'<span class="badge badge-neutral">{safe_float(row["avg_perceived_latency_ms"]):,.0f} ms avg</span>'
        )
        st.markdown(badges, unsafe_allow_html=True)
        if st.button("Open in Transcript Explorer", key=f"open_tx_{cid}"):
            st.session_state["explorer_lookup_id"] = cid
            st.switch_page("pages/4_Transcript_Explorer.py")
        render_transcript_lines(tx_map.get(cid, ""))
