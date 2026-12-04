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

"""Page 4: Transcript Explorer — Turn-by-Turn Timeline, Latency/Tool Audit & Console Deep Links."""

import json
import pandas as pd
import streamlit as st

from utils.bq_client import load_conversation_detail, resolve_active_timezone
from utils.formatting import (
    build_ces_console_url,
    build_cloud_logging_url,
    esc,
    format_duration,
    render_kpi_card,
    render_outcome_badge,
    render_platform_badge,
    safe_float,
    safe_int,
    safe_str,
    section_header,
)

_, tz_iana, tz_abbr = resolve_active_timezone()

st.markdown(
    section_header(
        "Transcript Explorer",
        "Inspect complete multi-session conversations turn-by-turn with latency, tool executions, guardrails, and session parameters",
    ),
    unsafe_allow_html=True,
)

query_param_id = st.query_params.get("conversation_id", "")
default_id = str(
    st.session_state.get("explorer_lookup_id") or query_param_id or ""
).strip()

with st.form("tx_lookup_form", clear_on_submit=False):
    c_in, c_btn = st.columns([4.0, 1.0], vertical_alignment="bottom")
    with c_in:
        lookup_val = st.text_input(
            "Conversation ID, Session ID, or External Call ID",
            value=default_id,
            placeholder="Paste a conversation_id or session_id...",
        )
    with c_btn:
        submitted = st.form_submit_button("Inspect Conversation", type="primary", use_container_width=True)

if submitted:
    st.session_state["explorer_lookup_id"] = lookup_val.strip()

active_id = str(st.session_state.get("explorer_lookup_id") or default_id).strip()
if not active_id:
    st.info(
        "Enter a Conversation ID or Session ID above — or select any conversation from "
        "the Conversation Sampling page to inspect it here."
    )
    st.stop()

try:
    meta_df, turns_df = load_conversation_detail(active_id)
except Exception as exc:
    st.error("Failed to query BigQuery for this conversation.")
    st.caption(f"Diagnostic detail: {type(exc).__name__}")
    st.stop()

if meta_df.empty:
    st.warning(f"No conversation found matching `{active_id}` in the last 180 days.")
    st.stop()

meta = meta_df.iloc[0]
ces_url = build_ces_console_url(
    meta.get("project_id"),
    meta.get("location"),
    meta.get("agent_id"),
    meta.get("session_id"),
)
logs_url = build_cloud_logging_url(meta.get("project_id"), meta.get("session_id"))

# Header Summary Banner
links_parts = []
if ces_url:
    links_parts.append(
        f'<a href="{esc(ces_url)}" target="_blank" rel="noopener noreferrer" '
        f'style="color:var(--blue);font-weight:600;text-decoration:none;">Open in CES Console</a>'
    )
if logs_url:
    links_parts.append(
        f'<a href="{esc(logs_url)}" target="_blank" rel="noopener noreferrer" '
        f'style="color:var(--blue);font-weight:600;text-decoration:none;">View Cloud Logs</a>'
    )
links_html = " &middot; ".join(links_parts)

st.markdown(
    f'<div class="table-card" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.75rem;">'
    f'<div>'
    f'<span class="mono" style="font-size:0.95rem;font-weight:700;">{esc(meta["conversation_id"])}</span> '
    f'{render_platform_badge(meta["conversation_type"])} '
    f'{render_outcome_badge(meta["heuristic_outcome"])} '
    f'<span class="badge badge-neutral">{esc(meta["channel"])}</span>'
    f'</div>'
    f'<div style="font-size:0.82rem;">{links_html}</div>'
    f'</div>',
    unsafe_allow_html=True,
)

k1, k2, k3, k4, k5 = st.columns(5)
with k1:
    st.markdown(render_kpi_card("Turns", f"{safe_int(meta['number_of_turns'])}", f"{safe_int(meta['session_count'])} session(s)", "blue"), unsafe_allow_html=True)
with k2:
    st.markdown(render_kpi_card("Handle Time", format_duration(meta["handle_time_sec"]), safe_str(meta["final_sub_agent"]), "purple"), unsafe_allow_html=True)
with k3:
    st.markdown(render_kpi_card("Avg Latency", f"{safe_float(meta['avg_perceived_latency_ms']):,.0f} ms", f"Max {safe_float(meta['max_perceived_latency_ms']):,.0f} ms", "cyan"), unsafe_allow_html=True)
with k4:
    st.markdown(render_kpi_card("Tool Calls", f"{safe_int(meta['total_tool_calls'])}", f"{safe_int(meta['failed_tool_calls'])} failed", "green" if safe_int(meta["failed_tool_calls"]) == 0 else "red"), unsafe_allow_html=True)
with k5:
    st.markdown(render_kpi_card("LLM Tokens", f"{safe_int(meta['total_llm_tokens']):,}", safe_str(meta["primary_llm_model"], "—"), "amber"), unsafe_allow_html=True)

# Turn-by-Turn Timeline
st.markdown(
    section_header(
        f"Chronological Turn Timeline ({len(turns_df)} turns)",
        f"Timestamps displayed in {tz_abbr}",
    ),
    unsafe_allow_html=True,
)

for idx, t in turns_df.iterrows():
    req_ts = pd.to_datetime(t["request_time"], utc=True).tz_convert(tz_iana).strftime("%H:%M:%S.%f")[:-3]
    node = safe_str(t["target_node"], safe_str(t["source_node"], "Agent"))
    lat_ms = safe_int(t["perceived_latency_ms"])
    toks = safe_int(t["llm_total_tokens"])
    match_t = safe_str(t["match_type"], "TURN")
    evt = safe_str(t["event"], "")
    user_txt = safe_str(t["user_utterance"], f"[Event: {evt}]" if evt else "—")
    agent_txt = safe_str(t["agent_response"], "—")

    guard_badge = (
        '<span class="badge badge-red">GUARDRAIL TRIGGERED</span> '
        if bool(t.get("any_guardrail_triggered"))
        else ""
    )
    tool_list = list(t["tools"]) if t.get("tools") is not None else []
    tool_badge = (
        f'<span class="badge badge-cyan">{len(tool_list)} Tool(s)</span> '
        if tool_list
        else ""
    )

    st.markdown(
        f'<div class="tx-turn">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.4rem;">'
        f'<div><span class="badge badge-blue">T{safe_int(t["position"])}</span> '
        f'<strong>{esc(node)}</strong> '
        f'<span class="badge badge-neutral">{esc(match_t)}</span> '
        f"{guard_badge}{tool_badge}</div>"
        f'<div class="mono" style="color:var(--text-muted);font-size:0.74rem;">'
        f"{esc(req_ts)} {esc(tz_abbr)} &middot; {lat_ms:,} ms &middot; {toks:,} tokens</div>"
        f"</div>"
        f'<div class="tx-user"><strong>User:</strong> {esc(user_txt)}</div>'
        f'<div class="tx-agent"><strong>Agent:</strong> {esc(agent_txt)}</div>'
        f"</div>",
        unsafe_allow_html=True,
    )

    if tool_list or (t.get("session_parameters_json") and t["session_parameters_json"] != "{}"):
        with st.expander(f"Inspect Turn {safe_int(t['position'])} Tools & Session Parameters", expanded=False):
            if tool_list:
                st.markdown("**Tool Executions**")
                st.json([dict(x) for x in tool_list])
            raw_params = safe_str(t.get("session_parameters_json"), "{}")
            try:
                parsed_params = json.loads(raw_params)
            except Exception:
                parsed_params = {}
            if parsed_params:
                st.markdown("**Session Parameters (`updatedVariables`)**")
                st.json(parsed_params)
