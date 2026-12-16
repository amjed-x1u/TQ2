"""Unified QR payment pipeline:

    QR image or text -> decode -> payload validation -> merchant verification -> signature and replay checks
    -> transaction extraction -> risk engine (QR-Sim XGBoost) -> combined recommendation.

The risk engine is qtrust.engine.QRSimEngine (the same engine as the API and the Streamlit pages).
The QR layer never changes the model, its thresholds or its features. It supplies the QR signals the model
uses (qr_signed, qr_signature_valid, qr_label_match) and the merchant facts from the registry.

Transaction extraction
    Dynamic QR ("QTRUST1"):  amount (amt, DZD) from the payload.
    Static sticker ("QTRUST1-S"): the amount is the one the payer typed (amount=...). The sticker has none.
    From the payer side (payer_context): payer_id, payer_balance_dzd, device_id, device_age_days,
    payer_wilaya. A QR payload does not carry these, so the caller supplies them (demo values in the apps).
    The amount comes from an UNAUTHENTICATED payload until the integrity checks pass. The result reports
    the integrity level next to the risk result, so the two are never confused.
"""
import time
from datetime import datetime, timezone

from qtrust.config import QR_MAX_DZD, QR_MIN_DZD
from qtrust.engine import MAX_BALANCE_DZD, ValidationError
from qtrust.qr.decision import combine
from qtrust.qr.image import decode_image
from qtrust.qr.integrity import verify_qr
from qtrust.qr.issuer import format_amount
from qtrust.qr.payload import QRError, decode_text, validate_payload
from qtrust.qr.static import PAYMENT_REF, STATIC_PREFIX, parse_static

DEFAULT_RECEIVER_ACCOUNT_AGE_DAYS = 700
DEFAULT_PAYER_WILAYA = 16
# Demonstration payer (fictional). Balances and devices are chosen to make the QR checks visible.
DEMO_PAYER_CONTEXT = {"payer_id": "DEMO-PAYER-01", "payer_balance_dzd": 200000.0, "device_id": "usual-phone",
                      "device_age_days": 400.0, "payer_wilaya": DEFAULT_PAYER_WILAYA}


def _now_seconds(now):
    return int(time.time() if now is None else now)


def _iso(ts):
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_passed(integrity, check_id):
    for c in integrity["checks"]:
        if c["id"] == check_id:
            return c["status"] == "pass"
    return False


def _parse_for_transaction(text, now_s):
    """Format-valid payload dict for either QR kind, or None."""
    try:
        if text.startswith(STATIC_PREFIX):
            return parse_static(text, now_s)
        return validate_payload(decode_text(text), now_s)
    except QRError:
        return None


# Registry categories that are not in the model's category list, mapped to the closest model category.
# The model has no books or retail category; these three mappings are a stated assumption (see docs/MODEL.md).
REGISTRY_TO_MODEL_CATEGORY = {"food_service": "restaurant", "retail": "clothes", "books": "electronics"}


def model_category(registry_category):
    return REGISTRY_TO_MODEL_CATEGORY.get(registry_category, registry_category)


def _transaction(amount, payload, integrity, payer_context, merchant, now_s):
    """Raw engine input from the QR, the registry and the payer context. (None, note) if not possible."""
    if payer_context is None:
        return None, "Not run: no payer context was supplied (payer, device and balance are not in the QR)."
    try:
        balance = float(payer_context["payer_balance_dzd"])
    except (KeyError, TypeError, ValueError):
        return None, "Not run: payer_balance_dzd must be a number."
    if not 0 <= balance <= MAX_BALANCE_DZD or balance != balance:
        return None, "Not run: payer_balance_dzd must be between 0 and 100,000,000 DZD."
    meta = (merchant or {}).get("metadata", {})
    return {
        "amount": float(amount),
        "category": model_category(meta.get("category", "grocery")),
        "t": now_s,
        "payer_id": payer_context.get("payer_id", "DEMO-PAYER-01"),
        "receiver_id": payload["mid"],
        "device_id": payer_context.get("device_id", "usual-phone"),
        "device_age_days": float(payer_context.get("device_age_days", 365)),
        "payer_balance_dzd": balance,
        "payer_wilaya": int(payer_context.get("payer_wilaya", DEFAULT_PAYER_WILAYA)),
        "receiver_wilaya": int(meta.get("wilaya", DEFAULT_PAYER_WILAYA)),
        "is_p2p": False,
        # the registry's merchant flag is earned only when the QR verifies: a forged QR cannot lower its risk
        "receiver_registered_merchant": integrity["level"] == "VERIFIED",
        "receiver_account_age_days": float(meta.get("account_age_days", DEFAULT_RECEIVER_ACCOUNT_AGE_DAYS)),
        "qr_signed": True,  # every TQ2 payload is merchant-signed
        "qr_signature_valid": _check_passed(integrity, "signature"),
        "qr_label_match": _check_passed(integrity, "merchant_name_match"),
    }, None


