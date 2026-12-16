"""QR integrity verification: payload format, merchant, recipient, key, signature, expiry, and (for
payments) the expected payee, the payment details and single-use reference checks.

Every check is an independent, observable test on the decoded QR text. Nothing here reads a
"signed" flag or any value the payload asserts about itself.

Output levels (used by qr_decision.py)
    VERIFIED    every check passed
    EXPIRED     integrity passed, but the payload's validity window has ended
    INCOMPLETE  integrity passed, but the payment details are missing (static sticker: amount or reference)
    UNVERIFIED  the QR could not be read as a valid TQ2 payload (format problem)
    CRITICAL    a merchant, recipient, key, signature, payee or reference check failed

A VERIFIED result means: the payload is signed by a registered, active demonstration key, matches
the registry entry for its merchant, and (when an expected merchant is given) is for that merchant,
and its reference has not been used before. It does NOT mean the transaction is safe, and it does NOT
replace the AI risk assessment.
"""
from qtrust.qr.crypto import verify as verify_signature
from qtrust.qr.payload import QRError, canonical_body, parse_payload, public_view
from qtrust.qr.static import STATIC_PREFIX, parse_static, static_canonical_body

CHECK_LABELS = {
    "format": "Payload format and schema",
    "merchant_known": "Merchant is registered",
    "merchant_status": "Merchant registration is active",
    "recipient_match": "Recipient account matches the registry",
    "merchant_name_match": "Merchant name matches the registry",
    "key_known": "Signing key belongs to the merchant",
    "key_status": "Signing key is active",
    "signature": "Ed25519 signature is valid",
    "beneficiary": "Payee is the expected merchant",
    "payment_details": "Amount and payment reference are supplied",
    "replay": "Payment reference has not been used before",
    "expiry": "Payload is within its validity window",
}

CRITICAL_CODES = frozenset({
    "UNKNOWN_MERCHANT", "MERCHANT_INACTIVE", "MERCHANT_REVOKED", "RECIPIENT_MISMATCH",
    "MERCHANT_NAME_MISMATCH", "UNKNOWN_KEY", "REVOKED_KEY", "KEY_NOT_PROVISIONED", "INVALID_SIGNATURE",
    "BENEFICIARY_MISMATCH", "REPLAY",
})

LEVEL_VERIFIED = "VERIFIED"
LEVEL_EXPIRED = "EXPIRED"
LEVEL_INCOMPLETE = "INCOMPLETE"
LEVEL_UNVERIFIED = "UNVERIFIED"
LEVEL_CRITICAL = "CRITICAL"

SIGNATURE_FAILURE_TEXT = (
    "The signature does not match the signed content. A signed field (merchant, recipient, merchant name, "
    "amount, currency, reference, times, description or key) was changed after signing, or the signature "
    "was not produced by the registered key. The exact field cannot be identified from the signature alone.")


def _check(check_id, status, code=None, message="", critical=False):
    return {"id": check_id, "label": CHECK_LABELS[check_id], "status": status, "code": code,
            "critical": critical, "message": message}


def _authenticity_checks(payload, body, registry):
    """Merchant, recipient, name, key and signature checks. `body` are the signed bytes of `payload`."""
    checks = []
    merchant = registry.merchant(payload["mid"])
    if merchant is None:
        checks.append(_check("merchant_known", "fail", "UNKNOWN_MERCHANT",
                             f"Merchant {payload['mid']} is not in the registry.", critical=True))
        checks += [_check(c, "skipped", message="Not run: the merchant is unknown.")
                   for c in ("merchant_status", "recipient_match", "merchant_name_match",
                             "key_known", "key_status", "signature")]
        return checks
    checks.append(_check("merchant_known", "pass", message=f"{merchant['merchant_id']} is registered."))
    status = merchant["status"]
    if status == "active":
        checks.append(_check("merchant_status", "pass", message="The merchant registration is active."))
    elif status == "revoked":
        checks.append(_check("merchant_status", "fail", "MERCHANT_REVOKED",
                             "The merchant's registration has been revoked.", critical=True))
    else:
        checks.append(_check("merchant_status", "fail", "MERCHANT_INACTIVE",
                             "The merchant is registered but not active.", critical=True))
    if payload["rcv"] == merchant["recipient_account"]:
        checks.append(_check("recipient_match", "pass", message="The recipient matches the registry."))
    else:
        checks.append(_check("recipient_match", "fail", "RECIPIENT_MISMATCH",
                             "The recipient account in the QR does not match the account registered for "
                             f"this merchant ({merchant['recipient_account']}).", critical=True))
    if payload["mnm"] == merchant["display_name"]:
        checks.append(_check("merchant_name_match", "pass", message="The merchant name matches the registry."))
    else:
        checks.append(_check("merchant_name_match", "fail", "MERCHANT_NAME_MISMATCH",
                             "The merchant name in the QR does not match the registered name.", critical=True))
    key = registry.key(merchant["merchant_id"], payload["kid"])
    if key is None:
        checks.append(_check("key_known", "fail", "UNKNOWN_KEY",
                             f"Key '{payload['kid']}' does not belong to this merchant.", critical=True))
        checks.append(_check("key_status", "skipped", message="Not run: the key is unknown."))
        checks.append(_check("signature", "skipped", message="Not run: the key is unknown."))
    else:
        checks.append(_check("key_known", "pass", message=f"Key '{payload['kid']}' is registered."))
        if key["status"] != "active":
            checks.append(_check("key_status", "fail", "REVOKED_KEY",
                                 f"Key '{payload['kid']}' has been revoked.", critical=True))
            checks.append(_check("signature", "skipped", message="Not run: the key is revoked."))
        else:
            checks.append(_check("key_status", "pass", message="The key is active."))
            if not key.get("public_key"):
                checks.append(_check("signature", "fail", "KEY_NOT_PROVISIONED",
                                     "The public key is not provisioned, so the signature cannot be checked.",
                                     critical=True))
            elif verify_signature(key["public_key"], body, payload["sig"]):
                checks.append(_check("signature", "pass",
                                     message="The Ed25519 signature verifies against the registered key."))
            else:
                checks.append(_check("signature", "fail", "INVALID_SIGNATURE", SIGNATURE_FAILURE_TEXT,
                                     critical=True))
    return checks


