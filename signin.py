"""Sign-in screen for the Streamlit app, shown before any page until someone signs in.

Two tabs: sign in (customers and bank admins), and create a customer account. Bank admin accounts are made only
from a terminal (python -m qtrust.accounts add-admin <name>). The signed-in account is kept in
st.session_state["account"] as {"username", "role"}; refreshing the browser tab starts a new session, so the
person signs in again.
"""
import streamlit as st

from qtrust.accounts import MIN_PASSWORD, AccountError
from ui.common import get_accounts, t


def signed_in():
    """The signed-in account as a dict, or None."""
    return st.session_state.get("account")


def sign_out():
    for key in ("account", "view_mode"):
        st.session_state.pop(key, None)


def _start_session(account):
    st.session_state["account"] = {"username": account.username, "role": account.role}
    st.session_state.pop("view_mode", None)  # the shell picks the start view for this role


def render():
    """Draw the sign-in screen. Returns nothing; the shell stops after it when nobody is signed in."""
    store = get_accounts()
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.title(t("auth.title"))
        st.caption(t("auth.caption"))
        tab_in, tab_new = st.tabs([t("auth.tab_signin"), t("auth.tab_create")])

        with tab_in:
            with st.form("signin_form", border=True):
                name = st.text_input(t("auth.username"), key="signin_user", max_chars=32,
                                     autocomplete="username")
                password = st.text_input(t("auth.password"), type="password", key="signin_pw", max_chars=128,
                                         autocomplete="current-password")
                go = st.form_submit_button(t("auth.signin"), type="primary", icon=":material/login:",
                                           width="stretch")
            if go:
                try:
                    _start_session(store.authenticate(name, password))
                    st.rerun()
                except AccountError as e:
                    st.error(t("auth.err_" + e.code), icon=":material/error:")
            if store.count("admin") == 0:
                st.info(t("auth.no_admin"), icon=":material/admin_panel_settings:")

        with tab_new:
            with st.form("signup_form", border=True):
                new_name = st.text_input(t("auth.username"), key="signup_user", max_chars=32,
                                         help=t("auth.username_help"), autocomplete="username")
                new_pw = st.text_input(t("auth.password"), type="password", key="signup_pw", max_chars=128,
                                       help=t("auth.password_help", n=MIN_PASSWORD), autocomplete="new-password")
                again = st.text_input(t("auth.password_again"), type="password", key="signup_pw2", max_chars=128,
                                      autocomplete="new-password")
                create = st.form_submit_button(t("auth.create"), type="primary", icon=":material/person_add:",
                                               width="stretch")
            if create:
                if new_pw != again:
                    st.error(t("auth.err_mismatch"), icon=":material/error:")
                else:
                    try:
                        _start_session(store.create(new_name, new_pw, role="customer"))
                        st.rerun()
                    except AccountError as e:
                        st.error(t("auth.err_" + e.code, n=MIN_PASSWORD), icon=":material/error:")
            st.caption(t("auth.admin_note"))
        st.caption(t("common.disclaimer"))
