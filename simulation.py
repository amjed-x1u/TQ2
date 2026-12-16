"""Model simulation: score synthetic payments with the app's own model and compare with the synthetic labels.

SYNTHETIC data only (QR-Sim DZ, training/generate_qrsim_dz.py). The payments come from the TEST window
(days 81-89), which training never used. Labels are the generator's known truth, so the results show how
well the model learns the generator's rules. They are not evidence of accuracy on real payments.

Scoring uses qtrust/xgb.py (the same pure-Python scorer the app uses) and the thresholds in the model metadata.
"""
import importlib.util
import json
import os

import numpy as np
import pandas as pd

from qtrust import config
from qtrust.policy import TwoThresholdPolicy
from qtrust.xgb import XGBTreeModel

TRAINING_DIR = os.path.join(config.ROOT, "training")
GENERATOR_PAYERS = 40000  # same size as the project's QR-Sim DZ dataset
TEST_FIRST_DAY = 81


def _load_training_module(name):
    """training/ is not a package, so its modules are loaded by file path."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(TRAINING_DIR, f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def binary_metrics(y, flagged):
    """Confusion counts and accuracy, precision, recall, F1. Positive = fraud; flagged = predicted positive."""
    y = np.asarray(y).astype(bool)
    flagged = np.asarray(flagged).astype(bool)
    tp = int(np.sum(flagged & y))
    fp = int(np.sum(flagged & ~y))
    fn = int(np.sum(~flagged & y))
    tn = int(np.sum(~flagged & ~y))
    n = tp + fp + fn + tn
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "n": n,
            "accuracy": (tp + tn) / n if n else 0.0,
            "precision": precision, "recall": recall, "f1": f1}


def run(n_samples, seed):
    """Simulate n_samples payments from the test window with the given generator seed.

    Returns a dict with: rows (DataFrame), counts (decision -> count), metrics_review_or_block, metrics_block_only.
    """
    generator = _load_training_module("generate_qrsim_dz")
    features = _load_training_module("features_qrsim")

    raw, _ = generator.generate(seed=int(seed), n_payers=GENERATOR_PAYERS)
    day = raw.t.values // 86400
    cat_med = raw[(day <= 62) & (raw.isFraud == 0)].groupby("category").amount.median().to_dict()
    df, X, _ = features.build(raw, cat_med)

    with open(config.META_PATH, encoding="utf-8") as f:
        meta = json.load(f)
    feats = meta["features"]
    policy = TwoThresholdPolicy(meta["policy"]["review_from"], meta["policy"]["block_from"])
    model = XGBTreeModel(config.MODEL_PATH, config.META_PATH)

    test_idx = np.flatnonzero((df.t.values // 86400) >= TEST_FIRST_DAY)
    if len(test_idx) == 0:
        raise ValueError("no test-window payments were generated")
    rng = np.random.default_rng(int(seed))
    picked = rng.choice(test_idx, size=min(int(n_samples), len(test_idx)), replace=False)
    picked.sort()

    scores = np.array([model.score(X[feats].iloc[i].tolist()) for i in picked])
    decisions = np.array([policy.decide(s) for s in scores])
    labels = df.isFraud.values[picked].astype(int)

    rows = pd.DataFrame({
        "payment": np.arange(1, len(picked) + 1),
        "amount_dzd": df.amount.values[picked].round(2),
        "category": df.category.values[picked],
        "score": scores,
        "decision": decisions,
        "synthetic_fraud": labels,
    })
    counts = {d: int((decisions == d).sum()) for d in ("APPROVE", "REVIEW", "BLOCK")}
    return {
        "rows": rows,
        "counts": counts,
        "metrics_review_or_block": binary_metrics(labels, decisions != "APPROVE"),
        "metrics_block_only": binary_metrics(labels, decisions == "BLOCK"),
        "review_from": policy.review_from,
        "block_from": policy.block_from,
    }
