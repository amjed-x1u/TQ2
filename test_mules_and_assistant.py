"""Mule-network check (option 5) and analyst assistant (option 6)."""
import json
import os
import re
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from qtrust import assistant, mules

RF = 0.02  # a review threshold for the hand-made data


def _frame():
    """Day 10 is scored against days 0-9. R1: a mule (5 new payers, high scores). R2: a busy shop
    (5 payers, all regulars, low scores). R3: one person."""
    rows = []
    for i in range(5):
        rows.append(dict(day=3 + i, payer=f"v{i}", receiver="R1", receiver_kind="mule", amount=9000.0, fraud=True,
                         score=0.6, receiver_new_for_payer=1, scenario=3))
        rows.append(dict(day=3 + i, payer=f"c{i}", receiver="R2", receiver_kind="merchant", amount=800.0,
                         fraud=False, score=0.005, receiver_new_for_payer=0, scenario=0))
    rows.append(dict(day=5, payer="x", receiver="R3", receiver_kind="person", amount=2000.0, fraud=False,
                     score=0.01, receiver_new_for_payer=1, scenario=0))
    # day 10: one more payment to each; the one to R1 is a fraud the model approved
    rows.append(dict(day=10, payer="v9", receiver="R1", receiver_kind="mule", amount=7000.0, fraud=True,
                     score=0.01, receiver_new_for_payer=1, scenario=3))
    rows.append(dict(day=10, payer="c9", receiver="R2", receiver_kind="merchant", amount=700.0, fraud=False,
                     score=0.004, receiver_new_for_payer=0, scenario=0))
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ mule network
def test_receiver_features_by_hand():
    feats = mules.receiver_features(_frame(), 10, RF)
    assert feats.loc["R1", "payers"] == 5 and feats.loc["R1", "first_time"] == 1.0
    assert feats.loc["R1", "flagged"] == 5 and feats.loc["R2", "flagged"] == 0
    assert feats.loc["R2", "first_time"] == 0.0 and feats.loc["R3", "payers"] == 1


def test_features_only_use_the_days_before():
    feats = mules.receiver_features(_frame(), 10, RF)
    assert feats.loc["R1", "payments"] == 5  # the day-10 payment is not counted in day 10's list


def test_watch_list_and_its_value_by_hand():
    frame = _frame()
    rule = mules.Rule(min_payers=3, min_first_time=0.9, min_mean_score=0.2)
    feats = mules.receiver_features(frame, 10, RF)
    assert list(feats.index[mules.watched(feats, rule)]) == ["R1"]
    table = mules.daily_tables(frame, [10], RF)
    out = mules.evaluate(table, rule, RF)
    assert out["held"] == 1 and out["held_fraud"] == 1 and out["held_legit"] == 0
    assert out["extra_caught"] == 1 and out["approved_fraud"] == 1 and out["extra_amount"] == 7000.0


def test_account_quality_by_hand():
    frame = _frame()
    feats = {10: mules.receiver_features(frame, 10, RF)}
    loose = mules.account_quality(feats, mules.Rule(1, 0.0, 0.0))  # every receiver is watched
    assert loose["watched_per_day"] == 3 and loose["precision"] == pytest.approx(1 / 3)
    assert loose["recall"] == 1.0 and loose["accounts_found"] == 1


def test_choose_rule_respects_the_precision_bar():
    frame = _frame()
    feats = {10: mules.receiver_features(frame, 10, RF)}
    table = mules.daily_tables(frame, [10], RF)
    rule = mules.choose_rule(feats, table, RF, min_precision=0.95)
    assert rule is not None and mules.account_quality(feats, rule)["precision"] >= 0.95
    assert mules.choose_rule(feats, table, RF, crowd_only=True, min_precision=0.95).min_mean_score == 0.0


def test_mule_study_on_the_real_data():
    out = mules.study(0.02057332545518875)
    main = out["rules"]["crowd_model"]
    assert main is not None
    # the bar is applied on validation; on test the list must still be mostly right and find most accounts
    assert main["validation_precision"] >= mules.MIN_PRECISION
    assert main["accounts"]["precision"] > 0.8 and main["accounts"]["recall"] > 0.5
    assert main["payments"]["legit_share"] < 0.01
    assert out["model_missed_to_real_shops"] <= out["model_missed"]
    assert set(out["watch_list"].columns) >= {"receiver", "payers", "first_time", "mean_score", "kind"}


# ------------------------------------------------------------------ analyst assistant
NAMES = ("a", "b")


def _index():
    data = np.array([[0.0, 0.0]] * 6 + [[10.0, 10.0]] * 6)
    return {"names": NAMES, "centre": np.zeros(2), "spread": np.ones(2), "data": data,
            "fraud": np.array([False] * 6 + [True] * 6), "scenario": np.array([0] * 6 + [4] * 6)}


def test_similar_finds_the_nearest_payments():
    sim = assistant.similar({"a": 9.5, "b": 10.2}, k=5, index=_index())
    assert sim == {"n": 5, "fraud": 5, "share": 1.0, "top_scenario": "account_takeover"}
    sim = assistant.similar({"a": 0.1, "b": None}, k=5, index=_index())  # a missing value counts as -1
    assert sim["fraud"] == 0 and sim["top_scenario"] is None


def test_similar_without_features_is_none():
    assert assistant.similar({}, index=_index()) is None
    assert assistant.similar({"a": 1.0}, index=_index()) is None


