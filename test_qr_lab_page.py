"""QR Security Lab page: an attack simulation is run through the real page and its result is shown."""
import os

import pytest

from conftest import ROOT

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = os.path.join(ROOT, "streamlit_app.py")


def test_attack_simulation_shows_block_from_qr_and_risk_model():
    at = AppTest.from_file(APP, default_timeout=180)
    at.session_state["account"] = {"username": "test-admin", "role": "admin"}  # signed in as a bank admin
    at.session_state["view_mode"] = "admin"  # the QR lab is in the bank admin view
    at.run()
    at.switch_page("app_pages/qr_lab.py")
    at.run()
    assert [e.value for e in at.exception] == []
    sel = [s for s in at.selectbox if s.label == "Scenario"][0]
    sel.set_value("amount_manipulation")
    [b for b in at.button if b.label == "Run simulation"][0].click()
    at.run()
    assert [e.value for e in at.exception] == []
    texts = " ".join(m.value for m in at.markdown)
    assert "Combined recommendation" in texts and "BLOCK" in texts
    # the risk model is shown as its own step, next to the QR integrity result
    assert "Risk model" in texts
