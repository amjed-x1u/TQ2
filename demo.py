"""Demonstration scenarios for the C1 review (hard cases). Synthetic, fictional identifiers only.

Scenario A, clear case: a burst of small payments from a NEW phone to a NEW, unregistered receiver
                        with an unsigned QR code.
Scenario B, hard case:  the same burst from a new phone, but to a REGISTERED, SIGNED shop the payer has
                        paid before. Legitimate people do this too (several coffees in one morning), so the
                        model should not be certain. The point of the demo is the analyst's view, not a verdict.

A scenario returns one row per payment with the decision and the reasons. Each payment is scored first and
then committed to the history, as it would be in production.
"""
from qtrust.engine import QRSimEngine

HOUR = 3600
DEMO_PAYER = "DEMO-PAYER-01"


def _seed_history(engine, now, payer_id=DEMO_PAYER, receiver_id="MER-DZ-0001", days=30):
    """Thirty earlier, normal payments at the payer's usual shop, from the payer's usual phone."""
    for i in range(days):
        tx = engine.validate({
            "amount": 850 + (i * 7) % 60, "category": "grocery", "t": now - (days - i) * 86400,
            "payer_id": payer_id, "receiver_id": receiver_id, "device_id": "usual-phone",
            "device_age_days": 400, "payer_balance_dzd": 60000, "payer_wilaya": 16, "receiver_wilaya": 16,
            "receiver_registered_merchant": True, "receiver_account_age_days": 900,
            "qr_signed": True, "qr_signature_valid": True, "qr_label_match": True})
        engine.commit(tx)


def hard_case(engine, scenario="A", now=None, payer_id=DEMO_PAYER):
    """Run scenario 'A' (clear) or 'B' (hard) on the engine's history. Returns a list of payment results."""
    if scenario not in ("A", "B"):
        raise ValueError("scenario must be 'A' or 'B'")
    if now is None:
        now = 1767225600 + 2 * HOUR  # 2026-01-01 02:00 UTC (demo clock)
    if scenario == "B" and engine.history.payer_state(payer_id, now)["prev_count"] == 0:
        _seed_history(engine, now, payer_id)
    amounts = [350, 420, 380, 510, 290, 460]
    results = []
    for k, amount in enumerate(amounts):
        t = now + k * 120  # one payment every two minutes
        if scenario == "A":
            raw = {"amount": amount, "category": "transport", "t": t, "payer_id": payer_id,
                   "receiver_id": "SHOP-NEW-0001", "device_id": "new-phone", "device_age_days": 0,
                   "payer_balance_dzd": 60000, "payer_wilaya": 16, "receiver_wilaya": 31,
                   "receiver_registered_merchant": False, "receiver_account_age_days": 3,
                   "qr_signed": False, "qr_signature_valid": False, "qr_label_match": False}
        else:
            raw = {"amount": amount, "category": "grocery", "t": t, "payer_id": payer_id,
                   "receiver_id": "MER-DZ-0001", "device_id": "new-phone", "device_age_days": 0,
                   "payer_balance_dzd": 60000, "payer_wilaya": 16, "receiver_wilaya": 16,
                   "receiver_registered_merchant": True, "receiver_account_age_days": 900,
                   "qr_signed": True, "qr_signature_valid": True, "qr_label_match": True}
        tx = engine.validate(raw)
        res = engine.assess(tx)
        engine.commit(tx)
        results.append({"n": k + 1, "amount_dzd": amount, "decision": res["decision"],
                        "risk_score": res["risk_score"], "reasons": res["reasons"], "result": res})
    return results