def verify_qr(text, registry, now, *, expected_merchant_id=None, amount=None, payment_ref=None,
              ref_store=None, consume=False):
    """Run all integrity checks on decoded QR text.

    Optional, for paying:
        expected_merchant_id  the merchant the payer intends to pay (for example the stall's merchant).
                              A genuine QR of any other merchant then fails check "beneficiary" (HOLD).
        amount                payer-typed amount in DZD. Required for a static sticker.
        payment_ref           payer-generated reference for this payment. Required for a static sticker.
        ref_store             replay_store.ReplayStore. When given, a reference already used by this
                              merchant fails check "replay" (HOLD).
        consume               when True and the result is VERIFIED, the reference is recorded as used.

    Returns a dict:
        level      VERIFIED | EXPIRED | INCOMPLETE | UNVERIFIED | CRITICAL
        checks     list of check dicts (id, label, status pass|fail|skipped, code, critical, message)
        failures   list of failed check codes
        payload    public view of the payload (None when the format check failed)
    """
    is_static = isinstance(text, str) and text.startswith(STATIC_PREFIX)
    try:
        if is_static:
            payload = parse_static(text, now=int(now))
            body = static_canonical_body(payload)
        else:
            payload = parse_payload(text, now=int(now))
            body = canonical_body(payload)
    except QRError as e:
        checks = [_check("format", "fail", e.code, e.message)]
        for cid in CHECK_LABELS:
            if cid != "format":
                checks.append(_check(cid, "skipped", message="Not run: the payload could not be read."))
        return _result(LEVEL_UNVERIFIED, checks, None)

    if is_static:
        checks = [_check("format", "pass", message="Static sticker (QTRUST1-S), schema version 1.")]
    else:
        checks = [_check("format", "pass", message="Schema version 1, all fields present and well formed.")]
    checks += _authenticity_checks(payload, body, registry)
    mid = payload["mid"]

    if expected_merchant_id is not None:
        if mid == expected_merchant_id:
            checks.append(_check("beneficiary", "pass",
                                 message=f"The QR belongs to the expected merchant ({expected_merchant_id})."))
        else:
            checks.append(_check("beneficiary", "fail", "BENEFICIARY_MISMATCH",
                                 f"This QR belongs to {mid}, not to the merchant you expected "
                                 f"({expected_merchant_id}). Do not pay until the payee is confirmed.",
                                 critical=True))

    if is_static:
        missing = [name for name, value in (("amount", amount), ("payment reference", payment_ref))
                   if value is None]
        if missing:
            checks.append(_check("payment_details", "fail", "PAYMENT_DETAILS_REQUIRED",
                                 "A static sticker has no amount or reference. Enter the amount and a payment "
                                 "reference to complete the payment. Missing: " + " and ".join(missing) + "."))
        else:
            checks.append(_check("payment_details", "pass", message="Amount and payment reference supplied."))
        ref_value = payment_ref
    else:
        ref_value = payload["ref"]

    if ref_store is not None and ref_value:
        if ref_store.seen(mid, ref_value):
            checks.append(_check("replay", "fail", "REPLAY",
                                 "This payment reference has already been used for this merchant. A reference "
                                 "is single-use, so this QR or payment is refused.", critical=True))
        else:
            checks.append(_check("replay", "pass", message="The payment reference has not been used before."))

    if payload["exp"] < int(now):
        checks.append(_check("expiry", "fail", "EXPIRED",
                             f"The payload expired at Unix time {payload['exp']}. Ask the merchant for a new QR code.",
                             critical=False))
    else:
        checks.append(_check("expiry", "pass", message="The payload is within its validity window."))

    if any(c["critical"] and c["status"] == "fail" for c in checks):
        level = LEVEL_CRITICAL
    elif any(c["id"] == "expiry" and c["status"] == "fail" for c in checks):
        level = LEVEL_EXPIRED
    elif any(c["id"] == "payment_details" and c["status"] == "fail" for c in checks):
        level = LEVEL_INCOMPLETE
    else:
        level = LEVEL_VERIFIED

    if consume and ref_store is not None and ref_value and level == LEVEL_VERIFIED:
        ref_store.record(mid, ref_value)
    return _result(level, checks, payload)


def _result(level, checks, payload):
    return {
        "level": level,
        "checks": checks,
        "failures": [c["code"] for c in checks if c["status"] == "fail"],
        "payload": public_view(payload) if payload else None,
    }
