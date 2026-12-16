"""Customer and analyst QR views, EN / FR / AR interface strings, and the right-to-left layout.

The registry is copied to a temporary folder for the view-model tests. The Streamlit pages run headless
through AppTest. Fictional merchants only.
"""
import os
import re
import shutil
import time

import pytest

from conftest import ROOT

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from qtrust import i18n as qtrust_i18n  # noqa: E402
from qtrust.qr.registry import MerchantRegistry, provision_demo_keys  # noqa: E402
from qtrust.qr.pipeline import DEMO_PAYER_CONTEXT, assess_qr  # noqa: E402
from qtrust.qr.static import issue_static  # noqa: E402
from qtrust.qr.ui import analyst_checks, customer_summary  # noqa: E402
from qtrust.qr.replay import ReplayStore  # noqa: E402
from qtrust.i18n import ui  # noqa: E402

NOW = 1797328800  # fixed daytime moment, 15 Dec 2026 11:00 Algeria: the model reacts to the hour
SHIPPED_REGISTRY = os.path.join(ROOT, "registry", "merchants.json")
ARABIC = re.compile("[" + chr(0x0621) + "-" + chr(0x064A) + "]")
PAGE_CUSTOMER = os.path.join(ROOT, "app_pages", "customer_qr.py")
PAGE_ANALYST = os.path.join(ROOT, "app_pages", "analyst_qr.py")
APP = os.path.join(ROOT, "streamlit_app.py")


@pytest.fixture(scope="module")
def env(tmp_path_factory, service):
    base = tmp_path_factory.mktemp("customer_ui")
    reg_path = os.path.join(base, "merchants.json")
    shutil.copy(SHIPPED_REGISTRY, reg_path)
    key_dir = os.path.join(base, "keys")
    registry = MerchantRegistry(reg_path)
    provision_demo_keys(registry, key_dir)
    return {"registry": registry, "key_dir": key_dir, "service": service}


def _sticker(env, merchant):
    _, text = issue_static(env["registry"], merchant, now=NOW, key_dir=env["key_dir"])
    return text


# ---------------------------------------------------------------- translations

def test_every_language_has_the_same_interface_keys():
    en = set(qtrust_i18n.bundle("en")["ui"])
    assert en
    assert set(qtrust_i18n.bundle("fr")["ui"]) == en
    assert set(qtrust_i18n.bundle("ar")["ui"]) == en


def test_interface_strings_are_not_empty_and_arabic_is_arabic():
    for lang in ("en", "fr", "ar"):
        for key, value in qtrust_i18n.bundle(lang)["ui"].items():
            assert value.strip(), (lang, key)
    assert ARABIC.search(ui("decision.BLOCK", "ar"))
    assert not ARABIC.search(ui("decision.BLOCK", "en"))


def test_missing_language_falls_back_to_english_and_unknown_key_shows_the_key():
    # A missing translation never crashes a page. tests/test_ui_keys.py fails the build if one is missing.
    assert ui("cust.title", "xx") == ui("cust.title", "en")
    assert ui("cust.title", "fr") != ui("cust.title", "en")
    assert ui("no.such.key") == "no.such.key"


def test_arabic_is_right_to_left_and_others_are_not():
    assert qtrust_i18n.direction("ar") == "rtl"
    assert qtrust_i18n.direction("en") == "ltr"
    assert qtrust_i18n.direction("fr") == "ltr"


def test_direction_css_only_for_arabic():
    from ui.common import direction_css
    assert "direction: rtl" in direction_css("ar")
    assert direction_css("en") == "" and direction_css("fr") == ""


# ---------------------------------------------------------------- customer view (pure)

def test_genuine_sticker_shows_the_registered_merchant_name(env, service):
    result = assess_qr(service, env["registry"], text=_sticker(env, "MER-DZ-0001"),
                       payer_context=DEMO_PAYER_CONTEXT, now=NOW, amount=850, payment_ref="PAYAAA1111",
                       expected_merchant_id="MER-DZ-0001")
    s = customer_summary(result, env["registry"], "MER-DZ-0001", "en", amount=850)
    assert s["verified"] is True and s["wrong_merchant"] is False
    assert s["merchant_name"] == env["registry"].merchant("MER-DZ-0001")["display_name"]
    assert s["can_pay"] == (result["combined"]["action"] == "APPROVE")


def test_sticker_swap_names_both_merchants_and_blocks_payment(env, service):
    result = assess_qr(service, env["registry"], text=_sticker(env, "MER-DZ-0002"),
                       payer_context=DEMO_PAYER_CONTEXT, now=NOW, amount=850, payment_ref="PAYBBB2222",
                       expected_merchant_id="MER-DZ-0001")
    s = customer_summary(result, env["registry"], "MER-DZ-0001", "en", amount=850)
    assert s["action"] == "BLOCK" and s["can_pay"] is False
    assert s["wrong_merchant"] is True
    assert s["actual_name"] == env["registry"].merchant("MER-DZ-0002")["display_name"]
    assert s["expected_name"] == env["registry"].merchant("MER-DZ-0001")["display_name"]


