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

"""White-label header, Light/Dark toggle, and batched Global Filter Bar."""

import base64
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict
from zoneinfo import ZoneInfo

import streamlit as st

from utils.auth import (
    APP_TITLE,
    AUTH_MODE,
    ENABLE_DFCX_HYBRID,
    IAP_SIGN_OUT_PATH,
    LOGO_URL,
    PROJECT_ID,
    enforce_authentication,
)
from utils.bq_client import (
    TIMEZONE_MAP,
    load_filter_options,
    resolve_active_timezone,
)
from utils.formatting import esc, is_dark_mode, toggle_theme


def _build_logo_html() -> str:
    """Return escaped brand logo img tag (custom HTTPS LOGO_URL or bundled SVG)."""
    if LOGO_URL:
        return f'<img src="{esc(LOGO_URL)}" class="brand-logo-img" alt="Logo" />'
    svg_path = Path(__file__).resolve().parent.parent / "assets" / "default_logo.svg"
    if svg_path.exists():
        b64 = base64.b64encode(svg_path.read_bytes()).decode("ascii")
        return f'<img src="data:image/svg+xml;base64,{b64}" class="brand-logo-img" alt="Logo" />'
    return ""


def get_applied_filters() -> Dict[str, Any]:
    """Return active global filters, initializing sensible 7-day defaults on first load."""
    _, tz_iana, tz_abbr = resolve_active_timezone()
    today_local = datetime.now(ZoneInfo(tz_iana)).date()
    if "applied_filters" not in st.session_state:
        st.session_state.applied_filters = {
            "start_date": today_local - timedelta(days=7),
            "end_date": today_local,
            "tz_iana": tz_iana,
            "tz_abbr": tz_abbr,
            "conversation_types": [],
            "channels": [],
            "agents": [],
            "sub_agents": [],
            "outcomes": [],
            "conversation_id": "",
        }
    return st.session_state.applied_filters


def render_header_and_filters(show_global_filters: bool = True) -> Dict[str, Any]:
    """Render authenticated white-label header and optional Global Filter Bar."""
    logo_html = _build_logo_html()
    user_email = enforce_authentication(logo_html=logo_html)
    dark = is_dark_mode()

    top_l, top_r = st.columns([5.5, 2.5], vertical_alignment="center")
    with top_l:
        mode_badge = (
            '<span class="badge badge-purple" style="margin-left:0.5rem;">HYBRID CES + DFCX</span>'
            if ENABLE_DFCX_HYBRID
            else '<span class="badge badge-blue" style="margin-left:0.5rem;">CES / CXAS</span>'
        )
        st.markdown(
            f"""
            <div class="brand">
                <span class="brand-logos">{logo_html}</span>
                <span class="brand-name">{esc(APP_TITLE)}</span>
                {mode_badge}
                <span class="brand-subtitle mono">{esc(PROJECT_ID)}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with top_r:
        r1, r2 = st.columns([2.2, 1.0], vertical_alignment="center")
        with r1:
            signout_html = (
                f' &middot; <a href="{IAP_SIGN_OUT_PATH}" style="color:var(--blue);text-decoration:none;font-weight:600;">Sign out</a>'
                if AUTH_MODE == "iap"
                else ""
            )
            st.markdown(
                f'<div style="text-align:right;font-size:0.78rem;color:var(--text-muted);">'
                f'<span class="mono">{esc(user_email)}</span>{signout_html}'
                f"</div>",
                unsafe_allow_html=True,
            )
        with r2:
            toggle_lbl = "Light Mode" if dark else "Dark Mode"
            st.button(toggle_lbl, on_click=toggle_theme, use_container_width=True, key="theme_btn")

    filters = get_applied_filters()
    if not show_global_filters:
        return filters

    opts = load_filter_options()
    tz_label, _, _ = resolve_active_timezone()

    with st.expander("Global Filters & Time Window", expanded=False):
        with st.form("global_filters_form", clear_on_submit=False):
            c1, c2, c3, c4 = st.columns([1.1, 1.1, 1.1, 1.3])
            with c1:
                start_val = st.date_input("Start Date", value=filters["start_date"])
            with c2:
                end_val = st.date_input("End Date", value=filters["end_date"])
            with c3:
                tz_val = st.selectbox(
                    "Display Timezone",
                    options=list(TIMEZONE_MAP.keys()),
                    index=list(TIMEZONE_MAP.keys()).index(tz_label),
                )
            with c4:
                conv_id_val = st.text_input(
                    "Conversation / Session ID",
                    value=filters.get("conversation_id", ""),
                    placeholder="Optional exact ID lookup",
                )

            f1, f2, f3, f4, f5 = st.columns(5)
            with f1:
                sel_types = st.multiselect(
                    "Topology",
                    options=opts["conversation_types"],
                    default=[x for x in filters["conversation_types"] if x in opts["conversation_types"]],
                )
            with f2:
                sel_channels = st.multiselect(
                    "Channel",
                    options=opts["channels"],
                    default=[x for x in filters["channels"] if x in opts["channels"]],
                )
            with f3:
                sel_agents = st.multiselect(
                    "Agent / App ID",
                    options=opts["agents"],
                    default=[x for x in filters["agents"] if x in opts["agents"]],
                )
            with f4:
                sel_sub_agents = st.multiselect(
                    "Final Sub-Agent",
                    options=opts["sub_agents"],
                    default=[x for x in filters["sub_agents"] if x in opts["sub_agents"]],
                )
            with f5:
                sel_outcomes = st.multiselect(
                    "Outcome",
                    options=opts["outcomes"],
                    default=[x for x in filters["outcomes"] if x in opts["outcomes"]],
                )

            submitted = st.form_submit_button("Apply Filters", type="primary")
            if submitted:
                if end_val < start_val:
                    st.warning("End Date must be on or after Start Date.")
                else:
                    st.session_state.selected_timezone = tz_val
                    new_iana, new_abbr = TIMEZONE_MAP[tz_val]
                    st.session_state.applied_filters = {
                        "start_date": start_val,
                        "end_date": end_val,
                        "tz_iana": new_iana,
                        "tz_abbr": new_abbr,
                        "conversation_types": sel_types,
                        "channels": sel_channels,
                        "agents": sel_agents,
                        "sub_agents": sel_sub_agents,
                        "outcomes": sel_outcomes,
                        "conversation_id": conv_id_val.strip(),
                    }
                    st.rerun()

    return st.session_state.applied_filters
