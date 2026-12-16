"""Analyst-away mode: the agent acts only within limits when no analyst is available, and an analyst re-checks."""
import os
from datetime import datetime, timedelta, timezone

import pytest
from streamlit.testing.v1 import AppTest

from qtrust import config
from qtrust.workflow import (AGENT_APPROVED, AGENT_HELD, AWAITING_CUSTOMER, AWAY_APPROVE_MAX_DZD, CONFIRMED_FRAUD,
                             ESCALATED, HOLD_EXPIRED, HOLD_HOURS, LEGITIMATE, OPEN, WAIT_LIMIT_MINUTES,
                             InvalidTransition, agree_with_agent, apply_disposition, away_stats, expire_holds,
                             is_unattended, new_store, recheck_pending, recheck_result, record_assessment,
                             record_away_decision, record_customer_answer)

NOW = datetime(2026, 12, 16, 2, 0, tzinfo=timezone.utc)  # 03:00 in Algiers: nobody on duty


def make_case(store, model_decision="REVIEW", amount=20_000.0):
    result = {"decision": model_decision, "risk_score": {"APPROVE": 0.01, "REVIEW": 0.2, "BLOCK": 0.9}[model_decision],
              "model": {"version": "test"}, "explanation": {"text": "test case"},
              "transaction": {"amount": amount, "payer_balance_dzd": 100_000.0, "device_age_days": 400}}
    return record_assessment(store, result)


def test_unattended_when_off_duty_or_waiting_too_long():
    store = new_store()
    case = make_case(store)
    created = datetime.fromisoformat(case["created_utc"])
    assert is_unattended(case, on_duty=False, now=created)
    assert not is_unattended(case, on_duty=True, now=created + timedelta(minutes=WAIT_LIMIT_MINUTES - 1))
    assert is_unattended(case, on_duty=True, now=created + timedelta(minutes=WAIT_LIMIT_MINUTES + 1))


def test_agent_approves_small_payments_only():
    store = new_store()
    small = make_case(store, amount=AWAY_APPROVE_MAX_DZD)
    big = make_case(store, amount=AWAY_APPROVE_MAX_DZD + 1)
    record_away_decision(store, small["ref"], "APPROVE", ["low risk"], "rules", now=NOW)
    record_away_decision(store, big["ref"], "APPROVE", ["low risk"], "rules", now=NOW)
    assert small["status"] == AGENT_APPROVED and small["away"]["action"] == "approved"
    assert big["status"] == AGENT_HELD and big["away"]["action"] == "held_over_limit"


def test_block_becomes_a_time_limited_hold_never_a_final_block():
    store = new_store()
    case = make_case(store, "BLOCK", amount=5_000)
    record_away_decision(store, case["ref"], "BLOCK", ["new device"], "rules", now=NOW)
    assert case["status"] == AGENT_HELD
    assert case["away"]["hold_until_utc"] == (NOW + timedelta(hours=HOLD_HOURS)).isoformat()
    assert store["audit"][-1]["event"] == "AGENT_AWAY_DECISION"


def test_model_block_is_never_released_by_the_agent_alone():
    store = new_store()
    case = make_case(store, "BLOCK", amount=1_000)
    record_away_decision(store, case["ref"], "APPROVE", ["looks fine"], "claude", now=NOW)
    assert case["status"] == AGENT_HELD


def test_review_goes_to_the_customer_and_a_confirmation_releases_it():
    store = new_store()
    case = make_case(store, "REVIEW")
    record_away_decision(store, case["ref"], "REVIEW", ["unsure"], "rules", now=NOW)
    assert case["status"] == AWAITING_CUSTOMER and case["away"]["action"] == "asked_customer"
    record_customer_answer(store, case["ref"], "confirmed")
    assert case["away"]["recheck"] == "pending"  # still re-checked by an analyst later


def test_customer_not_me_leaves_the_case_to_an_analyst():
    store = new_store()
    case = make_case(store, "REVIEW")
    case["customer"] = {"answer": "denied", "asked_utc": None, "answered_utc": None}
    record_away_decision(store, case["ref"], "APPROVE", ["low risk"], "rules", now=NOW)
    assert case["status"] == OPEN and case["away"]["action"] == "left_for_analyst"
    assert recheck_pending(store) == []


