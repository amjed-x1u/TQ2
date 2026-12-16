"""Check before you pay (customer checklist), customer confirmation for REVIEW cases, and the cost page maths."""
import json
import os

import numpy as np
import pytest

from qtrust import config, costs
from qtrust.qr.pipeline import DEMO_PAYER_CONTEXT, assess_qr
from qtrust.qr.registry import MerchantRegistry
from qtrust.qr.scenarios import forged_sticker
from qtrust.qr.static import issue_static
from qtrust.qr.ui import safety_checklist
from qtrust.workflow import (AWAITING_CUSTOMER, CONFIRMED_FRAUD, CUSTOMER_CONFIRMED, OPEN,
                             InvalidAction, InvalidTransition, apply_disposition, ask_customer, customer_cases,
                             new_store, queue, record_agent_decision, record_assessment, record_customer_answer)
from qtrust.xgb import XGBTreeModel

M1, M2 = "MER-DZ-0001", "MER-DZ-0002"


# ------------------------------------------------------------------ option 1: check before you pay
@pytest.fixture(scope="module")
def qr_env(service):
    return service, MerchantRegistry()


def _pay(env, text, expected=M1, amount=850.0):
    engine, registry = env
    return assess_qr(engine, registry, text=text, payer_context=DEMO_PAYER_CONTEXT,
                     expected_merchant_id=expected, amount=amount, payment_ref="PAYTEST01")


def _states(rows):
    return {r["id"]: r["status"] for r in rows}


def test_genuine_sticker_passes_every_check(qr_env):
    _, text = issue_static(qr_env[1], M1)
    result = _pay(qr_env, text)
    states = _states(safety_checklist(result, "en"))
    assert result["combined"]["action"] == "APPROVE"
    assert states == {"genuine": "pass", "registered": "pass", "intended": "pass", "fresh": "pass", "risk": "pass"}
    assert [r["id"] for r in safety_checklist(result)] == ["genuine", "registered", "intended", "fresh", "risk"]


def test_fake_sticker_fails_genuine_and_cannot_be_paid(qr_env):
    text = forged_sticker(qr_env[1], M1)
    result = _pay(qr_env, text)
    states = _states(safety_checklist(result, "en"))
    assert states["genuine"] == "fail"
    assert states["registered"] == "fail"  # the account is not the shop's registered account
    assert result["combined"]["action"] != "APPROVE"


def test_swapped_sticker_fails_the_shop_you_chose(qr_env):
    _, text = issue_static(qr_env[1], M2)  # a real sticker of ANOTHER shop
    states = _states(safety_checklist(_pay(qr_env, text, expected=M1), "en"))
    assert states["intended"] == "fail"
    assert states["genuine"] == "pass"


@pytest.mark.parametrize("lang", ["en", "fr", "ar"])
def test_checklist_is_translated(qr_env, lang):
    _, text = issue_static(qr_env[1], M1)
    for row in safety_checklist(_pay(qr_env, text), lang):
        assert row["label"] and row["detail"] and not row["label"].startswith("chk.")


# ------------------------------------------------------------------ option 2: ask the customer first
def _case(store, decision="REVIEW"):
    result = {"decision": decision, "risk_score": 0.1, "model": {"version": "t"},
              "explanation": {"text": "x"}, "transaction": {"amount": 1000.0}}
    return record_assessment(store, result)


def test_review_case_goes_to_customer_and_yes_releases_it():
    store = new_store()
    case = _case(store)
    ask_customer(store, case["ref"])
    assert case["status"] == AWAITING_CUSTOMER and case not in queue(store)
    assert case in customer_cases(store)
    record_customer_answer(store, case["ref"], "confirmed")
    assert case["status"] == CUSTOMER_CONFIRMED
    assert [e["event"] for e in store["audit"]] == ["ASSESSED", "CUSTOMER_ASKED", "CUSTOMER_CONFIRMED"]
    apply_disposition(store, case["ref"], CONFIRMED_FRAUD)  # an analyst can still override
    assert case["status"] == CONFIRMED_FRAUD


def test_not_me_goes_first_in_the_analyst_queue():
    store = new_store()
    older = _case(store)
    denied = _case(store)
    newest = _case(store)
    ask_customer(store, denied["ref"])
    record_customer_answer(store, denied["ref"], "denied")
    assert denied["status"] == OPEN
    assert queue(store)[0] is denied
    assert {c["ref"] for c in queue(store)} == {older["ref"], denied["ref"], newest["ref"]}


def test_no_answer_goes_back_to_an_analyst():
    store = new_store()
    case = _case(store)
    ask_customer(store, case["ref"])
    record_customer_answer(store, case["ref"], "no_answer")
    assert case["status"] == OPEN and case in queue(store)


def test_block_cases_never_go_to_the_customer():
    store = new_store()
    case = _case(store, "BLOCK")
    with pytest.raises(InvalidTransition):
        ask_customer(store, case["ref"])
    assert len(store["audit"]) == 1


def test_customer_cannot_be_asked_twice_or_answer_twice():
    store = new_store()
    case = _case(store)
    ask_customer(store, case["ref"])
    record_customer_answer(store, case["ref"], "no_answer")
    with pytest.raises(InvalidTransition):
        ask_customer(store, case["ref"])
    with pytest.raises(InvalidTransition):
        record_customer_answer(store, case["ref"], "confirmed")
    with pytest.raises(InvalidAction):
        record_customer_answer(store, case["ref"], "maybe")


