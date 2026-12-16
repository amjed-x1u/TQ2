"""Serving code = training code. The fixture holds the first 1,500 time-ordered QR-Sim DZ payments with the
training features and the xgboost score. Replaying them through the engine must reproduce both.
"""
import csv
import os

import pytest

from qtrust.engine import QRSimEngine
from qtrust.features import build_features
from qtrust.history import HistoryStore
from qtrust.xgb import XGBTreeModel
from qtrust import config

FIXTURE = os.path.join(config.ROOT, "tests", "fixtures", "qrsim_parity.csv")
REL_TOL = 1e-5  # float32 rounding in the features (observed worst case about 6e-8)


def _rows():
    with open(FIXTURE, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _raw(row):
    return {
        "amount": float(row["amount"]), "category": row["category"], "t": int(row["t_epoch"]),
        "payer_id": row["payer_id"], "receiver_id": row["receiver_id"], "device_id": row["device_id"],
        "device_age_days": float(row["device_age_days"]), "payer_balance_dzd": float(row["payer_balance_dzd"]),
        "payer_wilaya": int(row["payer_wilaya"]), "receiver_wilaya": int(row["receiver_wilaya"]),
        "is_p2p": row["is_p2p"] == "1", "receiver_registered_merchant": row["receiver_registered_merchant"] == "1",
        "receiver_account_age_days": float(row["receiver_account_age_days"]), "qr_signed": row["qr_signed"] == "1",
        "qr_signature_valid": row["qr_signature_valid"] == "1", "qr_label_match": row["qr_label_match"] == "1",
    }


@pytest.fixture(scope="module")
def replay():
    """Replay every fixture row in order: score it, check it, then commit it (as production does)."""
    engine = QRSimEngine(history=HistoryStore(":memory:", salt="parity"))
    checked = []
    for row in _rows():
        tx = engine.validate(_raw(row))
        values, _named = build_features(tx, engine.history, engine.meta)
        margin = engine.model.margin(values)
        checked.append((row, values, margin))
        engine.commit(tx)
    return checked


def test_fixture_is_present_and_large_enough():
    assert os.path.exists(FIXTURE)
    assert len(_rows()) == 1500


def test_all_24_features_match_training(replay):
    names = QRSimEngine(history=HistoryStore(":memory:")).meta["features"]
    worst = 0.0
    for row, values, _ in replay:
        for name, value in zip(names, values):
            expected = float(row[f"f_{name}"])
            diff = abs(value - expected) / max(1.0, abs(expected))
            worst = max(worst, diff)
            assert diff < REL_TOL, (name, value, expected, row["t_epoch"])
    assert worst < REL_TOL


def test_scorer_matches_xgboost_scores(replay):
    import math
    for row, _values, margin in replay:
        score = 1.0 / (1.0 + math.exp(-margin))
        assert abs(score - float(row["xgb_score"])) < 1e-5


def test_model_file_matches_its_metadata():
    walker = XGBTreeModel(config.MODEL_PATH, config.META_PATH)
    assert walker.feature_names == walker.meta["features"]
    assert len(walker.trees) == walker.meta["best_iteration"] + 1
    assert walker.n_trees_in_file > len(walker.trees)  # early-stopping tail is not used, as in training