def test_only_open_cases_can_get_an_away_decision():
    store = new_store()
    case = make_case(store)
    apply_disposition(store, case["ref"], LEGITIMATE)
    with pytest.raises(InvalidTransition):
        record_away_decision(store, case["ref"], "APPROVE", [], "rules", now=NOW)


def test_expired_hold_cancels_the_payment_and_stays_reviewable():
    store = new_store()
    case = make_case(store, "BLOCK", amount=5_000)
    record_away_decision(store, case["ref"], "BLOCK", [], "rules", now=NOW)
    assert expire_holds(store, now=NOW + timedelta(hours=HOLD_HOURS - 1)) == []
    assert expire_holds(store, now=NOW + timedelta(hours=HOLD_HOURS)) == [case]
    assert case["status"] == HOLD_EXPIRED and store["audit"][-1]["event"] == "HOLD_EXPIRED"
    apply_disposition(store, case["ref"], CONFIRMED_FRAUD)  # an analyst can still record the outcome
    assert case["away"]["recheck"] == "agreed"


@pytest.mark.parametrize("away_action,analyst_action,expected", [
    ("approved", LEGITIMATE, "agreed"), ("approved", CONFIRMED_FRAUD, "overridden"),
    ("approved", ESCALATED, "overridden"), ("held", CONFIRMED_FRAUD, "agreed"), ("held", ESCALATED, "agreed"),
    ("held", LEGITIMATE, "overridden"), ("asked_customer", LEGITIMATE, "overridden"),
])
def test_recheck_result(away_action, analyst_action, expected):
    assert recheck_result(away_action, analyst_action) == expected


def test_analyst_recheck_agree_and_override_are_counted():
    store = new_store()
    a = make_case(store, amount=1_000)
    b = make_case(store, "BLOCK", amount=1_000)
    c = make_case(store, "BLOCK", amount=1_000)
    record_away_decision(store, a["ref"], "APPROVE", [], "rules", now=NOW)
    record_away_decision(store, b["ref"], "BLOCK", [], "rules", now=NOW)
    record_away_decision(store, c["ref"], "BLOCK", [], "rules", now=NOW)
    assert [x["ref"] for x in recheck_pending(store)] == [a["ref"], b["ref"], c["ref"]]
    agree_with_agent(store, a["ref"])
    apply_disposition(store, b["ref"], LEGITIMATE)      # the hold was a false alarm
    assert a["status"] == AGENT_APPROVED                # agreeing changes nothing for the customer
    assert away_stats(store) == {"pending": 1, "agreed": 1, "overridden": 1, "total": 3}
    with pytest.raises(InvalidTransition):
        agree_with_agent(store, a["ref"])               # already re-checked


def test_audit_line_holds_no_amount():
    store = new_store()
    case = make_case(store, amount=12_345)
    record_away_decision(store, case["ref"], "APPROVE", [], "rules", now=NOW)
    assert "12345" not in str(store["audit"][-1]) and "12,345" not in str(store["audit"][-1])


# ---- review queue page ----

def _queue_page(on_duty, allowed=True, cases=()):
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "review_queue.py"), default_timeout=180)
    store = new_store()
    for decision, amount in cases:
        make_case(store, decision, amount)
    at.session_state["store"] = store
    at.session_state["analyst_on_duty"] = on_duty
    at.session_state["away_allowed"] = allowed
    return at.run(), store


def test_page_with_analyst_on_duty_leaves_new_cases_alone():
    at, store = _queue_page(True, cases=[("BLOCK", 5_000)])
    assert not at.exception
    assert all(c["status"] == OPEN for c in store["cases"].values())


def test_page_without_analyst_lets_the_agent_act_and_asks_for_recheck():
    at, store = _queue_page(False, cases=[("BLOCK", 5_000), ("REVIEW", 2_000)])
    assert not at.exception
    statuses = sorted(c["status"] for c in store["cases"].values())
    assert OPEN not in statuses
    assert any("Re-check the agent" in m.value for m in at.markdown)


def test_page_with_the_off_switch_lets_cases_wait():
    at, store = _queue_page(False, allowed=False, cases=[("BLOCK", 5_000)])
    assert not at.exception
    assert all(c["status"] == OPEN for c in store["cases"].values())
