"""TQ2: instant QR payment risk for the bank, the customer and the analyst (Streamlit).

Start:  streamlit run streamlit_app.py     (or double-click run_streamlit.bat on Windows)

Scoring uses qtrust.engine.QRSimEngine, the same engine as the Flask API (app.py).
Pages live in app_pages/. Shared helpers live in ui/common.py. The workflow lives in qtrust/workflow.py.
The model is trained on SYNTHETIC data. APPROVE, REVIEW and BLOCK are recommendations for an analyst.
"""
import streamlit as st

import qtrust.i18n as qtrust_i18n
from qtrust import config
from ui.common import admin_css, customer_css, soft_css, direction_css, get_engine, init_state, initial_view, t, theme_css, ui_lang
from ui import signin

st.set_page_config(page_title=f"{config.APP_NAME} · QR payment risk", page_icon=config.ICON_PATH,
                   layout="wide", initial_sidebar_state="auto")
st.logo(config.LOGO_PATH, size="large")
init_state()

# Metric values wrap instead of being cut off with an ellipsis.
st.markdown(
    """<style>
    [data-testid="stMetricValue"] * { white-space: normal !important; text-overflow: clip !important; overflow-wrap: anywhere; line-height: 1.15; }
    [data-testid="stMetricLabel"] * { white-space: normal !important; text-overflow: clip !important; overflow: visible !important; line-height: 1.25; }
    </style>""",
    unsafe_allow_html=True,
)
st.markdown(theme_css() + direction_css(ui_lang()), unsafe_allow_html=True)


def _language_selector():
    st.selectbox(t("shell.language"), list(qtrust_i18n.LANGUAGES), key="ui_lang",
                 format_func=lambda code: qtrust_i18n.bundle(code)["language"],
                 help=t("shell.language_help"), label_visibility="collapsed")


# Sign-in is off by default: the app opens straight away and anyone can switch views. With QTRUST_SIGNIN=on,
# nothing but the sign-in screen shows until someone signs in (customer or bank admin).
_account = signin.signed_in() if config.SIGNIN_ENABLED else None
if config.SIGNIN_ENABLED and _account is None:
    _, _lang_box = st.columns([7, 2])
    with _lang_box:
        _language_selector()
    signin.render()
    st.stop()
_role = _account["role"] if _account else "admin"

# Two separate interfaces over the same pages. "Customer" is what a payer or a shop uses. "Bank admin" is the
# analyst and management side. This is a layout separation, not a login: no access control is implied.
user_pages = {
    t("nav.main"): [
        st.Page("app_pages/customer_qr.py", title=t("nav.customer_qr"), icon=":material/qr_code_scanner:",
                default=True),
        st.Page("app_pages/merchant_selfcheck.py", title=t("nav.merchant"), icon=":material/storefront:"),
    ],
    t("nav.settings"): [
        st.Page("app_pages/settings_about.py", title=t("nav.about"), icon=":material/settings:"),
    ],
}
# The admin dashboard has its own address (/dashboard), so a bookmark or a refresh opens it in the admin view.
# Streamlit serves a navigation's default page at "/", which the customer page already uses; the admin view's
# default is therefore a hidden page that only forwards to the dashboard.
_dashboard_page = st.Page("app_pages/dashboard.py", title=t("nav.dashboard"), icon=":material/dashboard:",
                          url_path="dashboard")


def _admin_home():
    st.switch_page(_dashboard_page)


