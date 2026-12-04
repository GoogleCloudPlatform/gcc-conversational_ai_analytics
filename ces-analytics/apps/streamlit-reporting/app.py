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

"""CES / CXAS Analytics Suite — White-Label 6-Page Streamlit Entrypoint."""

import logging
from pathlib import Path

import streamlit as st

from utils.auth import APP_TITLE

_ICON_PATH = Path(__file__).resolve().parent / "assets" / "default_logo.svg"
st.set_page_config(
    page_title=APP_TITLE,
    page_icon=str(_ICON_PATH) if _ICON_PATH.exists() else None,
    layout="wide",
    initial_sidebar_state="collapsed",
)

logging.basicConfig(level=logging.INFO)

from utils.filters import render_header_and_filters  # noqa: E402
from utils.formatting import init_theme, inject_design_system_css, is_dark_mode  # noqa: E402

PAGES = [
    st.Page(
        "pages/1_Executive_Summary.py",
        title="Executive Summary",
        url_path="executive-summary",
        default=True,
    ),
    st.Page(
        "pages/2_Agent_Tool_Telemetry.py",
        title="Agent & Tool Telemetry",
        url_path="agent-tool-telemetry",
    ),
    st.Page(
        "pages/3_Conversation_Sampling.py",
        title="Conversation Sampling",
        url_path="conversation-sampling",
    ),
    st.Page(
        "pages/4_Transcript_Explorer.py",
        title="Transcript Explorer",
        url_path="transcript-explorer",
    ),
    st.Page(
        "pages/5_Scorecards.py",
        title="AI Scorecards",
        url_path="scorecards",
    ),
    st.Page(
        "pages/6_Chat_with_Data.py",
        title="Chat with Data",
        url_path="chat-with-data",
    ),
]

pg = st.navigation(PAGES, position="hidden")

init_theme()
inject_design_system_css(is_dark_mode())

active_url = getattr(pg, "url_path", "")
render_header_and_filters(
    show_global_filters=(active_url not in ("transcript-explorer", "scorecards", "chat-with-data"))
)

with st.container(horizontal=True, gap="small", key="top_pill_nav"):
    for page_obj in PAGES:
        is_current = (
            page_obj == pg
            or getattr(page_obj, "url_path", None) == active_url
        )
        pill_label = f"**{page_obj.title}**" if is_current else page_obj.title
        st.page_link(page_obj, label=pill_label)

pg.run()
