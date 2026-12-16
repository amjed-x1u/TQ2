"""Mule-network check: look at the RECEIVER across many payers, not at one payment.

The risk model scores one payment from one payer's side. A mule account looks ordinary from that side; what
gives it away is the crowd: many different payers, most of them paying it for the first time, and payments
that the model already finds a little odd. This check builds a watch list of receivers each day from the
last WINDOW_DAYS days of payments, with no fraud labels:

    payers          distinct payers who paid the receiver
    first_time      share of those payments that were the payer's first to this receiver
    mean_score      average model score of the payments it received
    flagged         payments the model sent to REVIEW or BLOCK

A rule (minimum payers, first-time share and mean score) is chosen on the validation days and measured on the
test days, against the generator's ground truth (which receivers are mule or fake-merchant accounts). Next
day's payments to a watched receiver would be held for review. The model, its thresholds and its features
are unchanged; this is a second, separate check.
"""
from dataclasses import dataclass, asdict
from functools import lru_cache

import numpy as np
import pandas as pd

from qtrust import reference

WINDOW_DAYS = 14
FRAUD_KINDS = ("mule", "fake_merchant")
GRID_PAYERS = (2, 3, 4, 5, 8, 12)
GRID_FIRST_TIME = (0.0, 0.5, 0.7, 0.9, 0.95)
GRID_MEAN_SCORE = (0.01, 0.02, 0.05, 0.1, 0.2, 0.3)
LEGIT_BUDGET = 0.002  # at most 0.2 % of legitimate payments held because of the watch list


@dataclass(frozen=True)
class Rule:
    min_payers: int
    min_first_time: float
    min_mean_score: float


def receiver_features(frame, day, review_from, window=WINDOW_DAYS):
    """Network features of every receiver paid in the `window` days before `day` (labels are not used)."""
    past = frame[(frame.day >= day - window) & (frame.day < day)]
    g = past.assign(flag=past.score >= review_from).groupby("receiver")
    out = pd.DataFrame({
        "payers": g.payer.nunique(),
        "payments": g.size(),
        "first_time": g.receiver_new_for_payer.mean(),
        "mean_score": g.score.mean(),
        "flagged": g.flag.sum(),
        "amount": g.amount.sum(),
        "kind": g.receiver_kind.first(),
    })
    out.index.name = "receiver"
    return out


def watched(features, rule):
    """Boolean Series: receivers on the watch list under `rule`."""
    return ((features.payers >= rule.min_payers) & (features.first_time >= rule.min_first_time)
            & (features.mean_score >= rule.min_mean_score))


def daily_tables(frame, days, review_from):
    """For each day: that day's payments joined with their receiver's features from the days before."""
    out = []
    for day in days:
        feats = receiver_features(frame, day, review_from)
        today = frame[frame.day == day]
        out.append(today.join(feats[["payers", "first_time", "mean_score"]], on="receiver"))
    return pd.concat(out, ignore_index=True)


def evaluate(table, rule, review_from):
    """What the watch list adds to the model on these payments."""
    on = ((table.payers >= rule.min_payers) & (table.first_time >= rule.min_first_time)
          & (table.mean_score >= rule.min_mean_score)).fillna(False).to_numpy(bool)
    fraud = table.fraud.to_numpy(bool)
    approved = table.score.to_numpy() < review_from
    legit_total = int((~fraud).sum())
    approved_fraud = int((fraud & approved).sum())
    return {
        "held": int(on.sum()),
        "held_fraud": int((on & fraud).sum()),
        "held_legit": int((on & ~fraud).sum()),
        "legit_share": float((on & ~fraud).sum() / legit_total) if legit_total else 0.0,
        "extra_caught": int((on & fraud & approved).sum()),       # frauds the model approved
        "approved_fraud": approved_fraud,
        "extra_share": float((on & fraud & approved).sum() / approved_fraud) if approved_fraud else 0.0,
        "extra_amount": float(table.amount.to_numpy()[on & fraud & approved].sum()),
    }


MIN_PRECISION = 0.95  # at least 95 % of watched accounts must really be mule or fake-merchant accounts
# Without the model's scores, the crowd alone is noisier: the bar is set lower, and the page says so.
RULE_BARS = {"crowd_model": {"min_precision": MIN_PRECISION, "legit_budget": LEGIT_BUDGET},
             "crowd_only": {"min_precision": 0.85, "legit_budget": 0.01}}


