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

"""Page 5: AI Conversation Scorecards — Plain-English LLM Quality Evaluation & Cost Calculator."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import plotly.express as px
import streamlit as st

from utils.auth import GEMINI_MODEL_ID, GEMINI_THINKING_LEVEL, can_manage_scorecards
from utils.bq_client import (
    SCORECARD_DAILY_BASELINE,
    SCORECARD_MAX_DAILY_SAMPLE_CAP,
    delete_scorecard,
    estimate_scorecard_cost,
    load_filter_options,
    load_scorecard_results_df,
    load_scorecards_df,
    resolve_active_timezone,
    run_scorecard_preview,
    save_scorecard,
    update_scorecard_status,
)
from utils.formatting import (
    esc,
    is_dark_mode,
    render_kpi_card,
    safe_float,
    safe_int,
    safe_str,
    section_header,
    style_plotly_fig,
)

dark = is_dark_mode()
_, tz_iana, tz_abbr = resolve_active_timezone()
is_editor = can_manage_scorecards()

st.markdown(
    section_header(
        "AI Conversation Scorecards",
        f"Author plain-English quality questions evaluated via BigQuery ML AI.GENERATE ({GEMINI_MODEL_ID} · {GEMINI_THINKING_LEVEL}) with deterministic FARM_FINGERPRINT sampling",
    ),
    unsafe_allow_html=True,
)

show_archived = st.session_state.get("show_archived_scorecards", False)
try:
    sc_df = load_scorecards_df(include_archived=show_archived)
except Exception as exc:
    st.warning("Unable to load AI Scorecards table from BigQuery yet.")
    st.caption(f"Diagnostic detail: {type(exc).__name__}")
    sc_df = None

if sc_df is not None and not sc_df.empty:
    active_mask = sc_df["status"].fillna("ACTIVE").str.upper() == "ACTIVE"
    active_count = int(active_mask.sum())
    total_scored = int(sc_df["scored_calls_count"].sum())
    est_daily = float(sc_df.loc[active_mask, "est_daily_cost_usd"].sum())
    actual_spend = float(sc_df["total_actual_cost_usd"].sum())
else:
    active_count = 0
    total_scored = 0
    est_daily = 0.0
    actual_spend = 0.0

k1, k2, k3, k4 = st.columns(4)
with k1:
    st.markdown(render_kpi_card("Active Scorecards", f"{active_count:,}", "Versioned definitions", "blue"), unsafe_allow_html=True)
with k2:
    st.markdown(render_kpi_card("Conversations Scored", f"{total_scored:,}", "Deterministic sample", "green"), unsafe_allow_html=True)
with k3:
    st.markdown(render_kpi_card("Est. Daily Cost", f"${est_daily:,.2f} / day", f"Baseline: {SCORECARD_DAILY_BASELINE:,}/day", "cyan"), unsafe_allow_html=True)
with k4:
    st.markdown(render_kpi_card("Measured Spend", f"${actual_spend:,.4f}", f"Model: {GEMINI_MODEL_ID}", "purple"), unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Create New Scorecard Builder + Live Cost Calculator
# ---------------------------------------------------------------------------
opts = load_filter_options()
today_local = datetime.now(ZoneInfo(tz_iana)).date()

with st.expander("Create New AI Scorecard", expanded=(active_count == 0)):
    r1 = st.columns([1.6, 1.0, 0.8])
    with r1[0]:
        sc_title = st.text_input("Scorecard Title", placeholder="e.g., Empathy & Politeness Check")
    with r1[1]:
        sc_type = st.selectbox(
            "Answer Type",
            options=["BOOLEAN", "CATEGORICAL", "SCALE_1_5", "NUMERIC"],
        )
    with r1[2]:
        sc_allow_na = st.checkbox("Allow N/A", value=True)

    sc_question = st.text_area(
        "Plain-English Evaluation Question",
        placeholder="e.g., Did the virtual agent acknowledge the customer's frustration and clearly resolve their request?",
        height=85,
    )

    if sc_type == "BOOLEAN":
        possible_answers = ["Yes", "No"]
    elif sc_type == "SCALE_1_5":
        possible_answers = ["1", "2", "3", "4", "5"]
    elif sc_type == "NUMERIC":
        possible_answers = []
    else:
        raw_opts = st.text_input("Allowed Categories (comma-separated)", value="poor, neutral, good")
        possible_answers = [x.strip() for x in raw_opts.split(",") if x.strip()]

    r2 = st.columns(5)
    with r2[0]:
        s_mode = st.selectbox("Sample Mode", ["COUNT_PER_DAY", "PERCENTAGE"])
    with r2[1]:
        if s_mode == "COUNT_PER_DAY":
            s_val = float(st.number_input("Conversations / Day", min_value=1, max_value=SCORECARD_MAX_DAILY_SAMPLE_CAP, value=100, step=25))
        else:
            s_val = float(st.number_input("Daily Sample %", min_value=0.1, max_value=100.0, value=1.0, step=0.5))
    with r2[2]:
        s_start = st.date_input("Start Date", value=today_local - timedelta(days=7))
    with r2[3]:
        s_end = st.date_input("End Date", value=today_local + timedelta(days=7))
    with r2[4]:
        s_sub = st.selectbox("Sub-Agent Scope", options=["All"] + opts["sub_agents"])

    cost = estimate_scorecard_cost(s_mode, s_val, s_start, s_end)
    st.markdown(
        f'<div class="table-card" style="border-left:4px solid var(--blue);">'
        f'<strong>Estimated Inference Cost:</strong> '
        f'<span class="mono">&#36;{cost["est_daily_cost_usd"]:,.4f}/day</span> '
        f'(&#36;{cost["est_window_cost_usd"]:,.2f} across {cost["num_days"]} day(s) &middot; '
        f'up to {cost["effective_daily_sample"]:,}/day) '
        f'<span class="badge badge-green">Deterministic FARM_FINGERPRINT(conversation_id)</span>'
        f"</div>",
        unsafe_allow_html=True,
    )

    b1, b2 = st.columns([1.2, 1.2])
    with b1:
        save_and_run = st.button("Save & Run 25-Conversation Preview", type="primary", disabled=not is_editor, use_container_width=True)
    with b2:
        save_only = st.button("Save Scorecard Only", disabled=not is_editor, use_container_width=True)

    if save_and_run or save_only:
        if not sc_title.strip() or not sc_question.strip():
            st.warning("Both Scorecard Title and Evaluation Question are required.")
        elif s_end < s_start:
            st.warning("End Date must be on or after Start Date.")
        else:
            try:
                created_id, created_ver = save_scorecard(
                    title=sc_title,
                    question=sc_question,
                    answer_type=sc_type,
                    possible_answers=possible_answers,
                    allow_na=sc_allow_na,
                    sample_mode=s_mode,
                    sample_value=s_val,
                    start_date_str=str(s_start),
                    end_date_str=str(s_end),
                    filter_platform="All",
                    filter_sub_agent=s_sub,
                    min_turns=1,
                )
                if save_and_run:
                    with st.spinner("Running BigQuery ML AI.GENERATE preview..."):
                        scored = run_scorecard_preview(created_id, created_ver, max_conversations=25)
                    st.success(f"Created scorecard `{created_id}` and evaluated {scored:,} conversations.")
                else:
                    st.success(f"Created scorecard `{created_id}`. Scheduled Dataform runs will evaluate it automatically.")
                st.rerun()
            except Exception as err:
                st.error(f"Could not save or run scorecard: {esc(type(err).__name__)}")

# ---------------------------------------------------------------------------
# Existing Scorecards & Evaluation Breakdown
# ---------------------------------------------------------------------------
hdr_c1, hdr_c2 = st.columns([4.5, 1.0], vertical_alignment="bottom")
with hdr_c1:
    st.markdown(section_header("Configured Scorecards", "Select a scorecard to inspect answer distributions, manage lifecycle, and view cited evidence"), unsafe_allow_html=True)
with hdr_c2:
    st.checkbox("Show Archived", key="show_archived_scorecards")

if sc_df is None or sc_df.empty:
    st.info("No AI Scorecards configured yet. Create your first scorecard above.")
    st.stop()

for _, row in sc_df.iterrows():
    sc_id = safe_str(row["scorecard_id"])
    ver = safe_int(row["version"], 1)
    title = safe_str(row["title"], sc_id)
    question = safe_str(row["question"])
    status = safe_str(row["status"], "ACTIVE").upper()
    scored_cnt = safe_int(row["scored_calls_count"])
    hdr = f"[{status}] {title} (v{ver}) — {scored_cnt:,} scored"

    with st.expander(hdr, expanded=(scored_cnt > 0 and status == "ACTIVE")):
        st.markdown(f"**Question:** {esc(question)}")
        act_c1, act_c2, act_c3, act_c4, _ = st.columns([1.4, 0.75, 0.75, 0.9, 3.7], gap="small")
        with act_c1:
            if st.button("Run 25-Row Preview", key=f"run_prev_{sc_id}_{ver}", type="primary", disabled=(not is_editor or status == "ARCHIVED"), use_container_width=True):
                try:
                    with st.spinner("Evaluating conversations with Gemini via BQML..."):
                        inserted = run_scorecard_preview(sc_id, ver, max_conversations=25)
                    st.success(f"Evaluated {inserted:,} additional conversations.")
                    st.rerun()
                except Exception as err:
                    st.error(f"Could not run scorecard preview ({esc(type(err).__name__)}). Check Cloud Run logs for details.")
        with act_c2:
            if status == "ACTIVE":
                if st.button("Pause", key=f"pause_{sc_id}_{ver}", disabled=not is_editor, use_container_width=True):
                    try:
                        update_scorecard_status(sc_id, ver, "PAUSED")
                        st.rerun()
                    except Exception as err:
                        st.error(f"Could not pause scorecard ({esc(type(err).__name__)}).")
            elif status == "PAUSED":
                if st.button("Resume", key=f"resume_{sc_id}_{ver}", disabled=not is_editor, use_container_width=True):
                    try:
                        update_scorecard_status(sc_id, ver, "ACTIVE")
                        st.rerun()
                    except Exception as err:
                        st.error(f"Could not resume scorecard ({esc(type(err).__name__)}).")
        with act_c3:
            if status != "ARCHIVED":
                if st.button("Archive", key=f"archive_{sc_id}_{ver}", disabled=not is_editor, use_container_width=True):
                    try:
                        update_scorecard_status(sc_id, ver, "ARCHIVED")
                        st.rerun()
                    except Exception as err:
                        st.error(f"Could not archive scorecard ({esc(type(err).__name__)}).")
            else:
                if st.button("Restore", key=f"restore_{sc_id}_{ver}", disabled=not is_editor, use_container_width=True):
                    try:
                        update_scorecard_status(sc_id, ver, "ACTIVE")
                        st.rerun()
                    except Exception as err:
                        st.error(f"Could not restore scorecard ({esc(type(err).__name__)}).")
        with act_c4:
            confirm_key = f"confirm_del_{sc_id}_{ver}"
            if st.session_state.get(confirm_key, False):
                if st.button("Confirm Delete", key=f"do_del_{sc_id}_{ver}", type="primary", disabled=not is_editor, use_container_width=True):
                    try:
                        delete_scorecard(sc_id, ver)
                        st.session_state.pop(confirm_key, None)
                        st.rerun()
                    except Exception as err:
                        st.error(f"Could not delete scorecard ({esc(type(err).__name__)}).")
            else:
                if st.button("Delete", key=f"ask_del_{sc_id}_{ver}", disabled=not is_editor, use_container_width=True):
                    st.session_state[confirm_key] = True
                    st.rerun()

        res_df = load_scorecard_results_df(sc_id, ver)
        if res_df.empty:
            st.caption("No scored conversations yet. Click 'Run 25-Row Preview' or wait for the hourly Dataform workflow.")
            continue

        dist = res_df["answer_value"].fillna("N/A").value_counts().reset_index()
        dist.columns = ["answer_value", "count"]
        fig = px.bar(dist, x="answer_value", y="count", color="answer_value")
        fig.update_layout(showlegend=False)
        style_plotly_fig(fig, dark, height=260)
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

        rows_html = []
        for _, rr in res_df.head(20).iterrows():
            rows_html.append(
                "<tr>"
                f'<td class="mono col-wrap" style="width:24%;">{esc(rr["conversation_id"])}</td>'
                f'<td class="mono col-nowrap" style="width:11%;">{esc(rr["call_date"])}</td>'
                f'<td class="col-nowrap" style="width:11%;"><span class="badge badge-blue">{esc(rr["answer_value"])}</span></td>'
                f'<td class="mono col-nowrap" style="width:6%;">T{safe_int(rr["cited_turn"], 1)}</td>'
                f'<td class="col-wrap" style="width:48%;">{esc(rr["reasoning"] or "—")}</td>'
                "</tr>"
            )
        st.markdown(
            '<div class="table-card" style="padding:0.5rem 0.75rem;"><table class="data-table" style="table-layout:fixed;">'
            "<thead><tr>"
            '<th style="width:24%;">Conversation ID</th>'
            '<th style="width:11%;">Date</th>'
            '<th style="width:11%;">Answer</th>'
            '<th style="width:6%;">Turn</th>'
            '<th style="width:48%;">Reasoning</th>'
            "</tr></thead>"
            f"<tbody>{''.join(rows_html)}</tbody></table></div>",
            unsafe_allow_html=True,
        )