def test_agent_never_decides_a_case_the_customer_denied():
    store = new_store()
    case = _case(store)
    ask_customer(store, case["ref"])
    record_customer_answer(store, case["ref"], "denied")
    record_agent_decision(store, case["ref"], "APPROVE", ["r"], "rules", "agent")
    assert case["status"] == OPEN and case["agent"]["applied"] is False


def test_customer_audit_lines_hold_no_amounts():
    store = new_store()
    case = _case(store)
    ask_customer(store, case["ref"])
    record_customer_answer(store, case["ref"], "denied")
    for line in store["audit"]:
        assert "1000" not in json.dumps(line)


def test_review_queue_customer_mode_sends_review_cases(tmp_path, monkeypatch):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(config, "DECISION_LOG_PATH", str(tmp_path / "log.jsonl"))
    store = new_store()
    review, block = _case(store, "REVIEW"), _case(store, "BLOCK")
    for c in (review, block):
        c["transaction"].update(payer_balance_dzd=5000.0, device_age_days=3.0)
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "review_queue.py"), default_timeout=180)
    at.session_state["store"] = store
    at.session_state["review_mode"] = "customer"
    at.run()
    assert not at.exception
    assert review["status"] == AWAITING_CUSTOMER
    assert block["status"] == OPEN


# ------------------------------------------------------------------ option 3: costs
def test_batch_scorer_matches_the_single_scorer():
    model = XGBTreeModel(config.MODEL_PATH, config.META_PATH)
    rng = np.random.default_rng(7)
    X = rng.normal(size=(300, len(model.feature_names))) * 3
    X[::17, 2] = np.nan
    single = np.array([model.score(list(row)) for row in X])
    assert np.array_equal(single, model.scores_batch(X))


def _toy():
    scores = np.array([0.01, 0.02, 0.10, 0.30, 0.60, 0.90])
    fraud = np.array([False, True, False, True, False, True])
    amount = np.array([100.0, 200.0, 300.0, 400.0, 500.0, 600.0])
    return costs.Window(scores, fraud, amount)


C = {"analyst_per_case": 10.0, "friction_per_hold": 1.0, "confirm_per_request": 0.5, "fraud_caught": 0.5,
     "legit_yes": 0.8}


def test_cost_analyst_mode_by_hand():
    out = costs.cost(_toy().regions(0.05, 0.5), C, "analyst")
    # APPROVE: 0.01 legit, 0.02 fraud (200 lost). REVIEW: 0.10 legit, 0.30 fraud. BLOCK: 0.60 legit, 0.90 fraud.
    assert out["fraud_loss"] == 200 and out["missed_frauds"] == 1
    assert out["analyst_cases"] == 4 and out["analyst_cost"] == 40
    assert out["friction_cost"] == 2 and out["confirm_cost"] == 0
    assert out["total"] == 242


def test_cost_customer_mode_by_hand():
    out = costs.cost(_toy().regions(0.05, 0.5), C, "customer")
    assert out["confirmations"] == 2 and out["confirm_cost"] == 1
    assert out["missed_frauds"] == pytest.approx(1.5)            # half of the REVIEW fraud gets through
    assert out["fraud_loss"] == pytest.approx(200 + 0.5 * 400)
    assert out["analyst_cases"] == pytest.approx(2 + 0.5 + 0.2)  # BLOCK + reported fraud + unconfirmed legit
    assert out["friction_cost"] == pytest.approx(1 + 0.2)


def test_best_thresholds_beats_or_equals_every_candidate():
    w = _toy()
    cand = np.array([0.0, 0.015, 0.05, 0.2, 0.5, 0.95, 1.1])
    r, b = costs.best_thresholds(w, C, "analyst", cand)
    best = costs.cost(w.regions(r, b), C, "analyst")["total"]
    for x in cand:
        for y in cand:
            if x <= y:
                assert best <= costs.cost(w.regions(x, y), C, "analyst")["total"] + 1e-9
    with pytest.raises(ValueError):
        costs.cost(w.regions(r, b), C, "robot")


def test_compare_reports_test_window_with_current_thresholds():
    rng = np.random.default_rng(3)
    n = 4000
    fraud = rng.random(n) < 0.08
    import pandas as pd
    data = pd.DataFrame({"window": np.where(np.arange(n) % 3 == 0, "test", "validation"),
                         "amount": rng.uniform(100, 5000, n), "fraud": fraud,
                         "score": np.clip(np.where(fraud, rng.beta(5, 2, n), rng.beta(1, 12, n)), 0, 1)})
    rows = costs.compare(data, costs.DEFAULT_COSTS, (0.02, 0.47))
    assert [(r["policy"], r["mode"]) for r in rows] == [("current", "analyst"), ("current", "customer"),
                                                       ("by_cost", "analyst"), ("by_cost", "customer")]
    assert rows[0]["review_from"] == 0.02 and rows[0]["payments_in_test"] == int((data.window == "test").sum())
    assert all(r["review_from"] <= r["block_from"] for r in rows)
