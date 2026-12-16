"""Privacy: balance bands with logged reveals, retention purge, erasure of one customer, the demo-salt check."""
import os

import pytest
from streamlit.testing.v1 import AppTest

from qtrust import config, privacy
from qtrust.history import HistoryStore
from qtrust.workflow import new_store, record_assessment

DAY = 86400
T0 = 1797328800


def case_in(store, balance=73_210.0):
    result = {"decision": "REVIEW", "risk_score": 0.2, "model": {"version": "test"}, "explanation": {"text": "x"},
              "transaction": {"amount": 4_000.0, "payer_balance_dzd": balance, "device_age_days": 300}}
    return record_assessment(store, result)


@pytest.mark.parametrize("amount,band", [
    (0, (0, 10_000)), (9_999.99, (0, 10_000)), (10_000, (10_000, 50_000)), (73_210, (50_000, 100_000)),
    (999_999, (500_000, 1_000_000)), (5_000_000, (1_000_000, None)), (-5, (0, 10_000)),
])
def test_balance_band(amount, band):
    assert privacy.balance_band(amount) == band


def test_reveal_needs_a_reason_and_logs_the_field_not_the_value():
    store = new_store()
    case = case_in(store)
    with pytest.raises(privacy.PrivacyError):
        privacy.record_reveal(store, case["ref"], "balance", "   ")
    entry = privacy.record_reveal(store, case["ref"], "balance", "customer disputes the payment")
    assert entry["event"] == privacy.REVEAL_EVENT and entry["field"] == "balance"
    assert "73210" not in str(entry) and "73,210" not in str(entry)
    assert case["revealed"] == ["balance"] and privacy.reveals(store) == [entry]
    with pytest.raises(privacy.PrivacyError):
        privacy.record_reveal(store, case["ref"], "balance", "x" * (privacy.MAX_REVEAL_REASON + 1))


def _history():
    h = HistoryStore(":memory:", salt="privacy-test")
    h.commit("PAYER-A", "SHOP-1", "phone-a", T0 - 400 * DAY, 1_000, 10)
    h.commit("PAYER-A", "SHOP-1", "phone-a", T0 - 5 * DAY, 2_000, 10)
    h.commit("PAYER-B", "PAYER-A", "phone-b", T0 - 2 * DAY, 3_000, 50)  # A also appears as a receiver
    h.commit("PAYER-B", "SHOP-1", "phone-b", T0 - 1 * DAY, 500, 50)
    return h


def test_purge_deletes_only_payments_older_than_the_cutoff():
    h = _history()
    assert h.oldest() == T0 - 400 * DAY
    gone = h.purge_before(T0 - 180 * DAY)
    assert gone == {"payments": 1, "devices": 1}
    assert h.counts() == {"payments": 3, "devices": 1}
    assert h.payer_state("PAYER-A", T0)["prev_count"] == 1
    assert h.oldest() == T0 - 5 * DAY


def test_forget_erases_a_customer_as_payer_and_as_receiver():
    h = _history()
    gone = h.forget("PAYER-A")
    assert gone == {"payments": 3, "devices": 1}
    assert h.payer_state("PAYER-A", T0)["prev_count"] == 0
    assert h.receiver_state("PAYER-A", T0)["prev_count"] == 0
    assert h.payer_state("PAYER-B", T0)["prev_count"] == 1  # B's payment to the shop stays
    assert h.forget("NOBODY") == {"payments": 0, "devices": 0}


def test_retention_cutoff_uses_the_period(monkeypatch):
    from datetime import datetime, timezone
    now = datetime.fromtimestamp(T0, timezone.utc)
    assert privacy.retention_cutoff(now, days=30) == T0 - 30 * DAY
    monkeypatch.setattr(privacy, "RETENTION_DAYS", 90)
    assert privacy.retention_cutoff(now) == T0 - 90 * DAY


def test_demo_salt_check(monkeypatch):
    monkeypatch.delenv(config.HISTORY_SALT_ENV, raising=False)
    assert privacy.using_demo_salt()
    monkeypatch.setenv(config.HISTORY_SALT_ENV, "a-real-secret")
    assert not privacy.using_demo_salt()


def test_erasure_log_line_has_no_identifier():
    entry = privacy.data_entry("CUSTOMER_ERASED", 3, "request 2026-114")
    assert entry["rows"] == 3 and entry["ref"] == "-" and "PAYER" not in str(entry)


# ---- pages ----

def _page(name, **state):
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", name), default_timeout=180)
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def test_review_queue_shows_a_band_until_revealed():
    store = new_store()
    case = case_in(store)
    at = _page("review_queue.py", store=store)
    assert not at.exception
    shown = [m.value for m in at.metric]
    assert any("50,000" in v and "100,000" in v for v in shown) and not any("73,210" in v for v in shown)
    at.text_input(key=f"reveal_reason_{case['ref']}").input("customer called about this payment")
    at.button[[b.label for b in at.button].index("Show and log")].click().run()
    assert not at.exception
    assert any("73,210" in m.value for m in at.metric)
    assert privacy.reveals(store)[0]["reason"] == "customer called about this payment"


def test_privacy_page_renders_and_erases(monkeypatch):
    at = _page("privacy.py")
    assert not at.exception
    assert any("demonstration secret" in w.value for w in at.warning)
    at.text_input(key="pv_erase_id").input("NOBODY-XYZ")
    at.text_input(key="pv_erase_reason").input("request 1")
    at.checkbox(key="pv_erase_sure").check()
    at.button[[b.label for b in at.button].index("Erase this customer")].click().run()
    assert not at.exception
    assert any("Nothing to erase" in i.value for i in at.info)
    assert at.session_state["store"]["audit"][-1]["event"] == "CUSTOMER_ERASED"


def test_privacy_page_refuses_erase_without_confirmation():
    at = _page("privacy.py")
    at.text_input(key="pv_erase_id").input("SOMEONE")
    at.button[[b.label for b in at.button].index("Erase this customer")].click().run()
    assert any("tick the box" in e.value for e in at.error)
    assert at.session_state["store"]["audit"] == []
