"""Cost of a decision policy in DZD, and thresholds chosen by cost (what-if analysis for a bank).

SYNTHETIC data only (QR-Sim DZ). The fraud amounts come from the data; every other cost is an ASSUMPTION
that the user types in (the page shows them as such). The app's own thresholds are never changed here:
this module only answers "what would these thresholds cost, and which thresholds would cost least?".

Method (same discipline as the model):
  * Scores come from the app's model (qtrust/xgb.py, batch scorer with identical results).
  * Thresholds are chosen on the VALIDATION window (days 63-80). Costs are reported on the TEST window
    (days 81-89), which played no part in the choice.

Cost of one window, for thresholds review_from <= block_from:
  APPROVE  a fraud is missed: the bank loses its amount.
  REVIEW   analyst mode: an analyst checks every case (analyst cost; a legitimate payment is held: friction).
           customer mode: the customer is asked to confirm (confirmation cost). A legitimate customer says
           "yes" with share legit_yes; the rest go to an analyst. A fraud is stopped when the real customer
           says "not me" (share fraud_caught), then an analyst handles it; otherwise the fraud gets through.
  BLOCK    an analyst checks every case; a legitimate payment held is friction. No fraud loss.
  Analysts are assumed to stop every fraud they review. Customer answers are expected values (shares).
"""
import numpy as np
import pandas as pd

from qtrust import config
from qtrust.simulation import GENERATOR_PAYERS, _load_training_module
from qtrust.xgb import XGBTreeModel

VALIDATION_FIRST_DAY, TEST_FIRST_DAY = 63, 81
MODES = ("analyst", "customer")
# Example values for the page's inputs. They are assumptions for the user to replace, not measurements.
DEFAULT_COSTS = {
    "analyst_per_case": 300.0,      # DZD, one analyst check
    "friction_per_hold": 100.0,     # DZD, a legitimate payment held (annoyed customer, lost sale)
    "confirm_per_request": 5.0,     # DZD, one "was this you?" message
    "fraud_caught": 0.5,            # share of REVIEW frauds the real customer reports as "not me"
    "legit_yes": 0.95,              # share of legitimate customers who confirm
}


def load_windows(seed=2026):
    """Validation and test payments with their model scores: columns window, amount, fraud, score."""
    generator = _load_training_module("generate_qrsim_dz")
    features = _load_training_module("features_qrsim")
    raw, _ = generator.generate(seed=int(seed), n_payers=GENERATOR_PAYERS)
    day = raw.t.values // 86400
    cat_med = raw[(day <= 62) & (raw.isFraud == 0)].groupby("category").amount.median().to_dict()
    df, X, _ = features.build(raw, cat_med)
    model = XGBTreeModel(config.MODEL_PATH, config.META_PATH)
    d = df.t.values // 86400
    keep = np.flatnonzero(d >= VALIDATION_FIRST_DAY)
    return pd.DataFrame({
        "window": np.where(d[keep] >= TEST_FIRST_DAY, "test", "validation"),
        "amount": df.amount.values[keep].astype(float),
        "fraud": df.isFraud.values[keep].astype(bool),
        "score": model.scores_batch(X[model.feature_names].values[keep]),
    })


class Window:
    """Prefix sums over payments sorted by score, so any pair of thresholds is evaluated in O(1)."""

    def __init__(self, scores, fraud, amount):
        order = np.argsort(scores, kind="stable")
        self.scores = np.asarray(scores, dtype=float)[order]
        fraud = np.asarray(fraud, dtype=bool)[order]
        amount = np.asarray(amount, dtype=float)[order]
        self.cf = np.concatenate([[0], np.cumsum(fraud)])
        self.cl = np.concatenate([[0], np.cumsum(~fraud)])
        self.ca = np.concatenate([[0.0], np.cumsum(np.where(fraud, amount, 0.0))])
        self.n = len(self.scores)

    def regions(self, review_from, block_from):
        """Fraud count, legitimate count and fraud amount in APPROVE / REVIEW / BLOCK (arrays broadcast)."""
        kr = np.searchsorted(self.scores, review_from, side="left")  # scores below review_from: APPROVE
        kb = np.searchsorted(self.scores, block_from, side="left")
        cf, cl, ca, n = self.cf, self.cl, self.ca, self.n
        return {
            "approve_fraud": cf[kr], "approve_legit": cl[kr], "approve_amount": ca[kr],
            "review_fraud": cf[kb] - cf[kr], "review_legit": cl[kb] - cl[kr], "review_amount": ca[kb] - ca[kr],
            "block_fraud": cf[n] - cf[kb], "block_legit": cl[n] - cl[kb],
        }