def daily_features(frame, days, review_from):
    """Receiver features for each day (computed once, reused for every rule)."""
    return {day: receiver_features(frame, day, review_from) for day in days}


def account_quality(feats_by_day, rule):
    """Receiver level: watched accounts per day, share that really were mule or fake-merchant accounts, and
    share of the fraud accounts active in those days that were on the list at least once."""
    watched_total = true_total = 0
    caught, active = set(), set()
    for feats in feats_by_day.values():
        on = watched(feats, rule)
        is_fraud = feats.kind.isin(FRAUD_KINDS)
        watched_total += int(on.sum())
        true_total += int((on & is_fraud).sum())
        caught |= set(feats.index[on & is_fraud])
        active |= set(feats.index[is_fraud])
    return {"watched_per_day": watched_total / max(len(feats_by_day), 1),
            "true_per_day": true_total / max(len(feats_by_day), 1),
            "precision": true_total / watched_total if watched_total else 0.0,
            "recall": len(caught) / len(active) if active else 0.0,
            "accounts_found": len(caught), "accounts_active": len(active)}


def choose_rule(feats_by_day, table, review_from, crowd_only=False, min_precision=MIN_PRECISION,
                legit_budget=LEGIT_BUDGET):
    """The grid rule that finds the most real mule accounts per day while at least `min_precision` of the
    watched accounts are real and at most `legit_budget` of legitimate payments would be held.
    crowd_only: ignore the model's scores (mean_score threshold 0), so quiet mules are not missed by design."""
    best, best_key = None, None
    for p in GRID_PAYERS:
        for f in GRID_FIRST_TIME:
            for s in ((0.0,) if crowd_only else GRID_MEAN_SCORE):
                rule = Rule(p, f, s)
                q = account_quality(feats_by_day, rule)
                if q["precision"] < min_precision:
                    continue
                if evaluate(table, rule, review_from)["legit_share"] > legit_budget:
                    continue
                key = (q["true_per_day"], -q["watched_per_day"])
                if best_key is None or key > best_key:
                    best, best_key = rule, key
    return best


@lru_cache(maxsize=2)
def study(review_from, seed=2026):
    """Choose each rule on validation days, measure it on test days. All numbers come from the data."""
    frame, _, _ = reference.load(seed)
    val_days = range(reference.VALIDATION_FIRST_DAY, reference.TEST_FIRST_DAY)
    test_days = range(reference.TEST_FIRST_DAY, int(frame.day.max()) + 1)
    val_feats, test_feats = daily_features(frame, val_days, review_from), daily_features(frame, test_days, review_from)
    val, test = daily_tables(frame, val_days, review_from), daily_tables(frame, test_days, review_from)
    test_fraud = frame[(frame.day >= reference.TEST_FIRST_DAY) & frame.fraud]
    missed = test_fraud[test_fraud.score < review_from]
    out = {"rules": {}, "last_day": test_days[-1],
           "model_missed": int(len(missed)),
           "model_missed_to_real_shops": int(missed.receiver_kind.isin(("merchant", "person")).sum())}
    for name, crowd_only in (("crowd_model", False), ("crowd_only", True)):
        bar = RULE_BARS[name]
        rule = choose_rule(val_feats, val, review_from, crowd_only=crowd_only, **bar)
        if rule is None:
            out["rules"][name] = None
            continue
        payments = evaluate(test, rule, review_from)
        to_fraud_accounts = int(test.receiver_kind.isin(FRAUD_KINDS).sum())
        out["rules"][name] = {
            "rule": asdict(rule),
            "bar": bar,
            "validation_precision": account_quality(val_feats, rule)["precision"],
            "accounts": account_quality(test_feats, rule),
            "payments": payments,
            # payments to mule / fake accounts that arrived when the account was already on the list
            "after_listing_share": payments["held_fraud"] / to_fraud_accounts if to_fraud_accounts else 0.0,
        }
    rule = out["rules"]["crowd_model"] and Rule(**out["rules"]["crowd_model"]["rule"])
    if rule:
        feats = test_feats[test_days[-1]]
        out["watch_list"] = feats[watched(feats, rule)].sort_values(["payers", "mean_score"],
                                                                    ascending=False).reset_index()
    return out


def incoming(receiver, seed=2026):
    """All payments to one receiver in the loaded period (for the chart)."""
    frame, _, _ = reference.load(seed)
    return frame[frame.receiver == receiver][["day", "t", "amount", "score", "fraud"]]
