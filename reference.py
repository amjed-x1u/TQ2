"""Scored synthetic payments from QR-Sim DZ, shared by the mule-network check and the analyst assistant.

The data is regenerated from the generator's seed (the same data the model was trained on), the model's own
features are built, and every payment from `first_day` on is scored with the trained model. Nothing here
changes the model, the thresholds or the features: it only reads them.

Columns of the frame: day, t, payer, receiver, receiver_kind (merchant, person, mule, fake_merchant: the
generator's ground truth), amount, fraud, scenario, score, plus the model features used below.
"""
from functools import lru_cache

import numpy as np
import pandas as pd

from qtrust import config
from qtrust.simulation import GENERATOR_PAYERS, _load_training_module
from qtrust.xgb import XGBTreeModel

DAY = 86400
TRAIN_LAST_DAY, VALIDATION_FIRST_DAY, TEST_FIRST_DAY = 62, 63, 81
SCENARIOS = {0: "none", 1: "qr_replaced", 2: "wrong_beneficiary", 3: "social_engineering",
             4: "account_takeover", 5: "fake_merchant"}
KEPT_FEATURES = ("device_new", "receiver_new_for_payer", "receiver_registered_merchant", "amount_to_balance")


def receiver_kinds(receiver, meta):
    """Ground-truth kind of each receiver id, from the generator's id ranges."""
    m, p, q = meta["merchants"], meta["people"], meta["mules"]
    r = np.asarray(receiver)
    return np.select([r < m, r < m + p, r < m + p + q], ["merchant", "person", "mule"], "fake_merchant")


@lru_cache(maxsize=2)
def load(seed=2026, first_day=VALIDATION_FIRST_DAY - 14):
    """(frame, X, feature_names) for payments on or after `first_day`. About 20 s the first time."""
    generator = _load_training_module("generate_qrsim_dz")
    features = _load_training_module("features_qrsim")
    raw, meta = generator.generate(seed=int(seed), n_payers=GENERATOR_PAYERS)
    day = raw.t.values // DAY
    cat_med = raw[(day <= TRAIN_LAST_DAY) & (raw.isFraud == 0)].groupby("category").amount.median().to_dict()
    df, X, _ = features.build(raw, cat_med)
    model = XGBTreeModel(config.MODEL_PATH, config.META_PATH)
    d = df.t.values // DAY
    keep = np.flatnonzero(d >= first_day)
    Xk = X[model.feature_names].values[keep].astype(np.float32)
    frame = pd.DataFrame({
        "day": d[keep].astype(np.int32),
        "t": df.t.values[keep],
        "payer": df.payer.values[keep],
        "receiver": df.receiver.values[keep],
        "receiver_kind": receiver_kinds(df.receiver.values[keep], meta),
        "amount": df.amount.values[keep].astype(float),
        "fraud": df.isFraud.values[keep].astype(bool),
        "scenario": df.scenario.values[keep].astype(np.int8),
        "score": model.scores_batch(Xk),
    })
    for name in KEPT_FEATURES:
        frame[name] = X[name].values[keep]
    return frame, Xk, tuple(model.feature_names)
