"""Combined recommendation: QR integrity result + risk engine decision -> one recommended response.

Recommended responses (the prototype RECOMMENDS only; it executes, authorizes and blocks nothing)
    APPROVE  QR integrity passed and the risk engine did not raise a review.
    VERIFY   Confirm the payment with the merchant first (the QR could not be verified, has expired, or the
             payment details are incomplete). This is not a fraud finding.
    REVIEW   Send the case to the analyst queue (risk engine: medium risk).
    BLOCK    Recommend holding the payment until an analyst decides (critical QR failure, or high risk).

Precedence
    1. Each source gives its own recommendation:
         QR level CRITICAL      -> BLOCK
         QR level UNVERIFIED    -> VERIFY
         QR level EXPIRED       -> VERIFY
         QR level INCOMPLETE    -> VERIFY
         QR level VERIFIED      -> APPROVE
         risk APPROVE           -> APPROVE
         risk REVIEW            -> REVIEW
         risk BLOCK             -> BLOCK
    2. The final response is the HIGHEST of the available recommendations, in the order
         APPROVE < VERIFY < REVIEW < BLOCK.
    3. The risk score and its thresholds are passed through unchanged. The QR layer never edits them.
    4. No response here is a fraud finding. Only an analyst disposition records an outcome.
"""

SEVERITY = {"APPROVE": 1, "VERIFY": 2, "REVIEW": 3, "BLOCK": 4}

QR_ACTION = {
    "CRITICAL": "BLOCK",
    "UNVERIFIED": "VERIFY",
    "EXPIRED": "VERIFY",
    "INCOMPLETE": "VERIFY",
    "VERIFIED": "APPROVE",
}
RISK_ACTION = {"APPROVE": "APPROVE", "REVIEW": "REVIEW", "BLOCK": "BLOCK"}

NEXT_STEPS = {
    "APPROVE": [
        "No additional QR-related check is required. The usual payment flow may continue.",
        "The risk score is an estimate, not a guarantee that the payment is safe.",
    ],
    "VERIFY": [
        "Confirm the payment details with the merchant through a channel you already trust.",
        "If the QR could not be read or has expired, ask the merchant for a new QR code.",
        "This is not a fraud finding.",
    ],
    "REVIEW": [
        "Send the case to the analyst review queue.",
        "The analyst checks the reasons listed and the payment context, then records a disposition.",
        "REVIEW means a human should look at the case. It is not a finding of fraud.",
    ],
    "BLOCK": [
        "Recommendation: hold the payment until an analyst decides. The prototype does not move or block money.",
        "Check the merchant and the QR source through a trusted channel, and report the QR if it is not genuine.",
        "A BLOCK is a recommendation, not a fraud finding.",
    ],
}


def combine(qr_level, qr_failures, risk, qr_message=None):
    """Return the combined recommendation.

    qr_level     VERIFIED | EXPIRED | INCOMPLETE | UNVERIFIED | CRITICAL (from qr/integrity.py)
    qr_failures  list of failed check codes
    risk         result of qtrust.engine.QRSimEngine.assess(), or None when the risk engine could not run
    """
    qr_action = QR_ACTION[qr_level]
    risk_decision = risk["decision"] if risk else None
    risk_action = RISK_ACTION.get(risk_decision) if risk_decision else None
    candidates = [("QR integrity", qr_action)]
    if risk_action:
        candidates.append(("risk model", risk_action))
    winner_source, action = max(candidates, key=lambda c: SEVERITY[c[1]])
    if action == "BLOCK" and winner_source == "QR integrity":
        rule = "BLOCK: a critical QR integrity check failed. BLOCK outranks every other result."
    elif action == "BLOCK":
        rule = "BLOCK: the risk model's score is at or above the block threshold."
    elif action == "REVIEW":
        rule = "REVIEW: the risk model's score is between the review and block thresholds."
    elif action == "VERIFY":
        rule = ("VERIFY: the QR could not be verified as a valid TQ2 payload, it has expired, "
                "or the payment details are incomplete.")
    else:
        rule = "APPROVE: all QR integrity checks passed and the risk model's score is below the review threshold."

    reasons = []
    if qr_level == "CRITICAL":
        reasons.append("QR integrity: " + ", ".join(qr_failures) + ".")
    elif qr_level == "UNVERIFIED":
        reasons.append("QR could not be verified: " + (qr_message or ", ".join(qr_failures)) + ".")
    elif qr_level == "EXPIRED":
        reasons.append("QR has expired; its signature and merchant checks are otherwise in order.")
    elif qr_level == "INCOMPLETE":
        reasons.append("QR is authentic, but the payment is incomplete: " + (qr_message or "details missing") + ".")
    if risk:
        reasons.append(f"Risk model: {risk_decision} (risk score {risk['risk_score']:.4f}).")
        reasons.extend(risk.get("reasons", []))
    else:
        reasons.append("Risk model: not run, because no transaction data could be read from the QR.")
    if qr_level == "VERIFIED" and risk_decision == "APPROVE":
        reasons.append("Integrity checks establish authenticity against the trusted demonstration key and "
                       "registry only. They do not show that the transaction is safe.")
    return {
        "action": action,
        "severity": SEVERITY[action],
        "rule": rule,
        "sources": {"qr_integrity": qr_action, "risk_model": risk_action},
        "risk_decision_unchanged": risk_decision,
        "reasons": reasons,
        "next_steps": NEXT_STEPS[action],
        "fraud_finding": False,
    }
