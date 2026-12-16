"""Round icon buttons: the white-theme style and the shared helper."""
import os
import textwrap

from streamlit.testing.v1 import AppTest

from qtrust import config
from ui import theme


def test_css_has_the_round_red_ring_rule_on_white():
    css = theme.theme_css()
    assert 'div[class*="st-key-q_icon_"] button' in css
    assert "border-radius: 999px" in css
    assert theme.TOKENS["glow"] in css
    assert theme.TOKENS["bg"] == "#FFFFFF"


def test_icon_button_renders_with_its_tooltip_and_no_warnings(tmp_path):
    script = tmp_path / "icon_page.py"
    script.write_text(textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {config.ROOT!r})
        import streamlit as st
        from ui.common import icon_button
        st.session_state.setdefault("pressed", 0)
        if icon_button(":material/add:", key="new", help="Add"):
            st.session_state["pressed"] += 1
        st.write(f"pressed {{st.session_state['pressed']}}")
    """), encoding="utf-8")
    at = AppTest.from_file(str(script), default_timeout=60).run()
    assert not at.exception
    assert [w.value for w in at.warning] == []
    assert at.button[0].proto.help == "Add"
    at.button[0].click().run()
    assert any("pressed 1" in m.value for m in at.markdown)




def _app_css(view):
    at = AppTest.from_file(os.path.join(config.ROOT, "streamlit_app.py"), default_timeout=180)
    at.session_state["account"] = {"username": "test-admin", "role": "admin"}
    at.session_state["view_mode"] = view
    at.run()
    assert not at.exception
    return " ".join(m.value for m in at.markdown)


def test_admin_css_is_glass_with_red_glow():
    css = theme.admin_css()
    assert css.startswith("<style>") and css.rstrip().endswith("</style>")
    assert "rgba(220,38,38" in css and "linear-gradient" in css
    assert 'button[data-baseweb="tab"][aria-selected="true"]' in css


def test_glass_styles_load_in_both_views_and_customer_extras_only_for_customers():
    glass = 'button[data-baseweb="tab"][aria-selected="true"]'
    customer_only = "/* Warning-sign chips (st.pills)"  # a marker of customer_css(), not of the shared soft style
    admin, user = _app_css("admin"), _app_css("user")
    assert glass in admin and glass in user
    assert customer_only in user and customer_only not in admin


def test_soft_neumorphic_style_loads_in_both_views_and_comes_last():
    marker = "#E3E8EF"
    admin, user = _app_css("admin"), _app_css("user")
    assert marker in admin and marker in user
    assert user.index("div.st-key-cust_pay_card") < user.rindex(marker)  # soft rules win over the customer glass


def test_soft_css_has_raised_and_pressed_surfaces():
    css = theme.soft_css()
    assert css.startswith("<style>") and css.rstrip().endswith("</style>")
    assert "inset 5px 5px 10px" in css and "9px 9px 18px" in css
    assert '[data-testid="stSidebarNavLink"][aria-current="page"]' in css


def test_customer_css_styles_the_card_and_chips():
    css = theme.customer_css()
    assert css.startswith("<style>") and css.rstrip().endswith("</style>")
    assert "st-key-cust_pay_card" in css and 'button[data-variant="pills"][aria-pressed="true"]' in css


def test_new_session_on_an_admin_address_starts_in_the_admin_view():
    from ui.common import initial_view
    admin = {"dashboard", "model_qrsim", "review_queue"}
    assert initial_view("http://localhost:8501/model_qrsim", admin) == "admin"
    assert initial_view("http://localhost:8501/review_queue/", admin) == "admin"
    assert initial_view("https://host/app/model_qrsim?x=1", admin) == "admin"
    assert initial_view("http://localhost:8501/", admin) == "user"
    assert initial_view("http://localhost:8501/customer_qr", admin) == "user"
    assert initial_view(None, admin) == "user"


def test_by_default_the_app_opens_without_a_sign_in_screen():
    at = AppTest.from_file(os.path.join(config.ROOT, "streamlit_app.py"), default_timeout=180)
    at.run()
    assert not at.exception
    assert [w.value for w in at.warning] == []
    assert not any("Sign in to TQ2" in title.value for title in at.title)
    assert at.session_state["view_mode"] == "user"
    assert [b.key for b in at.button_group if b.key == "view_mode"] == ["view_mode"]  # anyone can switch views


def test_with_sign_in_on_a_signed_out_visitor_sees_only_the_sign_in_screen(monkeypatch):
    monkeypatch.setattr(config, "SIGNIN_ENABLED", True)
    at = AppTest.from_file(os.path.join(config.ROOT, "streamlit_app.py"), default_timeout=180)
    at.run()
    assert not at.exception
    assert [w.value for w in at.warning] == []
    assert "account" not in at.session_state
    assert any("Sign in to TQ2" in title.value for title in at.title)
