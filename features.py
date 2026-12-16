"""Feature builder for the QR-Sim model (24 features, all known BEFORE the payment).

The definitions are the ones used in training (training/features_qrsim.py). History features count
only earlier, committed payments (qtrust/history.py). The fraud label and the scenario are never inputs.

Input transaction (validated by qtrust.engine.validate):
    amount, category, t (Unix seconds), payer_id, receiver_id, device_id, device_age_days,
    payer_balance_dzd, payer_wilaya, receiver_wilaya, is_p2p, receiver_registered_merchant,
    receiver_account_age_days, qr_signed, qr_signature_valid, qr_label_match
"""
import math
from datetime import datetime, timedelta, timezone

from qtrust.history import DAY

ALGIERS = timezone(timedelta(hours=1))  # Algeria: UTC+1, no daylight saving time
QR_FEATURES = ("qr_signed", "qr_signature_valid", "qr_label_match")
GRAPH_FEATURES = ("r_payments_7d", "r_new_payers_7d", "r_first_time_share_7d", "r_repeat_share_all",
                  "p_new_receivers_24h")  # model v2; see training/graph_candidate.py


def build_features(tx, history, meta):
    """Return (values, named) where values follows meta['features'] order and named is a dict."""
    t = int(tx["t"])
    amount = float(tx["amount"])
    medians = meta["category_median_train"]
    ps = history.payer_state(tx["payer_id"], t)
    rs = history.receiver_state(tx["receiver_id"], t)

    # device age: the age the device reports at its first sight, then it grows with time
    first = history.device_first(tx["payer_id"], tx["device_id"])
    if first is None:
        device_age = float(tx["device_age_days"])
    else:
        first_ts, age_at_first = first
        device_age = age_at_first + (t - first_ts) / DAY

    local = datetime.fromtimestamp(t, tz=ALGIERS)
    hour = local.hour
    prev_n = ps["prev_count"]
    named = {
        "amount_log": math.log1p(amount),
        "amount_to_category_median": amount / float(medians[tx["category"]]),
        "amount_to_balance": amount / max(float(tx["payer_balance_dzd"]), 1.0),
        "amount_to_payer_mean": (amount / max(ps["prev_amount_sum"] / prev_n, 1e-9)) if prev_n > 0 else -1.0,
        "payer_prev_count": float(prev_n),
        "payer_tx_count_1h": float(ps["count_1h"]),
        "payer_tx_count_24h": float(ps["count_24h"]),
        "payer_minutes_since_last": -1.0 if ps["last_ts"] is None else (t - ps["last_ts"]) / 60.0,
        "device_age_days": device_age,
        "device_new": 1.0 if device_age < 1 else 0.0,
        "hour": float(hour),
        "is_night": 1.0 if hour < 6 else 0.0,
        "is_weekend": 1.0 if local.weekday() in (4, 5) else 0.0,  # Friday and Saturday in Algeria
        "is_p2p": 1.0 if tx["is_p2p"] else 0.0,
        "receiver_registered_merchant": 1.0 if tx["receiver_registered_merchant"] else 0.0,
        "receiver_account_age_log": math.log1p(float(tx["receiver_account_age_days"])),
        "receiver_new_for_payer": 0.0 if history.pair_seen(tx["payer_id"], tx["receiver_id"]) else 1.0,
        "receiver_prev_count": float(rs["prev_count"]),
        "receiver_tx_count_24h": float(rs["count_24h"]),
        "receiver_new_payers_24h": float(rs["new_payers_24h"]),
        "same_wilaya": 1.0 if int(tx["payer_wilaya"]) == int(tx["receiver_wilaya"]) else 0.0,
        "qr_signed": 1.0 if tx["qr_signed"] else 0.0,
        "qr_signature_valid": 1.0 if tx["qr_signature_valid"] else 0.0,
        "qr_label_match": 1.0 if tx["qr_label_match"] else 0.0,
    }
    if any(f in meta["features"] for f in GRAPH_FEATURES):
        # Model v2 only: graph features. Earlier payments only; the current payment is not committed yet.
        rg = history.receiver_graph(tx["receiver_id"], t)
        c7 = rg["count_window"]
        named["r_payments_7d"] = float(c7)
        named["r_new_payers_7d"] = float(rg["new_payers_window"])
        named["r_first_time_share_7d"] = rg["new_payers_window"] / c7 if c7 > 0 else -1.0
        n_all = rg["count_all"]
        named["r_repeat_share_all"] = 1.0 - rg["new_payers_all"] / n_all if n_all > 0 else -1.0
        named["p_new_receivers_24h"] = float(history.payer_new_receivers(tx["payer_id"], t))
    values = [named[f] for f in meta["features"]]
    return values, named
