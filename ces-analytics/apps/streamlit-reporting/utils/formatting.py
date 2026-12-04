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

"""Brand-neutral Google Cloud enterprise design system, KPI cards, and Plotly themes.

Follows DM Sans (prose) + JetBrains Mono (metrics/IDs) typography, full
Light/Dark mode reactivity, HTML output escaping, and strictly zero emojis.
"""

import html
import math
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import pandas as pd
import plotly.graph_objects as go
import streamlit as st


def init_theme() -> None:
    if "theme" not in st.session_state:
        st.session_state.theme = "light"


def toggle_theme() -> None:
    st.session_state.theme = (
        "dark" if st.session_state.get("theme", "light") == "light" else "light"
    )


def is_dark_mode() -> bool:
    init_theme()
    return st.session_state.theme == "dark"


def esc(val: Any) -> str:
    """Safely HTML-escape any value before embedding inside HTML fragments."""
    return html.escape(str(val if val is not None else ""))


def safe_str(val: Any, fallback: str = "—") -> str:
    if val is None:
        return fallback
    if isinstance(val, float) and math.isnan(val):
        return fallback
    try:
        if pd.isna(val):
            return fallback
    except Exception:
        pass
    s = str(val).strip()
    return s if s and s.lower() not in ("nan", "none", "nat") else fallback


def safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or pd.isna(val):
            return default
        return int(round(float(val)))
    except Exception:
        return default


def safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or pd.isna(val):
            return default
        return float(val)
    except Exception:
        return default


