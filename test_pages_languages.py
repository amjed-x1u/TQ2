"""Phase I regression: every page loads in English, French and Arabic, and the language changes the text.

Uses AppTest (in-process, no browser). The assess form is not submitted here: AppTest cannot rebuild its
category dropdown in French or Arabic (a harness limit). The browser check covers that path.
"""
import os

import pytest

from qtrust import config

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from qtrust.engine import QRSimEngine  # noqa: E402
from qtrust.history import HistoryStore  # noqa: E402
from qtrust.i18n import ui  # noqa: E402
from qtrust.workflow import new_store, record_assessment  # noqa: E402

PAGE_DIR = os.path.join(config.ROOT, "app_pages")
LANGS = ("en", "fr", "ar")
PAGES = ["dashboard.py", "assess_payment.py", "hard_case.py", "review_queue.py", "incident_history.py",
         "customer_qr.py", "analyst_qr.py", "qr_lab.py", "model_qrsim.py", "system_architecture.py",
         "settings_about.py", "model_simulation.py", "cost_thresholds.py", "fraud_stress.py", "mule_network.py",
         "bank_sharing.py", "merchant_selfcheck.py"]
# A payment the model flags (peer-to-peer, new device, unsigned QR, low account age).
SUSPICIOUS = {"amount": 95000, "category": "p2p", "t": 1767000000, "payer_id": "P1", "receiver_id": "R9",
              "device_id": "new-phone", "device_age_days": 2, "payer_balance_dzd": 96000, "payer_wilaya": 16,
              "receiver_wilaya": 31, "is_p2p": True, "receiver_registered_merchant": False,
              "receiver_account_age_days": 2, "qr_signed": False, "qr_signature_valid": False,
              "qr_label_match": False}


def _run(page, lang, store=None):
    at = AppTest.from_file(os.path.join(PAGE_DIR, page), default_timeout=180)
    at.session_state["ui_lang"] = lang
    if store is not None:
        at.session_state["store"] = store
    at.run()
    return at


def _exceptions(at):
    return [e.value for e in at.exception]


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("page", PAGES)
def test_page_loads_in_every_language(page, lang):
    assert _exceptions(_run(page, lang)) == [], (page, lang)


@pytest.mark.parametrize("lang", LANGS)
def test_dashboard_with_a_flagged_case_in_every_language(lang):
    engine = QRSimEngine(history=HistoryStore(":memory:"))
    result = engine.assess(engine.validate(SUSPICIOUS))
    store = new_store()
    record_assessment(store, result)
    at = _run("dashboard.py", lang, store)
    assert _exceptions(at) == [], lang
    assert len(at.dataframe) == 1, "the recent activity table should show the one case"


def test_language_changes_the_page_text():
    assert _run("assess_payment.py", "fr").title[0].value == ui("asm.title", "fr")
    assert _run("assess_payment.py", "ar").title[0].value == ui("asm.title", "ar")
    assert _run("assess_payment.py", "en").title[0].value == "Assess a payment"
