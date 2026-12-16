"""Stress test: fraud patterns the training generator never produced, run through the app's real engine.

The model was trained on QR-Sim DZ, whose fraud follows the generator's rules. Its test scores therefore show
how well it learned those rules. This module asks a harder question: what happens with fraud written outside
the generator? Each pattern below was written for this test, not taken from training/generate_qrsim_dz.py.
Teammates can add their own on the page ("design your own pattern"), which is the real point: patterns the
model's authors did not think of.

How a pattern runs (nothing is scored by hand):
  1. A fresh engine with an empty in-memory history (no real data is touched).
  2. For each simulated payer: a normal history of earlier shop payments from their usual phone.
  3. The pattern's payments are validated and assessed by QRSimEngine (features, model, thresholds), and
     committed to the history in order, so bursts are seen by the velocity features.
Results are the engine's own decisions. A low catch rate is a finding to report, not an error.
"""
import numpy as np

from qtrust.engine import QRSimEngine
from qtrust.history import HistoryStore

DAY, MINUTE = 86400, 60
BASE_T = 1767225600  # 2026-01-01 00:00 UTC; any fixed time keeps runs repeatable
SHOP_CATEGORIES = ("grocery", "bakery", "cafe", "pharmacy", "restaurant", "fuel", "telecom", "clothes")

# Each pattern: fields are (low, high) ranges sampled per payer. "fraud" says what the pattern represents.
PATTERNS = {
    "control_shopping": dict(fraud=False, device="usual", p2p=False, registered=True, receiver_age=(300, 2000),
                             amount_dzd=(300, 3000), category="shop", hour=(9, 20), burst=1),
    "ato_drain": dict(fraud=True, device="new", p2p=True, registered=False, receiver_age=(1, 20),
                      amount_share=(0.7, 1.0), category="p2p", hour=(0, 23), burst=1),
    "aged_mule": dict(fraud=True, device="usual", p2p=True, registered=False, receiver_age=(200, 900),
                      amount_share=(0.2, 0.4), category="p2p", hour=(9, 21), burst=1),
    "fake_fine": dict(fraud=True, device="usual", p2p=False, registered=False, receiver_age=(10, 60),
                      amount_dzd=(2000, 15000), category="transport", hour=(8, 18), burst=1, qr_signed=False),
    "registered_mule_shop": dict(fraud=True, device="usual", p2p=False, registered=True, receiver_age=(300, 600),
                                 amount_dzd=(15000, 60000), category="electronics", hour=(10, 19), burst=1),
    "slow_drip": dict(fraud=True, device="usual", p2p=True, registered=False, receiver_age=(5, 30),
                      amount_dzd=(1000, 3000), category="p2p", hour=(10, 20), burst=5, gap_minutes=(10, 20)),
    "night_card_testing": dict(fraud=True, device="new", p2p=False, registered=True, receiver_age=(300, 1500),
                               amount_dzd=(200, 800), category="shop", hour=(1, 4), burst=4, gap_minutes=(1, 3)),
}
DEFAULTS = dict(balance=(20000, 150000), history=(5, 20), gap_minutes=(5, 5), qr_signed=True)


def _uniform(rng, lo_hi):
    lo, hi = lo_hi
    return float(lo) if lo == hi else float(rng.uniform(lo, hi))


def _history(engine, rng, payer, device, device_age, n, t_end):
    """n ordinary shop payments over the 30 days before t_end, from the payer's usual phone."""
    times = sorted(int(t_end - rng.uniform(1, 30) * DAY) for _ in range(n))
    for i, ts in enumerate(times):
        tx = engine.validate({
            "amount": round(_uniform(rng, (300, 3000)), 2), "category": str(rng.choice(SHOP_CATEGORIES)), "t": ts,
            "payer_id": payer, "receiver_id": f"SHOP-{int(rng.integers(0, 400))}", "device_id": device,
            "device_age_days": device_age - (t_end - ts) / DAY, "payer_balance_dzd": 80000.0,
            "receiver_registered_merchant": True, "receiver_account_age_days": 900.0,
            "qr_signed": True, "qr_signature_valid": True, "qr_label_match": True})
        engine.commit(tx)


