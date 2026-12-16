"""Community scam reports and the payer's daily safety limit (ideas adapted from Algerian apps and open projects)."""
import os

import pytest
from streamlit.testing.v1 import AppTest

from qtrust import community, config, limits, scam
from qtrust.community import ReportStore

DAY = 86400
NOW = 1797328800
SAFE = {"amount": 850.0, "balance": 200000.0, "payee_verified": True, "receiver_account_age_days": 900}


# ------------------------------------------------------------------ reports
def test_one_report_per_customer_and_merchant():
    store = ReportStore(":memory:", salt="t")
    assert store.report("MER-1", "PAYER-A", "asked_code", now=NOW)
    assert not store.report("MER-1", "PAYER-A", "other", now=NOW)  # a second report by the same person
    assert store.report("MER-2", "PAYER-A", "other", now=NOW)
    assert store.count("MER-1", now=NOW) == 1


def test_reporter_is_stored_only_as_a_hash():
    store = ReportStore(":memory:", salt="t")
    store.report("MER-1", "PAYER-SECRET-77", "other", now=NOW)
    dump = "\n".join(store._db.iterdump())
    assert "PAYER-SECRET-77" not in dump


def test_reports_count_only_inside_the_window_and_flag_from_warn_at():
    store = ReportStore(":memory:", salt="t")
    store.report("MER-1", "old", "other", now=NOW - (community.WINDOW_DAYS + 1) * DAY)
    for i in range(community.WARN_AT - 1):
        store.report("MER-1", f"p{i}", "swapped_sticker", now=NOW)
    assert store.count("MER-1", now=NOW) == community.WARN_AT - 1 and not store.flagged("MER-1", now=NOW)
    store.report("MER-1", "last", "wrong_name", now=NOW)
    assert store.flagged("MER-1", now=NOW)


def test_dismissed_reports_stop_counting_and_confirmed_ones_stay():
    store = ReportStore(":memory:", salt="t")
    for i in range(3):
        store.report("MER-1", f"p{i}", "asked_code", now=NOW)
        store.report("MER-2", f"p{i}", "asked_code", now=NOW)
    assert store.resolve("MER-1", "dismissed") == 3 and store.count("MER-1", now=NOW) == 0
    store.resolve("MER-2", "confirmed")
    assert store.count("MER-2", now=NOW) == 3
    rows = {r["merchant_id"]: r for r in store.summary(now=NOW)}
    assert rows["MER-1"]["status"] == "dismissed" and rows["MER-2"]["status"] == "confirmed"
    assert rows["MER-2"]["reasons"] == {"asked_code": 3}


def test_bad_report_input_is_refused():
    store = ReportStore(":memory:", salt="t")
    with pytest.raises(ValueError):
        store.report("MER-1", "p", "aliens")
    with pytest.raises(ValueError):
        store.report("", "p", "other")
    with pytest.raises(ValueError):
        store.resolve("MER-1", "maybe")


def test_reports_warn_the_payer_even_when_shopping_but_never_stop_alone():
    out = scam.assess("shop_here", dict(SAFE, community_reports=community.WARN_AT))
    assert out == {"level": "caution", "patterns": ["community_reports"]}
    assert scam.assess("shop_here", dict(SAFE, community_reports=community.WARN_AT - 1))["level"] == "none"
    # with a risky story, two signals make a stop
    assert scam.assess("online_seller", dict(SAFE, community_reports=9))["level"] == "stop"


# ------------------------------------------------------------------ daily limit
def test_lowering_applies_at_once_and_raising_waits():
    state = limits.new_state(50_000)
    assert limits.set_limit(state, 20_000, NOW) == "applied" and limits.current_limit(state, NOW) == 20_000
    assert limits.set_limit(state, 100_000, NOW) == "pending"
    assert limits.current_limit(state, NOW + 3600) == 20_000
    assert limits.current_limit(state, NOW + limits.RAISE_DELAY_HOURS * 3600) == 100_000
    assert state["pending"] is None


def test_a_lower_limit_cancels_a_pending_raise():
    state = limits.new_state(50_000)
    limits.set_limit(state, 200_000, NOW)
    limits.set_limit(state, 30_000, NOW + 60)
    assert state["pending"] is None and limits.current_limit(state, NOW + 2 * DAY) == 30_000


def test_limit_counts_the_last_24_hours():
    state = limits.new_state(50_000)
    limits.record(state, 30_000, NOW - DAY - 1)  # older than a day: not counted
    limits.record(state, 30_000, NOW - 3600)
    assert limits.check(state, 20_000, NOW) == {"ok": True, "limit": 50_000, "spent": 30_000, "left": 20_000}
    assert not limits.check(state, 20_001, NOW)["ok"]
    limits.record(state, 1_000, NOW)
    assert [a for _, a in state["spent"]] == [30_000, 1_000]  # recording drops payments older than a day


@pytest.mark.parametrize("value", [limits.MIN_LIMIT_DZD - 1, limits.MAX_LIMIT_DZD + 1])
def test_limit_bounds(value):
    with pytest.raises(ValueError):
        limits.set_limit(limits.new_state(), value, NOW)


# ------------------------------------------------------------------ pages
@pytest.fixture()
def clean_reports():
    from ui.common import get_reports
    get_reports().clear()
    yield get_reports()
    get_reports().clear()


def _checked_customer_page(amount=850.0, limit=None):
    from qtrust.qr.registry import MerchantRegistry
    from qtrust.qr.static import issue_static
    _, sticker = issue_static(MerchantRegistry(), "MER-DZ-0001")
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "customer_qr.py"), default_timeout=180)
    if limit is not None:
        at.session_state["cust_limits"] = limits.new_state(limit)
    at.run()
    at.text_area(key="cust_qr_text").set_value(sticker)
    at.number_input(key="cust_amount").set_value(amount)
    at.button(key="cust_check").click().run()
    return at


def test_customer_page_refuses_a_payment_over_the_daily_limit(clean_reports):
    at = _checked_customer_page(amount=5_000.0, limit=2_000.0)
    assert not at.exception
    assert at.button(key="cust_confirm").disabled
    assert any("over your daily limit" in e.value for e in at.error)


def test_customer_report_counts_once_and_warns_the_next_payer(clean_reports):
    at = _checked_customer_page()
    at.button(key=[b.key for b in at.button if b.key and "rep_form_" in b.key][0]).click().run()
    assert not at.exception and clean_reports.count("MER-DZ-0001") == 1
    for i in range(community.WARN_AT - 1):
        clean_reports.report("MER-DZ-0001", f"other-{i}", "swapped_sticker")
    at = _checked_customer_page()
    assert any("Other customers reported this code" in m.value for m in at.markdown)
    assert not at.button(key="cust_confirm").disabled  # a caution, never a block


def test_merchant_and_analyst_pages_show_reports(clean_reports):
    for i in range(community.WARN_AT):
        clean_reports.report("MER-DZ-0001", f"p{i}", "swapped_sticker")
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "merchant_selfcheck.py"), default_timeout=180)
    at.session_state["merch_shop"] = "MER-DZ-0001"
    at.run()
    assert not at.exception and any("reported your QR code" in e.value for e in at.error)
    an = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "analyst_qr.py"), default_timeout=180).run()
    assert not an.exception
    an.button(key="rep_dismissed_MER-DZ-0001").click().run()
    assert not an.exception and clean_reports.count("MER-DZ-0001") == 0
