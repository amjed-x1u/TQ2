"""Shared helpers for the Streamlit app (state, cached engine, reports, labels, theme).

Every page imports from here. Session state keys are created in one place: init_state().
"""
import html
import json
import os

import streamlit as st

from qtrust import config
from qtrust import i18n as qtrust_i18n
from qtrust.workflow import new_store

from ui import theme as _theme

REPORTS_QRSIM = os.path.join(config.REPORTS_DIR, "qrsim")
EVALUATION_PATH = os.path.join(REPORTS_QRSIM, "evaluation.json")

TYPE_LABELS = {
    "PAYMENT": "QR payment",
    "P2P": "Person-to-person transfer",
}

# Colour is never the only signal: every badge also carries the decision word and an icon.
DECISION_COLORS = dict(_theme.DECISION_COLORS)  # design tokens in ui/theme.py

LANG_OPTIONS = {"en": "English", "fr": "Français", "ar": "Arabic"}


@st.cache_resource(show_spinner="Loading the TQ2 risk model …")
def get_engine():
    """One risk engine per server process, sharing one payment history."""
    from qtrust.engine import QRSimEngine
    from qtrust.history import HistoryStore
    return QRSimEngine(history=HistoryStore(config.HISTORY_PATH))


@st.cache_resource(show_spinner=False)
def get_qr_registry():
    """Merchant registry shared by the QR pages (one instance per server process)."""
    from qtrust.qr.registry import MerchantRegistry
    return MerchantRegistry()


@st.cache_resource(show_spinner=False)
def get_ref_store():
    """Single-use payment references (SQLite), shared by the QR pages."""
    from qtrust.qr.replay import ReplayStore
    return ReplayStore()


@st.cache_data(show_spinner=False)
def load_evaluation():
    """Metrics written by training/evaluate_qrsim.py. None if the report has not been generated."""
    if not os.path.exists(EVALUATION_PATH):
        return None
    with open(EVALUATION_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def ui_lang():
    """Language chosen in the sidebar for explanations (en / fr / ar)."""
    return st.session_state.get("ui_lang", "en")


def t(key, **values):
    """Interface string in the language chosen in the sidebar."""
    from qtrust.i18n import ui
    return ui(key, ui_lang(), **values)


def show_local_text(text, lang):
    """Show a translated explanation with the right text direction (Arabic is right-to-left)."""
    if not text:
        return
    d = qtrust_i18n.direction(lang)
    st.markdown(f'<div dir="{d}" lang="{lang}" style="text-align:{"right" if d == "rtl" else "left"}">'
                f"{html.escape(text)}</div>", unsafe_allow_html=True)


def init_state():
    """Create every session key once. Session data is kept only for this browser session."""
    if "store" not in st.session_state:
        st.session_state["store"] = new_store()
    if "last_case_ref" not in st.session_state:
        st.session_state["last_case_ref"] = None
    if "ui_lang" not in st.session_state:
        st.session_state["ui_lang"] = "en"
    if "presentation_mode" not in st.session_state:
        st.session_state["presentation_mode"] = False
    if "qr_checks" not in st.session_state:
        st.session_state["qr_checks"] = 0  # QR checks run in this browser session (dashboard counter)


def decision_badge(decision):
    """Coloured label with text and an icon, so the meaning never depends on colour alone."""
    icon = {"APPROVE": ":material/check_circle:", "VERIFY": ":material/how_to_reg:",
            "REVIEW": ":material/visibility:", "BLOCK": ":material/block:"}.get(decision, ":material/help:")
    return f"{icon} **{decision}**"


def fmt_dzd(x):
    return f"{x:,.2f} DZD"


def fmt_score(x):
    return f"{x:.5f}"


def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def direction_css(lang):
    """Right-to-left layout for Arabic. English and French add nothing."""
    from qtrust import i18n as qtrust_i18n
    if qtrust_i18n.direction(lang) != "rtl":
        return ""
    return """<style>
    [data-testid="stAppViewContainer"], [data-testid="stMain"] { direction: rtl; }
    [data-testid="stAppViewContainer"] p, [data-testid="stAppViewContainer"] label,
    [data-testid="stAppViewContainer"] h1, [data-testid="stAppViewContainer"] h2,
    [data-testid="stAppViewContainer"] h3, [data-testid="stAppViewContainer"] h4,
    [data-testid="stAppViewContainer"] h5, [data-testid="stAppViewContainer"] h6,
    [data-testid="stAppViewContainer"] li { text-align: right; }
    </style>"""


def theme_css():
    """Dark security theme. The values live in ui/theme.py (design tokens)."""
    return _theme.theme_css()


def icon_button(icon, *, key, help, disabled=False, on_click=None, args=None):
    """Round icon-only button in the white theme (light glass, dark icon, red glow ring).

    `icon` is a Material icon string such as ":material/add:". `help` is the translated tooltip and the only
    text, so it must come from t(). Returns True in the run when the button was pressed."""
    with st.container(key=f"q_icon_{key}"):
        return st.button("", icon=icon, key=f"icon_btn_{key}", help=help, disabled=disabled,
                         on_click=on_click, args=args)


def admin_css():
    """Glass and red-glow styles for both views. The values live in ui/theme.py."""
    return _theme.admin_css()


def soft_css():
    """Neumorphic surfaces for the admin view (see ui/theme.py)."""
    return _theme.soft_css()


def customer_css():
    """Customer-view extras (payment card, warning chips). The values live in ui/theme.py."""
    return _theme.customer_css()


def initial_view(url, admin_paths):
    """The sidebar View a new session starts in: "admin" when the address asks for a page that only the
    Bank admin view lists (a bookmark or a refresh on an admin page), else "user"."""
    from urllib.parse import urlparse

    path = urlparse(url or "").path.strip("/").split("/")[-1]
    return "admin" if path and path in set(admin_paths) else "user"


@st.cache_resource
def get_accounts(path=None):
    """The sign-in account store, opened once per process."""
    from qtrust.accounts import AccountStore

    return AccountStore(path or config.ACCOUNTS_PATH)


@st.cache_resource
def get_reports(path=None):
    """Community scam reports, opened once per process."""
    from qtrust.community import ReportStore

    return ReportStore(path or config.REPORTS_PATH)