def format_duration(seconds: Any) -> str:
    sec = safe_float(seconds, 0.0)
    if sec <= 0:
        return "0s"
    if sec < 60:
        return f"{sec:.1f}s"
    mins = int(sec // 60)
    rem = int(round(sec % 60))
    return f"{mins}m {rem:02d}s"


def inject_design_system_css(is_dark: bool) -> None:
    """Inject full Light/Dark mode design system CSS and horizontal top pill nav."""
    bg = "#09090b" if is_dark else "#ffffff"
    bg_subtle = "#111115" if is_dark else "#f8fafc"
    card = "#111115" if is_dark else "#ffffff"
    card_hover = "#18181d" if is_dark else "#f1f5f9"
    border = "#27272a" if is_dark else "#e2e8f0"
    border_subtle = "#1c1c21" if is_dark else "#f1f5f9"
    text = "#fafafa" if is_dark else "#0f172a"
    text_muted = "#a1a1aa" if is_dark else "#475569"
    text_dim = "#71717a" if is_dark else "#94a3b8"
    blue = "#3b82f6" if is_dark else "#1a73e8"
    blue_muted = "rgba(59,130,246,0.14)" if is_dark else "rgba(26,115,232,0.09)"
    green = "#22c55e" if is_dark else "#16a34a"
    green_muted = "rgba(34,197,94,0.14)" if is_dark else "rgba(22,163,74,0.09)"
    red = "#ef4444" if is_dark else "#dc2626"
    red_muted = "rgba(239,68,68,0.14)" if is_dark else "rgba(220,38,38,0.09)"
    amber = "#f59e0b" if is_dark else "#d97706"
    amber_muted = "rgba(245,158,11,0.14)" if is_dark else "rgba(217,119,6,0.09)"
    purple = "#8b5cf6" if is_dark else "#7c3aed"
    purple_muted = "rgba(139,92,246,0.14)" if is_dark else "rgba(124,58,237,0.09)"
    cyan = "#06b6d4" if is_dark else "#0891b2"
    cyan_muted = "rgba(6,182,212,0.14)" if is_dark else "rgba(8,145,178,0.09)"
    shadow = "none" if is_dark else "0 1px 3px rgba(15,23,42,0.05), 0 1px 2px rgba(15,23,42,0.03)"
    color_scheme = "dark" if is_dark else "light"

    css = f"""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');

    :root {{
        --bg: {bg};
        --bg-subtle: {bg_subtle};
        --card: {card};
        --card-hover: {card_hover};
        --border: {border};
        --border-subtle: {border_subtle};
        --text: {text};
        --text-muted: {text_muted};
        --text-dim: {text_dim};
        --accent: {blue};
        --blue: {blue};
        --blue-muted: {blue_muted};
        --green: {green};
        --green-muted: {green_muted};
        --red: {red};
        --red-muted: {red_muted};
        --amber: {amber};
        --amber-muted: {amber_muted};
        --purple: {purple};
        --purple-muted: {purple_muted};
        --cyan: {cyan};
        --cyan-muted: {cyan_muted};
        --shadow: {shadow};
        --radius: 10px;
        color-scheme: {color_scheme};
    }}

    header[data-testid="stHeader"], #MainMenu, footer, [data-testid="stToolbar"],
    [data-testid="stDecoration"], [data-testid="stStatusWidget"], .stDeployButton,
    div[data-testid="stSidebarCollapsedControl"] {{
        display: none !important;
    }}

    html, body, [data-testid="stAppViewContainer"], [data-testid="stApp"],
    .main, .block-container, section[data-testid="stMain"] {{
        background-color: var(--bg) !important;
        color: var(--text) !important;
        font-family: 'DM Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
    }}

    .block-container,
    div[data-testid="stMainBlockContainer"] {{
        max-width: 1440px !important;
        padding: 1.5rem 2rem 3rem !important;
        margin-left: auto !important;
        margin-right: auto !important;
    }}

    /* Native Streamlit Containers (Chart & Panel Cards) */
    div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: var(--card) !important;
        border: 1px solid var(--border) !important;
        border-radius: var(--radius) !important;
        box-shadow: var(--shadow) !important;
    }}

    /* Expanders (Light & Dark Mode Reactive) */
    details[data-testid="stExpander"],
    div[data-testid="stExpander"] {{
        background-color: var(--bg-subtle) !important;
        border: 1px solid var(--border) !important;
        border-radius: var(--radius) !important;
        color: var(--text) !important;
        box-shadow: var(--shadow) !important;
    }}
    details[data-testid="stExpander"] > summary,
    div[data-testid="stExpander"] summary {{
        background-color: var(--bg-subtle) !important;
        color: var(--text) !important;
        border-radius: var(--radius) !important;
        padding: 0.65rem 1rem !important;
        font-weight: 600 !important;
    }}
    details[data-testid="stExpander"] > summary:hover,
    div[data-testid="stExpander"] summary:hover {{
        background-color: var(--card-hover) !important;
    }}
    details[data-testid="stExpander"] > summary p,
    details[data-testid="stExpander"] > summary span,
    details[data-testid="stExpander"] > summary svg {{
        color: var(--text) !important;
        fill: var(--text) !important;
    }}
    details[data-testid="stExpander"] > div[role="region"],
    div[data-testid="stExpanderDetails"] {{
        background-color: var(--card) !important;
        color: var(--text) !important;
        border-top: 1px solid var(--border) !important;
        border-bottom-left-radius: var(--radius) !important;
        border-bottom-right-radius: var(--radius) !important;
    }}

    /* Widget Labels, Captions, Checkboxes, Sliders */
    [data-testid="stWidgetLabel"],
    [data-testid="stWidgetLabel"] p,
    [data-testid="stWidgetLabel"] span,
    [data-testid="stWidgetLabel"] label {{
        color: var(--text-muted) !important;
        font-weight: 600 !important;
        font-size: 0.78rem !important;
    }}
    div[data-testid="stCheckbox"] label p,
    div[data-testid="stCheckbox"] label span,
    div[data-testid="stCaptionContainer"],
    div[data-testid="stCaptionContainer"] p {{
        color: var(--text-muted) !important;
    }}

    /* All Input Fields: Selectbox, MultiSelect, DateInput, TextInput, TextArea, NumberInput */
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
    div[data-testid="stMultiSelect"] div[data-baseweb="select"] > div,
    div[data-testid="stDateInputField"],
    div[data-testid="stTextInputRootElement"],
    div[data-testid="stNumberInputContainer"],
    div[data-testid="stTextArea"] textarea,
    div[data-baseweb="select"] > div,
    div[data-baseweb="input"],
    div[data-baseweb="base-input"],
    div[data-baseweb="textarea"] {{
        background-color: var(--bg-subtle) !important;
        border: 1px solid var(--border) !important;
        color: var(--text) !important;
        border-radius: 8px !important;
        box-shadow: none !important;
    }}
    div[data-testid="stTextInputRootElement"] > div,
    div[data-testid="stTextInputRootElement"] div[data-baseweb="base-input"],
    div[data-testid="stNumberInputContainer"] div[data-baseweb="base-input"] {{
        background-color: transparent !important;
        border: none !important;
    }}
    div[data-testid="stSelectbox"] input,
    div[data-testid="stMultiSelect"] input,
    div[data-testid="stTextInput"] input,
    div[data-testid="stNumberInput"] input,
    div[data-testid="stTextArea"] textarea,
    div[data-testid="stDateInputField"] input,
    div[data-testid="stDateInputField"] span,
    div[data-baseweb="select"] span,
    div[data-baseweb="input"] input {{
        color: var(--text) !important;
        -webkit-text-fill-color: var(--text) !important;
        caret-color: var(--text) !important;
        background-color: transparent !important;
    }}
    div[data-testid="stSelectbox"] input::placeholder,
    div[data-testid="stMultiSelect"] input::placeholder,
    div[data-testid="stTextInput"] input::placeholder,
    div[data-testid="stTextArea"] textarea::placeholder {{
        color: var(--text-dim) !important;
        -webkit-text-fill-color: var(--text-dim) !important;
    }}
    div[data-baseweb="select"] svg,
    div[data-testid="stDateInputField"] svg,
    div[data-testid="stNumberInputContainer"] button,
    div[data-testid="stNumberInputContainer"] svg {{
        fill: var(--text-muted) !important;
        color: var(--text-muted) !important;
        background-color: transparent !important;
    }}

    /* Dropdown Popovers & Calendar */
    div[data-baseweb="popover"],
    div[data-baseweb="popover"] > div,
    div[data-baseweb="menu"],
    ul[data-baseweb="menu"],
    div[role="listbox"],
    ul[role="listbox"],
    div[data-baseweb="calendar"] {{
        background-color: var(--card) !important;
        border: 1px solid var(--border) !important;
        color: var(--text) !important;
    }}
    li[role="option"],
    div[role="option"] {{
        background-color: var(--card) !important;
        color: var(--text) !important;
    }}
    li[role="option"]:hover,
    div[role="option"]:hover,
    li[role="option"][aria-selected="true"],
    div[role="option"][aria-selected="true"] {{
        background-color: var(--card-hover) !important;
        color: var(--text) !important;
    }}

    /* Secondary Buttons (Theme Toggle, Starter Prompts, Clear Chat, etc.) */
    .stButton > button,
    div[data-testid="stButton"] > button,
    div[data-testid="stDownloadButton"] > button {{
        background-color: var(--bg-subtle) !important;
        color: var(--text) !important;
        border: 1px solid var(--border) !important;
        border-radius: 8px !important;
        font-weight: 600 !important;
        transition: all 0.15s ease-in-out !important;
    }}
    .stButton > button:hover,
    div[data-testid="stButton"] > button:hover,
    div[data-testid="stDownloadButton"] > button:hover {{
        background-color: var(--card-hover) !important;
        border-color: var(--blue) !important;
        color: var(--text) !important;
    }}
    .stButton > button p,
    .stButton > button span,
    div[data-testid="stButton"] > button p,
    div[data-testid="stButton"] > button span,
    div[data-testid="stDownloadButton"] > button p,
    div[data-testid="stDownloadButton"] > button span {{
        color: var(--text) !important;
    }}

    /* Primary Buttons (Google Cloud Blue instead of Streamlit default red) */
    div[data-testid="stFormSubmitButton"] > button,
    div[data-testid="stButton"] > button[kind="primary"],
    div[data-testid="stDownloadButton"] > button[kind="primary"] {{
        background: linear-gradient(135deg, #1a73e8 0%, #1557b0 100%) !important;
        color: #ffffff !important;
        border: 1px solid #1557b0 !important;
        border-radius: 8px !important;
        font-weight: 700 !important;
        box-shadow: 0 2px 6px rgba(26, 115, 232, 0.25) !important;
    }}
    div[data-testid="stFormSubmitButton"] > button:hover,
    div[data-testid="stButton"] > button[kind="primary"]:hover,
    div[data-testid="stDownloadButton"] > button[kind="primary"]:hover {{
        background: linear-gradient(135deg, #1557b0 0%, #174ea6 100%) !important;
        border-color: #3b82f6 !important;
    }}
    div[data-testid="stFormSubmitButton"] > button p,
    div[data-testid="stFormSubmitButton"] > button span,
    div[data-testid="stButton"] > button[kind="primary"] p,
    div[data-testid="stButton"] > button[kind="primary"] span,
    div[data-testid="stDownloadButton"] > button[kind="primary"] p,
    div[data-testid="stDownloadButton"] > button[kind="primary"] span {{
        color: #ffffff !important;
    }}

    /* Alerts / Info Banners */
    div[data-testid="stAlert"] > div {{
        background-color: var(--blue-muted) !important;
        border: 1px solid var(--border) !important;
        border-radius: var(--radius) !important;
        color: var(--text) !important;
    }}
    div[data-testid="stAlert"] p,
    div[data-testid="stAlert"] span {{
        color: var(--text) !important;
    }}

    /* Chat Input & Bottom Dock (Chat with Data Page) */
    div[data-testid="stBottom"] {{
        background-color: var(--bg) !important;
        border-top: 1px solid var(--border) !important;
    }}
    div[data-testid="stBottom"] > div {{
        background-color: transparent !important;
        border-top: none !important;
    }}
    div[data-testid="stBottomBlockContainer"] {{
        max-width: 1440px !important;
        width: 100% !important;
        padding: 0.85rem 2rem 1.25rem !important;
        margin-left: auto !important;
        margin-right: auto !important;
        background-color: transparent !important;
        border-top: none !important;
    }}
    div[data-testid="stChatInput"] {{
        background-color: var(--card) !important;
        border: 1.5px solid var(--border) !important;
        border-radius: 14px !important;
        box-shadow: 0 2px 10px rgba(15, 23, 42, 0.06) !important;
        padding: 0.2rem 0.35rem !important;
        transition: border-color 0.15s ease, box-shadow 0.15s ease !important;
    }}
    div[data-testid="stChatInput"]:focus-within {{
        border-color: var(--blue) !important;
        box-shadow: 0 0 0 3px var(--blue-muted), 0 2px 10px rgba(15, 23, 42, 0.06) !important;
    }}
    div[data-testid="stChatInput"] > div {{
        background-color: transparent !important;
        border: none !important;
        box-shadow: none !important;
    }}
    div[data-testid="stChatInput"] textarea {{
        color: var(--text) !important;
        -webkit-text-fill-color: var(--text) !important;
        background-color: transparent !important;
        font-size: 0.9rem !important;
    }}
    div[data-testid="stChatInput"] textarea::placeholder {{
        color: var(--text-dim) !important;
        -webkit-text-fill-color: var(--text-dim) !important;
    }}
    button[data-testid="stChatInputSubmitButton"] {{
        background: linear-gradient(135deg, #1a73e8 0%, #1557b0 100%) !important;
        color: #ffffff !important;
        border: none !important;
        border-radius: 10px !important;
        transition: opacity 0.15s ease !important;
    }}
    button[data-testid="stChatInputSubmitButton"]:disabled {{
        background: var(--bg-subtle) !important;
        color: var(--text-dim) !important;
        border: 1px solid var(--border) !important;
    }}
    button[data-testid="stChatInputSubmitButton"] svg {{
        fill: currentColor !important;
        color: currentColor !important;
    }}
    div[data-testid="stChatMessage"] {{
        background-color: var(--bg-subtle) !important;
        border: 1px solid var(--border) !important;
        border-radius: var(--radius) !important;
        color: var(--text) !important;
    }}

    /* Brand Header */
    .brand {{
        display: flex;
        align-items: center;
        gap: 0.75rem;
    }}
    .brand-logos {{
        display: inline-flex;
        align-items: center;
        gap: 0.5rem;
    }}
    .brand-logo-img {{
        width: 32px;
        height: 32px;
        object-fit: contain;
        border-radius: 6px;
    }}
    .brand-name {{
        font-size: 1.25rem;
        font-weight: 700;
        color: var(--text);
        letter-spacing: -0.02em;
    }}
    .brand-subtitle {{
        font-size: 0.78rem;
        color: var(--text-muted);
        margin-left: 0.25rem;
    }}

    /* Top Pill Navigation */
    .st-key-top_pill_nav {{
        background: var(--bg-subtle) !important;
        border: 1px solid var(--border) !important;
        border-radius: 10px !important;
        padding: 4px !important;
        gap: 4px !important;
        margin-top: 0.35rem !important;
        margin-bottom: 1rem !important;
        box-shadow: var(--shadow) !important;
        position: relative !important;
        z-index: 30 !important;
    }}
    .st-key-top_pill_nav div[data-testid="stPageLink"] {{
        width: auto !important;
    }}
    .st-key-top_pill_nav a[data-testid="stPageLink-NavLink"] {{
        background: transparent !important;
        color: var(--text-muted) !important;
        border: 1px solid transparent !important;
        border-radius: 7px !important;
        padding: 0.42rem 0.85rem !important;
        margin: 0 !important;
        transition: all 0.15s ease-in-out !important;
        text-decoration: none !important;
    }}
    .st-key-top_pill_nav a[data-testid="stPageLink-NavLink"] p,
    .st-key-top_pill_nav a[data-testid="stPageLink-NavLink"] span {{
        color: var(--text-muted) !important;
        font-size: 0.82rem !important;
        font-weight: 600 !important;
    }}
    .st-key-top_pill_nav a[data-testid="stPageLink-NavLink"]:hover {{
        background: var(--card-hover) !important;
    }}
    .st-key-top_pill_nav a[data-testid="stPageLink-NavLink"]:has(strong) {{
        background: linear-gradient(135deg, #1a73e8 0%, #1557b0 100%) !important;
        border-color: #1a73e8 !important;
        color: #ffffff !important;
        box-shadow: 0 2px 6px rgba(26, 115, 232, 0.30) !important;
    }}
    .st-key-top_pill_nav a[data-testid="stPageLink-NavLink"]:has(strong) *,
    .st-key-top_pill_nav a[data-testid="stPageLink-NavLink"]:has(strong) p,
    .st-key-top_pill_nav a[data-testid="stPageLink-NavLink"]:has(strong) strong {{
        color: #ffffff !important;
        font-weight: 700 !important;
    }}

    /* KPI Metric Cards */
    .metric-card {{
        background: var(--card);
        border: 1px solid var(--border);
        border-top: 3px solid var(--blue);
        border-radius: var(--radius);
        padding: 1.05rem 1.2rem;
        margin-bottom: 0.75rem;
        box-shadow: var(--shadow);
        transition: border-color 0.15s ease, transform 0.15s ease;
    }}
    .metric-card:hover {{
        border-color: var(--blue);
    }}
    .metric-card.accent-green {{ border-top-color: var(--green); }}
    .metric-card.accent-red {{ border-top-color: var(--red); }}
    .metric-card.accent-amber {{ border-top-color: var(--amber); }}
    .metric-card.accent-purple {{ border-top-color: var(--purple); }}
    .metric-card.accent-cyan {{ border-top-color: var(--cyan); }}
    .metric-label {{
        font-size: 0.74rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: var(--text-muted);
    }}
    .metric-value {{
        font-family: 'JetBrains Mono', monospace;
        font-size: clamp(1.2rem, 1.55vw, 1.65rem);
        font-weight: 700;
        color: var(--text);
        letter-spacing: -0.02em;
        margin-top: 0.25rem;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }}
    .metric-sub {{
        font-size: 0.74rem;
        color: var(--text-muted);
        margin-top: 0.25rem;
    }}

    /* Cards & Section Headers */
    .section-header {{
        margin: 1.2rem 0 0.6rem 0;
        padding-bottom: 0.35rem;
        border-bottom: 1px solid var(--border);
    }}
    .section-title {{
        font-size: 1.02rem;
        font-weight: 700;
        color: var(--text);
        margin: 0;
    }}
    .section-subtitle {{
        font-size: 0.78rem;
        color: var(--text-muted);
        margin: 0.15rem 0 0 0;
    }}
    .chart-wrap, .table-card {{
        background: var(--card);
        border: 1px solid var(--border);
        border-radius: var(--radius);
        padding: 1rem 1.15rem;
        box-shadow: var(--shadow);
        margin-bottom: 0.85rem;
        overflow-x: auto;
    }}
    .chart-title {{
        font-size: 0.86rem;
        font-weight: 700;
        color: var(--text);
    }}
    .chart-subtitle {{
        font-size: 0.74rem;
        color: var(--text-muted);
        margin-bottom: 0.5rem;
    }}

    /* Semantic Badges */
    .badge {{
        display: inline-block;
        max-width: 100%;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        vertical-align: middle;
        padding: 2px 8px;
        border-radius: 6px;
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.71rem;
        font-weight: 600;
        letter-spacing: 0.02em;
    }}
    .badge-blue {{ color: var(--blue); background: var(--blue-muted); }}
    .badge-green {{ color: var(--green); background: var(--green-muted); }}
    .badge-red {{ color: var(--red); background: var(--red-muted); }}
    .badge-amber {{ color: var(--amber); background: var(--amber-muted); }}
    .badge-purple {{ color: var(--purple); background: var(--purple-muted); }}
    .badge-cyan {{ color: var(--cyan); background: var(--cyan-muted); }}
    .badge-neutral {{ color: var(--text-muted); background: var(--bg-subtle); border: 1px solid var(--border); }}

    /* Enterprise HTML Tables */
    .data-table {{
        width: 100%;
        border-collapse: separate;
        border-spacing: 0;
        font-size: 0.8rem;
        table-layout: auto;
    }}
    .data-table th {{
        text-align: left;
        padding: 0.55rem 0.65rem;
        color: var(--text-muted);
        font-weight: 600;
        font-size: 0.7rem;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        border-bottom: 1px solid var(--border);
        background: var(--bg-subtle);
        white-space: nowrap;
    }}
    .data-table td {{
        padding: 0.55rem 0.65rem;
        color: var(--text);
        border-bottom: 1px solid var(--border-subtle);
        vertical-align: top;
    }}
    .data-table tr:hover td {{
        background: var(--card-hover);
    }}
    .data-table td.col-nowrap {{
        white-space: nowrap;
    }}
    .data-table td.col-wrap {{
        word-break: break-word;
        overflow-wrap: anywhere;
    }}
    .data-table td.col-error {{
        word-break: break-word;
        overflow-wrap: anywhere;
        font-size: 0.74rem;
        color: var(--text-muted);
        line-height: 1.35;
    }}
    .mono {{
        font-family: 'JetBrains Mono', monospace;
        font-size: 0.78rem;
    }}

    /* Transcript Turns */
    .tx-turn {{
        border: 1px solid var(--border);
        border-radius: 8px;
        padding: 0.65rem 0.85rem;
        margin-bottom: 0.5rem;
        background: var(--bg-subtle);
    }}
    .tx-user {{
        font-size: 0.84rem;
        color: var(--text);
        margin-bottom: 0.3rem;
    }}
    .tx-agent {{
        font-size: 0.84rem;
        color: var(--text-muted);
    }}
    </style>
    """
    st.markdown(css, unsafe_allow_html=True)


def render_kpi_card(
    label: str,
    value: str,
    subtitle: str = "",
    accent: str = "blue",
) -> str:
    safe_accent = accent if accent in ("blue", "green", "red", "amber", "purple", "cyan") else "blue"
    sub_html = f'<div class="metric-sub">{esc(subtitle)}</div>' if subtitle else ""
    return (
        f'<div class="metric-card accent-{safe_accent}">'
        f'<div class="metric-label">{esc(label)}</div>'
        f'<div class="metric-value">{esc(value)}</div>'
        f"{sub_html}"
        f"</div>"
    )


def section_header(title: str, subtitle: str = "") -> str:
    sub_html = f'<p class="section-subtitle">{esc(subtitle)}</p>' if subtitle else ""
    return (
        f'<div class="section-header">'
        f'<h3 class="section-title">{esc(title)}</h3>'
        f"{sub_html}"
        f"</div>"
    )


def render_outcome_badge(outcome: Any) -> str:
    val = safe_str(outcome, "UNKNOWN").upper()
    if val in ("CONTAINED", "SUCCEEDED", "RESOLVED"):
        cls = "badge-green"
    elif val == "ESCALATED":
        cls = "badge-amber"
    elif val in ("ABANDONED", "DISCONNECTED", "ERROR", "FAILED"):
        cls = "badge-red"
    else:
        cls = "badge-neutral"
    return f'<span class="badge {cls}">{esc(val)}</span>'


def render_platform_badge(platform: Any) -> str:
    val = safe_str(platform, "CES")
    upper = val.upper()
    if upper == "HYBRID" or upper == "CES+DFCX":
        cls = "badge-purple"
    elif upper == "DFCX":
        cls = "badge-cyan"
    else:
        cls = "badge-blue"
    return f'<span class="badge {cls}">{esc(val)}</span>'


def style_plotly_fig(fig: go.Figure, is_dark: bool, height: int = 340) -> go.Figure:
    """Apply consistent brand-neutral Light/Dark styling to Plotly charts."""
    font_color = "#a1a1aa" if is_dark else "#475569"
    grid_color = "rgba(255,255,255,0.06)" if is_dark else "rgba(15,23,42,0.06)"
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="DM Sans, -apple-system, sans-serif", color=font_color, size=12),
        height=height,
        margin=dict(l=12, r=12, t=24, b=16),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1.0,
            font=dict(size=11),
        ),
        xaxis=dict(gridcolor=grid_color, zerolinecolor=grid_color),
        yaxis=dict(gridcolor=grid_color, zerolinecolor=grid_color),
    )
    return fig


