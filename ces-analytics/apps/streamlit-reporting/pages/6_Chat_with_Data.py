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

"""Page 6: Chat with Data — Conversational Analytics over CES/CXAS BigQuery Tables.

Powered by Google Cloud Gemini Data Analytics API as primary engine with
automatic fallback to Vertex AI Gemini Text-to-SQL (read-only validated +
BigQuery dry-run byte cap) + interactive Plotly visualization rendering.
"""

from typing import Any, Dict, Optional

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.auth import (
    DATASET_ID,
    ENABLE_GEMINI_DATA_ANALYTICS,
    GEMINI_MODEL_ID,
    GEMINI_THINKING_LEVEL,
    PROJECT_ID,
)
from utils.chat_engine import ChatTurnResult, ask_conversational_analytics
from utils.formatting import esc, is_dark_mode, section_header, style_plotly_fig

dark = is_dark_mode()

STARTER_PROMPTS = [
    "What is the overall containment rate and escalation rate over the last 7 days by channel?",
    "Which sub-agents have the highest average perceived latency and escalation rate?",
    "Show the top 10 tools by call volume along with their P95 latency and error rate.",
    "Break down daily conversation volume and guardrail triggers over the past week.",
]


def _render_chart_from_spec(
    df: pd.DataFrame,
    spec: Optional[Dict[str, Any]],
    is_dark: bool,
) -> None:
    """Render an interactive Plotly chart from a structured chart_spec or auto-detect."""
    if df is None or df.empty or len(df) < 2 or len(df.columns) < 2:
        return
    chart_type = (spec or {}).get("type", "").lower() if isinstance(spec, dict) else ""
    x_col = (spec or {}).get("x") if isinstance(spec, dict) else None
    y_col = (spec or {}).get("y") if isinstance(spec, dict) else None

    if chart_type == "none":
        return

    if not x_col or x_col not in df.columns:
        x_col = df.columns[0]
    if not y_col or y_col not in df.columns:
        num_cols = [c for c in df.columns if c != x_col and pd.api.types.is_numeric_dtype(df[c])]
        if not num_cols:
            return
        y_col = num_cols[0]

    if chart_type == "line":
        fig = px.line(df, x=x_col, y=y_col, markers=True)
    elif chart_type == "pie":
        fig = px.pie(df, names=x_col, values=y_col, hole=0.5)
    else:
        fig = px.bar(df.head(25), x=x_col, y=y_col, color_discrete_sequence=["#1a73e8"])

    style_plotly_fig(fig, is_dark, height=300)
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})


st.markdown(
    section_header(
        "Chat with Data",
        f"Ask natural-language questions against {PROJECT_ID}.{DATASET_ID} — "
        f"Gemini Data Analytics API primary with automatic Vertex AI {GEMINI_MODEL_ID} Text-to-SQL fallback",
    ),
    unsafe_allow_html=True,
)

engine_badge = (
    '<span class="badge badge-blue">PRIMARY: GEMINI DATA ANALYTICS API</span> '
    f'<span class="badge badge-purple">FALLBACK: VERTEX AI {esc(GEMINI_MODEL_ID.upper())} ({esc(GEMINI_THINKING_LEVEL)})</span>'
    if ENABLE_GEMINI_DATA_ANALYTICS
    else f'<span class="badge badge-purple">ACTIVE ENGINE: VERTEX AI {esc(GEMINI_MODEL_ID.upper())} ({esc(GEMINI_THINKING_LEVEL)})</span>'
)

top_l, top_r = st.columns([4.2, 1.0], vertical_alignment="center")
with top_l:
    st.markdown(engine_badge, unsafe_allow_html=True)
with top_r:
    if st.button("Clear Conversation", use_container_width=True):
        st.session_state["chat_history"] = []
        st.session_state.pop("pending_chat_prompt", None)
        st.rerun()

if "chat_history" not in st.session_state:
    st.session_state["chat_history"] = []

# Starter prompt buttons when chat is empty
if not st.session_state["chat_history"]:
    st.markdown(
        '<div class="table-card" style="margin-top:0.5rem;">'
        '<div class="chart-title">Suggested Analytics Questions</div>'
        '<div class="chart-subtitle">Click a starter prompt or type your own question below</div>'
        "</div>",
        unsafe_allow_html=True,
    )
    scols = st.columns(2)
    for idx, prompt_text in enumerate(STARTER_PROMPTS):
        with scols[idx % 2]:
            if st.button(prompt_text, key=f"starter_{idx}", use_container_width=True):
                st.session_state["pending_chat_prompt"] = prompt_text
                st.rerun()

# Render existing conversation history
for msg_idx, msg in enumerate(st.session_state["chat_history"]):
    role = msg.get("role", "user")
    with st.chat_message(role):
        if role == "user":
            st.markdown(msg.get("content", ""))
        else:
            result: ChatTurnResult = msg["result"]
            st.markdown(
                f'<span class="badge badge-neutral">{esc(result.engine_used)}</span>',
                unsafe_allow_html=True,
            )
            if result.fallback_notice:
                st.caption(result.fallback_notice)
            if result.thoughts:
                with st.expander("Reasoning & Query Plan", expanded=False):
                    for t_line in result.thoughts:
                        st.markdown(f"- {t_line}")
            st.markdown(result.answer_markdown)
            if result.error:
                st.error(f"Safety / execution note: {result.error}")
            if result.dataframe is not None and not result.dataframe.empty:
                _render_chart_from_spec(result.dataframe, result.chart_spec, dark)
                st.dataframe(result.dataframe, use_container_width=True, hide_index=True)
            if result.sql_query:
                with st.expander("Generated BigQuery SQL", expanded=False):
                    st.code(result.sql_query, language="sql")
            if result.suggestions and msg_idx == len(st.session_state["chat_history"]) - 1:
                st.caption("Suggested follow-ups:")
                s_cols = st.columns(min(len(result.suggestions), 3))
                for s_i, sug in enumerate(result.suggestions[:3]):
                    with s_cols[s_i]:
                        if st.button(sug, key=f"sug_{msg_idx}_{s_i}", use_container_width=True):
                            st.session_state["pending_chat_prompt"] = sug
                            st.rerun()

# Handle new input (either typed or clicked starter/suggestion)
user_prompt = st.chat_input("Ask a question about your CES/CXAS conversations, latency, tools, or outcomes...")
if not user_prompt and st.session_state.get("pending_chat_prompt"):
    user_prompt = st.session_state.pop("pending_chat_prompt")

if user_prompt:
    plain_history = [
        {"role": m["role"], "content": m["content"]}
        for m in st.session_state["chat_history"]
    ]
    st.session_state["chat_history"].append({"role": "user", "content": user_prompt})
    with st.chat_message("user"):
        st.markdown(user_prompt)

    with st.chat_message("assistant"):
        with st.spinner("Analyzing BigQuery telemetry..."):
            turn_res = ask_conversational_analytics(user_prompt, plain_history)

    st.session_state["chat_history"].append(
        {
            "role": "assistant",
            "content": turn_res.answer_markdown,
            "result": turn_res,
        }
    )
    st.rerun()
