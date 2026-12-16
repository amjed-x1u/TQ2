"""The evaluation report (reports/qrsim/evaluation.json) must agree with the model metadata and add up.

These checks do not re-train anything. They guard the numbers the app and the README show.
"""
import json
import os

import pytest

from qtrust import config

REPORT = os.path.join(config.REPORTS_DIR, "qrsim", "evaluation.json")


@pytest.fixture(scope="module")
def ev():
    if not os.path.exists(REPORT):
        pytest.skip("reports/qrsim/evaluation.json not generated (run training/evaluate_qrsim.py)")
    with open(REPORT, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def meta():
    with open(config.META_PATH, encoding="utf-8") as f:
        return json.load(f)


def test_thresholds_match_the_metadata(ev, meta):
    recomputed = ev["thresholds_recomputed_from_validation"]
    assert recomputed["review_from"] == pytest.approx(meta["policy"]["review_from"], abs=1e-9)
    assert recomputed["block_from"] == pytest.approx(meta["policy"]["block_from"], abs=1e-9)


def test_serving_scorer_agrees_with_xgboost(ev):
    assert ev["scorer_parity_vs_xgboost"]["max_abs_score_difference"] < 1e-5


def test_c1_rows_add_up(ev):
    rows = {r["decision"]: r for r in ev["c1_decisions_test"]}
    approve, review, block = rows["APPROVE"], rows["REVIEW"], rows["BLOCK"]
    flagged = rows["FLAGGED (REVIEW+BLOCK)"]
    assert flagged["payments"] == review["payments"] + block["payments"]
    assert flagged["fraud"] == review["fraud"] + block["fraud"]
    assert approve["payments"] + flagged["payments"] == approve["payments"] + review["payments"] + block["payments"]
    assert approve["fraud"] == rows["MISSED FRAUD (APPROVE, fraud)"]["fraud"]


def test_fraud_and_false_alarms_are_counted_separately(ev):
    rows = {r["decision"]: r for r in ev["c1_decisions_test"]}
    flagged = rows["FLAGGED (REVIEW+BLOCK)"]
    assert flagged["fraud"] + flagged["legitimate"] == flagged["payments"]


def test_simulated_dispositions_are_labelled_and_consistent(ev):
    sim = ev["simulated_dispositions_test"]
    assert sim["simulated"] is True
    assert sim["analyst_marks_fraud"] + sim["analyst_marks_legitimate"] == sim["flagged_for_review_or_block"]
    assert sim["of_which_truly_fraud"] <= sim["analyst_marks_fraud"]
    assert "Not real analyst work" in sim["note"]
