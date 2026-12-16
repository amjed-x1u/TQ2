"""Two-threshold decision policy (C1 requirement: approve, review, block) and plain-language reasons.

    risk score <  review_from                 -> APPROVE   (payment may continue)
    review_from <= risk score < block_from    -> REVIEW    (candidate case for an analyst)
    risk score >= block_from                  -> BLOCK     (strongest recommendation: hold, analyst decides)

Both thresholds are chosen on the VALIDATION window of the QR-Sim training run (never on the test window).
The system only recommends. A BLOCK is a recommendation to hold the payment until an analyst decides; the
prototype never moves money. A REVIEW or BLOCK is never, by itself, a fraud finding. Only an analyst
disposition ("confirmed fraud" or "legitimate") records an outcome (qtrust/workflow.py).
"""
import math

DECISIONS = ("APPROVE", "REVIEW", "BLOCK")


class TwoThresholdPolicy:
    def __init__(self, review_from, block_from, **meta):
        self.review_from = float(review_from)
        self.block_from = float(block_from)
        if not 0 < self.review_from < self.block_from < 1:
            raise ValueError("thresholds must satisfy 0 < review_from < block_from < 1")
        self.meta = meta

    def decide(self, score):
        if score >= self.block_from:
            return "BLOCK"
        if score >= self.review_from:
            return "REVIEW"
        return "APPROVE"

    def describe(self):
        return {
            "review_from": self.review_from,
            "block_from": self.block_from,
            "levels": {
                "APPROVE": f"risk score < {self.review_from:.6g}",
                "REVIEW": f"{self.review_from:.6g} <= risk score < {self.block_from:.6g}",
                "BLOCK": f"risk score >= {self.block_from:.6g}",
            },
            "chosen_on": self.meta.get("chosen_on", "validation window"),
        }


def _days(seconds_log):
    return math.expm1(seconds_log)


def describe_signal(feature, value, named, tx):
    """One plain-language sentence for an analyst, or a generic fallback. `value` is the feature value."""
    v = value
    if feature == "amount_to_category_median":
        return f"The amount is {v:.1f} times the usual amount for this kind of shop."
    if feature == "amount_to_balance":
        return f"The amount is {v * 100:.0f}% of the payer's account balance."
    if feature == "amount_to_payer_mean":
        return (f"The amount is {v:.1f} times this payer's usual amount." if v > 0
                else "This payer has no earlier payments to compare the amount with.")
    if feature == "payer_prev_count":
        return f"The payer has only {int(v)} earlier payments in the history."
    if feature == "payer_tx_count_1h":
        return f"The payer made {int(v)} earlier payments in the last hour."
    if feature == "payer_tx_count_24h":
        return f"The payer made {int(v)} earlier payments in the last 24 hours."
    if feature == "payer_minutes_since_last":
        return (f"The payment comes {v:.0f} minutes after the payer's previous payment." if v >= 0
                else "This is the first payment in the history for this payer.")
    if feature == "device_new":
        return "The payment comes from a device less than one day old."
    if feature == "device_age_days":
        return ("The device is less than one day old." if v < 1 else f"The device is {v:.0f} days old.")
    if feature == "hour":
        return f"The payment is made at {int(v):02d}:00 local time."
    if feature == "receiver_prev_count":
        return f"The receiver has {int(v)} earlier payments in the history."
    if feature == "is_night":
        return "The payment is made between midnight and 6 a.m."
    if feature == "is_weekend":
        return "The payment is made on a Friday or Saturday."
    if feature == "is_p2p":
        return ("This is a person-to-person transfer, not a payment to a shop." if v else
                "This is a payment to a shop, not a person-to-person transfer.")
    if feature == "receiver_registered_merchant":
        return "The receiver is not a registered merchant."
    if feature == "receiver_account_age_log":
        return f"The receiver account is new ({_days(v):.0f} days old)."
    if feature == "receiver_new_for_payer":
        return "The payer has never paid this receiver before."
    if feature == "receiver_tx_count_24h":
        return f"The receiver got {int(v)} payments in the last 24 hours."
    if feature == "receiver_new_payers_24h":
        return f"{int(v)} new payers paid this receiver in the last 24 hours."
    if feature == "same_wilaya":
        return "The payer and the receiver are in different wilayas." if v == 0 else "Same wilaya."
    if feature == "qr_signed":
        return "The QR code is not signed by the merchant." if v == 0 else "The QR code is signed."
    if feature == "qr_signature_valid":
        return "The QR signature could not be verified." if v == 0 else "The QR signature is valid."
    if feature == "qr_label_match":
        return "The shop name on the QR does not match the registry." if v == 0 else "The shop name matches."
    return f"{feature.replace('_', ' ')} = {v:g}."


def reasons(contributions, named, tx, limit=3):
    """Top `limit` signals that pushed the risk UP, most influential first."""
    pushing = sorted(((c, f) for f, c in contributions.items() if c > 0), reverse=True)
    out = []
    for c, f in pushing[:limit]:
        out.append({"feature": f, "value": named[f], "contribution": round(c, 6),
                    "text": describe_signal(f, named[f], named, tx)})
    return out
