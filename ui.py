"""Customer and analyst views of a QR assessment, as plain data (no Streamlit here, so tests can call it).

Customer view
    Shows what the payer needs before paying: the merchant name taken from the REGISTRY (never from the
    QR text), the amount, whether the QR is for the merchant the payer expects, and one clear decision.
    It never shows the risk score or the technical checks.

Analyst view
    Shows every integrity check, the risk decision and the reference status.

Every user-facing string comes from the 'ui' section of i18n/<lang>.json through qtrust_i18n.ui().
The QR layer's own messages stay English in the technical view; the customer view maps each failure
code to a translated sentence.
"""
from qtrust.i18n import ui

APPROVE, VERIFY, REVIEW, BLOCK = "APPROVE", "VERIFY", "REVIEW", "BLOCK"


def _reason(code, lang):
    try:
        return ui("reason." + code, lang)
    except KeyError:
        return ui("reason.default", lang)


def merchant_from_registry(result, registry):
    """(display name, merchant id, verified). The name comes from the registry, and only when the
    merchant, recipient and name checks all pass. Otherwise the name is None."""
    payload = result["integrity"]["payload"]
    if not payload:
        return None, None, False
    mid = payload["mid"]
    merchant = registry.merchant(mid)
    if merchant is None:
        return None, mid, False
    status = {c["id"]: c["status"] for c in result["integrity"]["checks"]}
    verified = (status.get("merchant_known") == "pass" and status.get("recipient_match") == "pass"
                and status.get("merchant_name_match") == "pass")
    return (merchant["display_name"] if verified else None), mid, verified


def customer_reasons(result, lang):
    """Translated reasons for the customer: one per failed check, plus the risk model's request. No duplicates."""
    reasons = []
    for check in result["integrity"]["checks"]:
        if check["status"] == "fail" and check["code"]:
            text = _reason(check["code"], lang)
            if text not in reasons:
                reasons.append(text)
    risk_action = result["combined"]["sources"].get("risk_model")
    if risk_action == REVIEW:
        reasons.append(ui("reason.ai_review", lang))
    elif risk_action == BLOCK:
        reasons.append(ui("reason.ai_block", lang))
    return reasons


def customer_summary(result, registry, expected_id, lang="en", amount=None):
    """Everything the confirmation screen needs. `can_pay` is True only for APPROVE."""
    action = result["combined"]["action"]
    name, mid, verified = merchant_from_registry(result, registry)
    expected = registry.merchant(expected_id) if expected_id else None
    wrong = any(c["id"] == "beneficiary" and c["status"] == "fail" for c in result["integrity"]["checks"])
    transaction = result.get("transaction")
    return {
        "action": action,
        "headline": ui("decision." + action, lang),
        "merchant_name": name if verified else ui("cust.not_verified_name", lang),
        "merchant_id": mid,
        "verified": verified,
        "actual_name": name,
        "expected_name": expected["display_name"] if expected else expected_id,
        "wrong_merchant": wrong,
        "amount": transaction["amount"] if transaction else amount,
        "can_pay": action == APPROVE,
        "reasons": customer_reasons(result, lang),
    }


# "Check before you pay": the integrity checks grouped into four questions a payer understands, plus the
# risk model's view. A group fails when any of its checks fails, passes when every check that ran passed.
CHECKLIST_GROUPS = (
    ("genuine", ("format", "key_known", "key_status", "signature")),
    ("registered", ("merchant_known", "merchant_status", "recipient_match", "merchant_name_match")),
    ("intended", ("beneficiary",)),
    ("fresh", ("expiry", "replay", "payment_details")),
)
RISK_ROW_STATUS = {APPROVE: "pass", VERIFY: "warn", REVIEW: "warn", BLOCK: "fail"}


def safety_checklist(result, lang="en"):
    """Rows for the customer's checklist: id, status (pass, warn, fail, skip), label and one sentence.
    Uses only the pipeline's own check results: it never decides anything by itself."""
    status_of = {c["id"]: c["status"] for c in result["integrity"]["checks"]}
    rows = []
    for gid, ids in CHECKLIST_GROUPS:
        found = [status_of[i] for i in ids if i in status_of]
        if "fail" in found:
            state = "fail"
        elif "pass" in found:
            state = "pass"  # every check that ran passed (a dynamic QR has no payment_details check, for one)
        else:
            state = "skip"
        rows.append({"id": gid, "status": state})
    risk = result.get("risk")
    rows.append({"id": "risk", "status": RISK_ROW_STATUS.get(risk["decision"], "skip") if risk else "skip"})
    for row in rows:
        row["label"] = ui("chk." + row["id"], lang)
        row["detail"] = ui("chk.skip", lang) if row["status"] == "skip" else ui(f"chk.{row['id']}.{row['status']}", lang)
    return rows


def analyst_checks(result, lang="en"):
    """Rows for the integrity table: translated check name and status, English detail."""
    rows = []
    for check in result["integrity"]["checks"]:
        rows.append({
            "check": ui("check." + check["id"], lang),
            "status": ui("status." + check["status"], lang),
            "code": check["code"] or "",
            "detail": check["message"],
        })
    return rows
