"""Model simulation: decisions follow the model's thresholds and the counts add up. Uses synthetic data only."""
import pytest

from qtrust import config
from qtrust.simulation import binary_metrics, run

pytest.importorskip("xgboost", reason="training data generator needs the project venv")


@pytest.fixture(scope="module")
def result():
    return run(300, 7)


def test_counts_cover_every_payment(result):
    assert sum(result["counts"].values()) == len(result["rows"]) == 300


def test_every_decision_follows_the_model_thresholds(result):
    rows = result["rows"]
    for _, r in rows.iterrows():
        if r.score >= result["block_from"]:
            assert r.decision == "BLOCK"
        elif r.score >= result["review_from"]:
            assert r.decision == "REVIEW"
        else:
            assert r.decision == "APPROVE"


def test_thresholds_come_from_the_model_metadata(result):
    import json
    with open(config.META_PATH, encoding="utf-8") as f:
        meta = json.load(f)
    assert result["review_from"] == meta["policy"]["review_from"]
    assert result["block_from"] == meta["policy"]["block_from"]


def test_metrics_are_consistent_with_the_rows(result):
    m = result["metrics_review_or_block"]
    assert m["TP"] + m["FP"] + m["FN"] + m["TN"] == 300
    assert m["TP"] + m["FN"] == int(result["rows"].synthetic_fraud.sum())


def test_block_only_metrics_use_block_decisions_only(result):
    rows = result["rows"]
    m = binary_metrics(rows.synthetic_fraud.values, (rows.decision == "BLOCK").values)
    assert m == result["metrics_block_only"]


def test_same_seed_gives_same_results():
    a, b = run(100, 11), run(100, 11)
    assert a["rows"].equals(b["rows"])