def assess_qr(engine, registry, *, text=None, image_bytes=None, payer_context=None, now=None,
              scenario=None, amount=None, expected_merchant_id=None, payment_ref=None, ref_store=None,
              consume=False):
    """Run the full pipeline. Exactly one of `text` or `image_bytes` must be given.

    Payment options (all optional):
        amount                payer-typed amount in DZD. Used for a static sticker. Ignored for a dynamic
                              QR, whose amount is inside the signed payload.
        expected_merchant_id  merchant the payer intends to pay; a QR of another merchant is refused.
        payment_ref           payer-generated reference for this payment (static sticker).
        ref_store             replay.ReplayStore; a reference already used by the merchant is refused.
        consume               record the reference as used when the payment is fully verified.

    Returns a dict with: input, integrity, transaction, risk, combined, timing_ms, evaluated_at_utc.
    Raises QRError only for input problems (no QR could be read, or a payment option is malformed).
    """
    t0 = time.perf_counter()
    now_s = _now_seconds(now)
    timing = {}

    typed_amount = None
    if amount is not None:
        typed_amount = format_amount(amount)  # raises QRError(INVALID_FIELD) for unusable amounts
    if payment_ref is not None and (not isinstance(payment_ref, str) or not PAYMENT_REF.match(payment_ref)):
        raise QRError("INVALID_FIELD",
                      "The payment reference must be 6-40 characters of A-Z, a-z, 0-9 and '-'.")

    t = time.perf_counter()
    if image_bytes is not None:
        text = decode_image(image_bytes)
        input_kind = "image"
    elif text is not None:
        input_kind = "text"
    else:
        raise QRError("UNREADABLE", "No QR text or image was supplied.")
    timing["decode_ms"] = round((time.perf_counter() - t) * 1000, 3)
    qr_type = "static" if text.startswith(STATIC_PREFIX) else "dynamic"

    t = time.perf_counter()
    integrity = verify_qr(text, registry, now_s, expected_merchant_id=expected_merchant_id,
                          amount=typed_amount if qr_type == "static" else None,
                          payment_ref=payment_ref, ref_store=ref_store, consume=consume)
    timing["integrity_ms"] = round((time.perf_counter() - t) * 1000, 3)

    risk = None
    transaction = None
    risk_note = None
    payload = _parse_for_transaction(text, now_s)
    if payload is None:
        risk_note = "Not run: the QR is not a valid TQ2 payload, so no transaction can be extracted."
    else:
        if qr_type == "static":
            tx_amount = typed_amount
            if tx_amount is None:
                risk_note = "Not run: the payer has not entered an amount (static sticker)."
        else:
            tx_amount = payload["amt"]
        if tx_amount is not None:
            merchant = registry.merchant(payload["mid"])
            raw, risk_note = _transaction(tx_amount, payload, integrity, payer_context, merchant, now_s)
            if raw is not None:
                t = time.perf_counter()
                try:
                    transaction = engine.validate(raw)
                except ValidationError as e:
                    transaction = None
                    risk_note = f"Not run: the transaction data failed the model's validation ({e})."
                if transaction is not None:
                    risk = engine.assess(transaction)
                    timing["risk_ms"] = round((time.perf_counter() - t) * 1000, 3)

    failure_message = None
    for check in integrity["checks"]:
        if check["status"] == "fail":
            failure_message = check["message"]
            break
    combined = combine(integrity["level"], integrity["failures"], risk, qr_message=failure_message)
    if risk_note and risk is None:
        combined["reasons"].append(risk_note)

    timing["total_ms"] = round((time.perf_counter() - t0) * 1000, 3)
    return {
        "input": {"kind": input_kind, "qr_type": qr_type, "scenario": scenario},
        "integrity": integrity,
        "transaction": transaction,
        "risk": _public_risk(risk),
        "combined": combined,
        "timing_ms": timing,
        "evaluated_at_utc": _iso(now_s),
        "disclaimer": ("Research prototype. Synthetic training data. The QR integrity check proves only that a "
                       "registered demonstration key signed the payload. It is not a bank or regulator check."),
    }


def _public_risk(risk):
    if risk is None:
        return None
    return {
        "decision": risk["decision"],
        "risk_score": risk["risk_score"],
        "thresholds": risk["thresholds"],
        "reasons": risk["reasons"],
        "model_version": risk["model"]["version"],
        "explanation": risk["explanation"]["text"],
        "latency_ms": risk["latency_ms"],
    }