def _case(**over):
    case = {"ref": "Q-1", "decision": "REVIEW", "risk_score": 0.0423, "status": "OPEN",
            "features": {"device_new": 1, "amount_to_balance": 0.8, "receiver_new_for_payer": 1,
                         "receiver_new_payers_24h": 0, "payer_tx_count_1h": 0, "amount_to_payer_mean": 1.0,
                         "is_night": 0},
            "transaction": {"amount": 48000.0, "payer_balance_dzd": 60000.0, "is_p2p": True,
                            "device_age_days": 0.0, "receiver_account_age_days": 12.0, "qr_signed": True,
                            "qr_signature_valid": True, "qr_label_match": True}}
    case.update(over)
    return case


def test_checks_follow_the_case_facts():
    assert assistant.checks(_case()) == ["device", "balance", "new_receiver", "young_account"]
    shop = _case(features={}, transaction={"is_p2p": False, "device_age_days": 400, "receiver_account_age_days": 900,
                                           "qr_signed": True, "qr_signature_valid": False, "qr_label_match": True})
    assert assistant.checks(shop) == ["qr_signature"]
    quiet = _case(features={}, transaction={"device_age_days": 400, "receiver_account_age_days": 900})
    assert assistant.checks(quiet) == ["none"]


@pytest.mark.parametrize("share,expected", [(0.9, "fraud"), (0.6, "fraud"), (0.3, "unclear"), (0.05, "legit")])
def test_lean(share, expected):
    assert assistant.lean({"share": share}) == expected
    assert assistant.lean(None) == "unknown"


@pytest.mark.parametrize("lang", ["en", "fr", "ar"])
def test_draft_note_has_no_amounts_or_ids(lang):
    case = _case()
    advice = assistant.advise(case, lang, index=_index_for_case())
    note = advice["note"]
    assert "48000" not in note and "60000" not in note and "Q-1" not in note
    numbers = set(re.findall(r"\d+(?:\.\d+)?", note))
    assert numbers <= {"0.0423", str(advice["similar"]["fraud"]), str(advice["similar"]["n"])}
    assert "asst." not in note  # every piece is translated


def _index_for_case():
    names = tuple(_case()["features"])
    data = np.zeros((60, len(names)))
    return {"names": names, "centre": np.zeros(len(names)), "spread": np.ones(len(names)), "data": data,
            "fraud": np.array([True] * 30 + [False] * 30), "scenario": np.array([4] * 30 + [0] * 30)}


def _fake_client(payload=None, stop_reason="end_turn", error=None):
    def create(**kwargs):
        create.kwargs = kwargs
        if error:
            raise error
        return SimpleNamespace(stop_reason=stop_reason,
                               content=[SimpleNamespace(type="text", text=json.dumps(payload or {}))])
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))), create


def test_claude_note_is_used_and_gets_no_amounts():
    case = _case()
    client, create = _fake_client({"note": "Model says REVIEW (score 0.0423); 30 of 50 similar payments were fraud."})
    advice = assistant.advise_with_engine(case, "en", engine="claude", client=client, index=_index_for_case())
    assert advice["source"] == "claude" and "30 of 50" in advice["note"]
    sent = create.kwargs["messages"][0]["content"]
    assert "48000" not in sent and "60000" not in sent and "Q-1" not in sent
    assert create.kwargs["model"] == "claude-opus-5-5" and create.kwargs["fallbacks"] == "default"


@pytest.mark.parametrize("client_args", [dict(error=RuntimeError("down")), dict(stop_reason="refusal"),
                                         dict(payload={"note": ""}),
                                         dict(payload={"note": "The customer sent 48000 DZD."})])
def test_claude_failures_keep_the_rule_note(client_args):
    case = _case()
    client, _ = _fake_client(**client_args)
    advice = assistant.advise_with_engine(case, "en", engine="claude", client=client, index=_index_for_case())
    assert advice["source"].startswith("rules (Claude unavailable")
    assert advice["note"] == assistant.advise(case, "en", index=_index_for_case())["note"]


def test_cases_keep_the_model_inputs_but_the_audit_log_does_not(engine, base_tx):
    from qtrust.workflow import record_assessment
    store = {"cases": {}, "audit": []}
    case = record_assessment(store, engine.assess(engine.validate(base_tx)))
    assert set(case["features"]) == set(engine.meta["features"])
    assert "features" not in store["audit"][-1]


def test_review_queue_assistant_fills_the_reason(engine, base_tx, monkeypatch, tmp_path):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    from qtrust import config
    from qtrust.workflow import record_assessment
    monkeypatch.setattr(config, "DECISION_LOG_PATH", str(tmp_path / "log.jsonl"))
    risky = dict(base_tx, amount=48000.0, is_p2p=True, category="p2p", receiver_registered_merchant=False,
                 receiver_account_age_days=5.0, device_age_days=0.0, t=base_tx["t"] - 12 * 3600)
    store = {"cases": {}, "audit": []}
    case = record_assessment(store, engine.assess(engine.validate(risky)))
    assert case["decision"] != "APPROVE"
    fixed = {"similar": {"n": 50, "fraud": 46, "share": 0.92, "top_scenario": "account_takeover"},
             "checks": ["device", "balance"], "lean": "fraud", "note": "Model decision BLOCK. Draft.",
             "source": "rules"}
    monkeypatch.setattr(assistant, "advise_with_engine", lambda *a, **k: fixed)
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "review_queue.py"), default_timeout=180)
    at.session_state["store"] = store
    at.run()
    at.button(key=f"assist_{case['ref']}").click().run()
    assert not at.exception
    assert any("46" in m.value for m in at.markdown)
    at.button(key=f"use_note_{case['ref']}").click().run()
    assert at.text_area(key=f"reason_{case['ref']}").value == "Model decision BLOCK. Draft."
    assert case["status"] == "OPEN"  # the assistant never decides
