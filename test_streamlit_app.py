"""Streamlit platform smoke tests: every page renders without exceptions, and the navigation entry starts.

Uses streamlit.testing.v1.AppTest (headless, in-process): no browser is launched.
"""
import os

import pytest

from qtrust import config

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

PAGE_DIR = os.path.join(config.ROOT, "app_pages")
# Pages reachable from the navigation in streamlit_app.py (legacy files are not listed and are not tested)
PAGES = ["dashboard.py", "assess_payment.py", "hard_case.py", "review_queue.py", "incident_history.py",
         "customer_qr.py", "analyst_qr.py", "qr_lab.py", "model_qrsim.py", "system_architecture.py",
         "settings_about.py"]


def _exceptions(at):
    return [e.value for e in at.exception]


def test_navigation_entry_starts_without_exceptions():
    at = AppTest.from_file(os.path.join(config.ROOT, "streamlit_app.py"), default_timeout=180)
    at.run()
    assert _exceptions(at) == []


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders(page):
    at = AppTest.from_file(os.path.join(PAGE_DIR, page), default_timeout=180)
    at.run()
    assert _exceptions(at) == [], page


def test_dashboard_shows_the_two_counts_separately():
    at = AppTest.from_file(os.path.join(PAGE_DIR, "dashboard.py"), default_timeout=180)
    at.run()
    labels = [m.label for m in at.metric]
    assert any("Flagged" in label for label in labels)
    assert any("Confirmed fraud" in label for label in labels)


def test_model_page_says_the_data_is_synthetic():
    at = AppTest.from_file(os.path.join(PAGE_DIR, "model_qrsim.py"), default_timeout=180)
    at.run()
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "synthetic" in text.lower()


def test_dashboard_shows_the_agent_engine_and_latest_verdict(monkeypatch):
    from qtrust import agent
    from qtrust.engine import QRSimEngine
    from qtrust.history import HistoryStore
    from qtrust.workflow import new_store, record_agent_decision, record_assessment
    monkeypatch.delenv("QTRUST_AGENT_ENGINE", raising=False)
    engine = QRSimEngine(history=HistoryStore(":memory:"))
    tx = engine.validate({"payer_id": "P-T1", "receiver_id": "R-T1", "amount": 180000.0, "category": "p2p", "is_p2p": True, "payer_balance_dzd": 182000.0,
                          "receiver_account_age_days": 1, "device_age_days": 1})
    store = new_store()
    case = record_assessment(store, engine.assess(tx))
    out = agent.decide(case, engine="rules")
    record_agent_decision(store, case["ref"], out["decision"], out["rationale"], out["source"], "human")
    at = AppTest.from_file(os.path.join(PAGE_DIR, "dashboard.py"), default_timeout=180)
    at.session_state["store"] = store
    at.run()
    assert _exceptions(at) == []
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "built-in rules" in text and case["ref"] in text and "Decided by: rules" in text