def run_pattern(spec, n=150, seed=2026):
    """Run one pattern for n simulated payers. Returns a dict of counts, shares and the scores."""
    spec = {**DEFAULTS, **spec}
    rng = np.random.default_rng(seed)
    engine = QRSimEngine(history=HistoryStore(":memory:", salt="stress-test"))
    decisions, scores = [], []
    for i in range(int(n)):
        payer = f"STRESS-{seed}-{i}"
        usual_device, usual_age = f"phone-{i}", _uniform(rng, (200, 900))
        day = int(rng.integers(40, 300))
        t0 = BASE_T + day * DAY + int(_uniform(rng, spec["hour"]) * 3600) + int(rng.integers(0, 3600))
        _history(engine, rng, payer, usual_device, usual_age, int(rng.integers(spec["history"][0],
                                                                                 spec["history"][1] + 1)), t0)
        if spec["device"] == "new":
            device, device_age = f"new-phone-{i}", _uniform(rng, (0, 2))
        else:
            device, device_age = usual_device, usual_age
        balance = _uniform(rng, spec["balance"])
        receiver = f"RCV-{seed}-{i}"
        receiver_age = _uniform(rng, spec["receiver_age"])
        category = str(rng.choice(SHOP_CATEGORIES)) if spec["category"] == "shop" else spec["category"]
        ts = t0
        for k in range(int(spec["burst"])):
            if "amount_share" in spec:
                amount = balance * _uniform(rng, spec["amount_share"])
            else:
                amount = _uniform(rng, spec["amount_dzd"])
            amount = round(max(1.0, min(amount, balance)), 2)
            tx = engine.validate({
                "amount": amount, "category": category, "t": int(ts), "payer_id": payer, "receiver_id": receiver,
                "device_id": device, "device_age_days": device_age, "payer_balance_dzd": round(balance, 2),
                "is_p2p": spec["p2p"], "receiver_registered_merchant": spec["registered"],
                "receiver_account_age_days": receiver_age, "qr_signed": spec["qr_signed"],
                "qr_signature_valid": spec["qr_signed"], "qr_label_match": True})
            result = engine.assess(tx)
            decisions.append(result["decision"])
            scores.append(result["risk_score"])
            engine.commit(tx)
            balance = max(balance - amount, 1.0)
            ts += int(_uniform(rng, spec["gap_minutes"]) * MINUTE)
    decisions = np.array(decisions)
    flagged = decisions != "APPROVE"
    return {
        "fraud": bool(spec.get("fraud", True)),
        "payments": int(len(decisions)),
        "approve": int((decisions == "APPROVE").sum()),
        "review": int((decisions == "REVIEW").sum()),
        "block": int((decisions == "BLOCK").sum()),
        "flagged_share": float(flagged.mean()) if len(decisions) else 0.0,
        "block_share": float((decisions == "BLOCK").mean()) if len(decisions) else 0.0,
        "median_score": float(np.median(scores)) if scores else 0.0,
    }


def run_all(n=150, seed=2026):
    """Every built-in pattern, in order. Returns {name: result}."""
    return {name: run_pattern(spec, n=n, seed=seed + j) for j, (name, spec) in enumerate(PATTERNS.items())}


def precision_at_rate(recall, false_positive_rate, fraud_rate):
    """Precision a flag would have if frauds were `fraud_rate` of payments, with the same recall and false
    positive rate. Bayes' rule: TP share = recall * rate, FP share = fpr * (1 - rate)."""
    tp = recall * fraud_rate
    fp = false_positive_rate * (1 - fraud_rate)
    return tp / (tp + fp) if (tp + fp) > 0 else 0.0