def test_customer_reasons_are_translated_for_each_language(env, service):
    result = assess_qr(service, env["registry"], text=_sticker(env, "MER-DZ-0002"),
                       payer_context=DEMO_PAYER_CONTEXT, now=NOW, amount=850, payment_ref="PAYCCC3333",
                       expected_merchant_id="MER-DZ-0001")
    english = customer_summary(result, env["registry"], "MER-DZ-0001", "en")["reasons"]
    french = customer_summary(result, env["registry"], "MER-DZ-0001", "fr")["reasons"]
    arabic = customer_summary(result, env["registry"], "MER-DZ-0001", "ar")["reasons"]
    assert english[0] == ui("reason.BENEFICIARY_MISMATCH", "en")
    assert french[0] == ui("reason.BENEFICIARY_MISMATCH", "fr") and french[0] != english[0]
    assert ARABIC.search(arabic[0]) and not ARABIC.search(english[0])


def test_replayed_payment_is_refused_on_confirmation(env, service):
    store = ReplayStore(":memory:")
    text = _sticker(env, "MER-DZ-0001")
    kwargs = dict(payer_context=DEMO_PAYER_CONTEXT, now=NOW, amount=850, payment_ref="PAYDDD4444",
                  expected_merchant_id="MER-DZ-0001", ref_store=store, consume=True)
    first = assess_qr(service, env["registry"], text=text, **kwargs)
    assert first["integrity"]["level"] == "VERIFIED"
    again = assess_qr(service, env["registry"], text=text, **kwargs)
    s = customer_summary(again, env["registry"], "MER-DZ-0001", "en")
    assert s["can_pay"] is False
    assert ui("reason.REPLAY", "en") in s["reasons"]


def test_analyst_rows_use_the_chosen_language(env, service):
    result = assess_qr(service, env["registry"], text=_sticker(env, "MER-DZ-0001"),
                       payer_context=DEMO_PAYER_CONTEXT, now=NOW, amount=850, payment_ref="PAYEEE5555",
                       expected_merchant_id="MER-DZ-0001")
    rows = analyst_checks(result, "fr")
    assert rows[0]["check"] == ui("check.format", "fr")
    assert rows[0]["status"] == ui("status.pass", "fr")
    assert all(r["detail"] for r in rows)


# ---------------------------------------------------------------- pages (headless)

def _button(at, key):
    return [b for b in at.button if b.key == key][0]


def test_customer_page_blocks_a_sticker_swap_before_payment():
    at = AppTest.from_file(PAGE_CUSTOMER, default_timeout=180).run()
    assert [e.value for e in at.exception] == []
    at.selectbox(key="cust_expected").set_value("MER-DZ-0001")
    at.selectbox(key="cust_sticker_of").set_value("MER-DZ-0002")
    _button(at, "icon_btn_cust_make").click()
    at.run()
    assert at.text_area(key="cust_qr_text").value.startswith("QTRUST1-S:")
    _button(at, "cust_check").click()
    at.run()
    assert [e.value for e in at.exception] == []
    assert _button(at, "cust_confirm").disabled is True
    assert any("not to" in e.value for e in at.error)


def test_customer_page_confirms_a_genuine_sticker_when_every_check_passes():
    at = AppTest.from_file(PAGE_CUSTOMER, default_timeout=180).run()
    at.selectbox(key="cust_expected").set_value("MER-DZ-0001")
    at.selectbox(key="cust_sticker_of").set_value("MER-DZ-0001")
    _button(at, "icon_btn_cust_make").click()
    at.run()
    _button(at, "cust_check").click()
    at.run()
    assert [e.value for e in at.exception] == []
    confirm = _button(at, "cust_confirm")
    if not confirm.disabled:
        confirm.click()
        at.run()
        assert [e.value for e in at.exception] == []
        assert any(ui("cust.done", "en") == s.value for s in at.success)


def test_analyst_page_explains_when_there_is_no_case():
    at = AppTest.from_file(PAGE_ANALYST, default_timeout=180).run()
    assert [e.value for e in at.exception] == []
    assert any(ui("an.none", "en") == i.value for i in at.info)


def test_arabic_switches_the_whole_app_to_right_to_left():
    at = AppTest.from_file(APP, default_timeout=180).run()
    assert [e.value for e in at.exception] == []
    at.selectbox(key="ui_lang").set_value("ar").run()
    assert [e.value for e in at.exception] == []
    css = [m.value for m in at.markdown if "stAppViewContainer" in m.value]
    assert css and "direction: rtl" in css[0]


def test_english_default_has_no_rtl_layout():
    at = AppTest.from_file(APP, default_timeout=180).run()
    assert not [m for m in at.markdown if "direction: rtl" in m.value]
