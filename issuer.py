"""Issue signed TQ2 QR payloads for registered demonstration merchants.

Issuing is a demonstration of the merchant side: the merchant's registered demonstration key signs
the payload. In production the signing key would never leave the merchant's own system.
"""
import re
import secrets
import time

from qtrust.qr import crypto as qr_crypto
from qtrust.qr.registry import DEFAULT_KEY_DIR, private_key_path, provision_demo_keys
from qtrust.qr.payload import (CURRENCY, MAX_TTL_SECONDS, MIN_TTL_SECONDS, PREFIX, QRError, SCHEMA_VERSION,
                        canonical_body, encode_payload, parse_payload)
from qtrust.config import QR_MAX_DZD, QR_MIN_DZD

_AMOUNT_TEXT = re.compile(r"^(0|[1-9][0-9]{0,8})\.[0-9]{2}$")


def format_amount(amount):
    """Canonical two-decimal DZD string for the payload. Raises QRError for unusable amounts."""
    try:
        value = float(amount)
    except (TypeError, ValueError):
        raise QRError("INVALID_FIELD", "The amount must be a number.") from None
    if not (QR_MIN_DZD <= value <= QR_MAX_DZD):
        raise QRError("INVALID_FIELD",
                      f"The amount must be between {QR_MIN_DZD:,.0f} and {QR_MAX_DZD:,.0f} DZD.")
    text = f"{round(value, 2):.2f}"
    if not _AMOUNT_TEXT.match(text):
        raise QRError("INVALID_FIELD", "The amount has too many digits.")
    return text


def sign_fields(fields, private_key):
    """Complete payload dict (with 'sig') from unsigned fields and a private key."""
    payload = dict(fields)
    payload.pop("sig", None)
    payload["sig"] = qr_crypto.sign(private_key, canonical_body(payload))
    return payload


def issue_payload(registry, merchant_id, amount, *, description=None, reference=None, now=None,
                  ttl_seconds=900, key_dir=DEFAULT_KEY_DIR):
    """Create and sign a payload for an ACTIVE merchant. Returns (payload_dict, qr_text).

    Raises QRError: UNKNOWN_MERCHANT, MERCHANT_INACTIVE, MERCHANT_REVOKED, NO_ACTIVE_KEY, INVALID_FIELD.
    """
    merchant = registry.merchant(merchant_id)
    if merchant is None:
        raise QRError("UNKNOWN_MERCHANT", "This merchant identifier is not in the registry.")
    if merchant["status"] == "revoked":
        raise QRError("MERCHANT_REVOKED", "This merchant's registration has been revoked.")
    if merchant["status"] != "active":
        raise QRError("MERCHANT_INACTIVE", "This merchant is not active, so no QR can be issued.")
    key = next((k for k in merchant["keys"] if k["status"] == "active"), None)
    if key is None:
        raise QRError("NO_ACTIVE_KEY", "This merchant has no active signing key.")
    if description is not None and (not isinstance(description, str) or len(description) > 60):
        raise QRError("INVALID_FIELD", "The description must be at most 60 characters.")
    try:
        ttl = int(ttl_seconds)
    except (TypeError, ValueError):
        raise QRError("INVALID_FIELD", "The validity must be a whole number of seconds.") from None
    if not (MIN_TTL_SECONDS <= ttl <= MAX_TTL_SECONDS):
        raise QRError("INVALID_FIELD",
                      f"The validity must be between {MIN_TTL_SECONDS} and {MAX_TTL_SECONDS} seconds.")

    provision_demo_keys(registry, key_dir)  # no-op when keys already exist
    private = qr_crypto.load_private_key(private_key_path(merchant_id, key["kid"], key_dir))

    issued = int(time.time() if now is None else now)
    ref = reference or ("QT" + secrets.token_hex(5).upper())
    fields = {
        "v": SCHEMA_VERSION,
        "mid": merchant["merchant_id"],
        "mnm": merchant["display_name"],
        "rcv": merchant["recipient_account"],
        "amt": format_amount(amount),
        "cur": CURRENCY,
        "ref": ref,
        "iat": issued,
        "exp": issued + ttl,
        "kid": key["kid"],
    }
    if description:
        fields["dsc"] = description
    payload = sign_fields(fields, private)
    text = encode_payload(payload)
    # The issued text must round-trip through the strict parser. A failure here is a programming error.
    parse_payload(text, now=issued)
    return payload, text


def issue_for_scenarios(registry, merchant_id, amount, *, reference, now, ttl_seconds, key_dir=DEFAULT_KEY_DIR,
                        kid=None, issued_at=None):
    """Like issue_payload but ignores merchant status. Used ONLY to build test scenarios
    (for example an inactive merchant's payload that was signed before deactivation)."""
    merchant = registry.merchant(merchant_id)
    if merchant is None:
        raise QRError("UNKNOWN_MERCHANT", "unknown merchant")
    provision_demo_keys(registry, key_dir)
    key = registry.key(merchant_id, kid) if kid else next(k for k in merchant["keys"] if k["status"] == "active")
    private = qr_crypto.load_private_key(private_key_path(merchant_id, key["kid"], key_dir))
    iat = int(now if issued_at is None else issued_at)
    fields = {"v": SCHEMA_VERSION, "mid": merchant["merchant_id"], "mnm": merchant["display_name"],
              "rcv": merchant["recipient_account"], "amt": format_amount(amount), "cur": CURRENCY,
              "ref": reference, "iat": iat, "exp": iat + int(ttl_seconds), "kid": key["kid"]}
    payload = sign_fields(fields, private)
    return payload, encode_payload(payload)