def cost(regions, costs, mode):
    """Counts and DZD costs for one mode. Every value is an array (or scalar) like the inputs."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    r = regions
    block_cases = r["block_fraud"] + r["block_legit"]
    review_cases = r["review_fraud"] + r["review_legit"]
    if mode == "analyst":
        confirmations = 0 * review_cases
        review_to_analyst = review_cases
        review_legit_held = r["review_legit"]
        missed = r["approve_fraud"]
        loss = r["approve_amount"]
    else:
        caught, yes = costs["fraud_caught"], costs["legit_yes"]
        confirmations = review_cases
        review_to_analyst = r["review_fraud"] * caught + r["review_legit"] * (1 - yes)
        review_legit_held = r["review_legit"] * (1 - yes)
        missed = r["approve_fraud"] + r["review_fraud"] * (1 - caught)
        loss = r["approve_amount"] + r["review_amount"] * (1 - caught)
    analyst_cases = block_cases + review_to_analyst
    analyst_cost = analyst_cases * costs["analyst_per_case"]
    friction_cost = (r["block_legit"] + review_legit_held) * costs["friction_per_hold"]
    confirm_cost = confirmations * costs["confirm_per_request"]
    return {
        "analyst_cases": analyst_cases, "confirmations": confirmations, "missed_frauds": missed,
        "fraud_loss": loss, "analyst_cost": analyst_cost, "friction_cost": friction_cost,
        "confirm_cost": confirm_cost, "total": loss + analyst_cost + friction_cost + confirm_cost,
    }


def candidate_thresholds(scores, n=160):
    """Threshold candidates: score quantiles (dense at the top, where decisions change) plus the extremes."""
    q = np.concatenate([np.linspace(0.0, 0.9, 40), 1 - np.geomspace(0.1, 1e-4, n)])
    return np.unique(np.concatenate([np.quantile(scores, q), [0.0, 1.0 + 1e-9]]))


def best_thresholds(window, costs, mode, candidates):
    """Pair (review_from, block_from), review_from <= block_from, with the lowest total cost on `window`."""
    r_grid, b_grid = np.meshgrid(candidates, candidates, indexing="ij")
    total = cost(window.regions(r_grid, b_grid), costs, mode)["total"]
    total = np.where(r_grid <= b_grid, total, np.inf)
    i, j = np.unravel_index(np.argmin(total), total.shape)
    return float(candidates[i]), float(candidates[j])


def compare(data, costs, current):
    """The four policies the page shows, chosen on validation and costed on test.

    current: (review_from, block_from) from the model metadata. Returns a list of dicts.
    """
    val = data[data.window == "validation"]
    test = data[data.window == "test"]
    w_val = Window(val.score.values, val.fraud.values, val.amount.values)
    w_test = Window(test.score.values, test.fraud.values, test.amount.values)
    candidates = candidate_thresholds(val.score.values)
    rows = []
    for policy, mode in (("current", "analyst"), ("current", "customer"),
                         ("by_cost", "analyst"), ("by_cost", "customer")):
        thr = current if policy == "current" else best_thresholds(w_val, costs, mode, candidates)
        out = cost(w_test.regions(*thr), costs, mode)
        rows.append({"policy": policy, "mode": mode, "review_from": thr[0], "block_from": thr[1],
                     "frauds_in_test": int(test.fraud.sum()), "payments_in_test": len(test),
                     **{k: float(v) for k, v in out.items()}})
    return rows