def build_ces_console_url(
    project_id: Any,
    location: Any,
    agent_id: Any,
    session_id: Any,
) -> str:
    """Build a direct Google Cloud Conversational Agents / CES conversation trace URL."""
    proj = safe_str(project_id, "")
    app = safe_str(agent_id, "")
    sid = safe_str(session_id, "")
    if not proj or not app or not sid:
        return ""
    loc = safe_str(location, "us-central1")
    return (
        f"https://conversational-agents.cloud.google.com/projects/{quote(proj, safe='')}"
        f"/locations/{quote(loc, safe='')}/agents/{quote(app, safe='')}"
        f"/(conversations/{quote(sid, safe='')}//right-panel:simulator)"
    )


def build_cloud_logging_url(project_id: Any, session_id: Any) -> str:
    """Build a Cloud Logging query link scoped to a specific session_id."""
    proj = safe_str(project_id, "")
    sid = safe_str(session_id, "")
    if not proj or not sid:
        return ""
    query = quote(f'labels.session_id="{sid}"', safe="")
    return f"https://console.cloud.google.com/logs/query;query={query}?project={quote(proj, safe='')}"


def render_transcript_lines(full_transcript: Any) -> None:
    """Render a stitched multi-turn transcript string as clean escaped cards."""
    text = safe_str(full_transcript, "")
    if not text:
        st.caption("No transcript text available for this conversation.")
        return
    blocks: List[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        blocks.append(f'<div class="tx-turn"><div class="mono">{esc(line)}</div></div>')
    st.markdown("".join(blocks), unsafe_allow_html=True)