admin_pages = {
    t("nav.main"): [
        st.Page(_admin_home, title=t("nav.dashboard"), url_path="admin_home", default=True, visibility="hidden"),
        _dashboard_page,
    ],
    t("nav.security"): [
        st.Page("app_pages/assess_payment.py", title=t("nav.assess"), icon=":material/analytics:"),
        st.Page("app_pages/hard_case.py", title=t("nav.hard_case"), icon=":material/psychology_alt:"),
        st.Page("app_pages/qr_lab.py", title=t("nav.qr_lab"), icon=":material/qr_code_2:"),
    ],
    t("nav.management"): [
        st.Page("app_pages/review_queue.py", title=t("nav.review"), icon=":material/assignment_ind:"),
        st.Page("app_pages/analyst_qr.py", title=t("nav.analyst_qr"), icon=":material/manage_search:"),
        st.Page("app_pages/incident_history.py", title=t("nav.decision_log"), icon=":material/history:"),
        st.Page("app_pages/privacy.py", title=t("nav.privacy"), icon=":material/shield_person:"),
        st.Page("app_pages/security_center.py", title=t("nav.security_center"), icon=":material/security:"),
    ],
    t("nav.intelligence"): [
        st.Page("app_pages/model_qrsim.py", title=t("nav.model"), icon=":material/model_training:"),
        st.Page("app_pages/model_simulation.py", title=t("nav.simulation"), icon=":material/play_circle:"),
        st.Page("app_pages/cost_thresholds.py", title=t("nav.costs"), icon=":material/savings:"),
        st.Page("app_pages/fraud_stress.py", title=t("nav.stress"), icon=":material/science:"),
        st.Page("app_pages/mule_network.py", title=t("nav.mules"), icon=":material/hub:"),
        st.Page("app_pages/bank_sharing.py", title=t("nav.sharing"), icon=":material/share:"),
        st.Page("app_pages/system_architecture.py", title=t("nav.architecture"), icon=":material/account_tree:"),
    ],
    t("nav.settings"): [
        st.Page("app_pages/settings_about.py", title=t("nav.about"), icon=":material/settings:"),
    ],
}

# Which pages only one view lists, so an address (bookmark, refresh) opens the view that has the page.
_user_paths = {p.url_path for group in user_pages.values() for p in group}
_admin_paths = {p.url_path for group in admin_pages.values() for p in group}
_admin_only = _admin_paths - _user_paths
_user_only = _user_paths - _admin_paths
if _role != "admin":
    st.session_state["view_mode"] = "user"  # customers see only the customer pages
elif "view_mode" not in st.session_state and not _account:
    # No sign-in: start in the customer view, or in the admin view when the address asks for an admin page.
    st.session_state["view_mode"] = initial_view(st.context.url, _admin_only)
elif "view_mode" not in st.session_state:
    # Admins start in the admin view, or in the customer view when the address asks for a customer page.
    _asked = initial_view(st.context.url, _user_only)
    st.session_state["view_mode"] = "user" if _asked == "admin" else "admin"

with st.sidebar:
    st.markdown(f"### {config.APP_NAME}")
    st.caption(f"v{config.APP_VERSION}")
    st.caption(t("shell.brand_sub"))
    if _role == "admin":
        _view = st.segmented_control(
            t("shell.view_label"), ["user", "admin"], key="view_mode",
            format_func=lambda v: t("shell.view_user") if v == "user" else t("shell.view_admin"),
            help=t("shell.view_help"), width="stretch") or ("admin" if _account else "user")
    else:
        _view = "user"
    st.caption(t("shell.view_user_help") if _view == "user" else t("shell.view_admin_help"))
    st.toggle(t("shell.presentation"), key="presentation_mode", help=t("shell.presentation_help"))
    if _account:
        st.divider()
        st.caption(t("auth.signed_in_as", name=_account["username"],
                     role=t("auth.role_admin") if _role == "admin" else t("auth.role_customer")))
        if st.button(t("auth.signout"), icon=":material/logout:", key="signout", width="stretch"):
            signin.sign_out()
            st.rerun()

nav = st.navigation(user_pages if _view == "user" else admin_pages)
# Both views share the soft neumorphic surfaces; the customer view adds its payment card and sign chips first.
st.markdown(admin_css() + (customer_css() if _view == "user" else "") + soft_css(), unsafe_allow_html=True)

# Top bar: breadcrumb, system status from the real engine, and the language selector.
try:
    get_engine()
    _status_ok, _status_text = True, t("shell.operational")
except Exception:  # the status shows the real state; it never claims the model works when it does not load
    _status_ok, _status_text = False, t("shell.unavailable")

_crumb, _status, _lang = st.columns([5, 2, 2], vertical_alignment="center")
with _crumb:
    st.markdown(f"**TQ2** / {nav.title}")
with _status:
    _dot = ":green[●]" if _status_ok else ":red[●]"
    st.markdown(f"{_dot} {t('shell.system')}: {_status_text}")
with _lang:
    _language_selector()

nav.run()
