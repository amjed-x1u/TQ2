"""TQ2 QR payload schema, strict parsing and canonical serialization (prototype format).

This is the prototype's OWN documented format ("QTRUST1"). It is not an official Algerian banking,
EMVCo or national QR standard, and it is not a payment instrument.

Wire format
    QR text = "QTRUST1:" + base64url(UTF-8 JSON object, no padding)

Fields (all required unless marked optional)
    v    integer  schema version. Must be 1.
    mid  string   merchant identifier, e.g. "MER-DZ-0001".
    mnm  string   merchant display name (1-80 characters, no control characters).
    rcv  string   recipient account identifier (demo identifiers only, e.g. "DEMO-ACC-0001").
    amt  string   fixed amount in DZD with exactly two decimals, e.g. "850.00".
    cur  string   currency, must be "DZD".
    ref  string   transaction reference, 6-40 characters of A-Z a-z 0-9 and "-".
    iat  integer  issue time, Unix seconds (UTC).
    exp  integer  expiry time, Unix seconds (UTC). Must be greater than iat.
    dsc  string   optional description, at most 60 characters, no control characters.
    kid  string   identifier of the merchant key that signed the payload.
    sig  string   Ed25519 signature (64 bytes, base64url without padding) over the canonical body.

Canonical body (the bytes that are signed)
    The JSON object of every field except "sig", serialized with sorted keys, separators
    (",", ":"), ensure_ascii=False, encoded as UTF-8. Any change to a signed field changes these bytes.

Parsing is strict: unknown fields, duplicate JSON keys, wrong types and oversize input are rejected.
Parsing checks the FORMAT only. Authenticity and merchant checks are in qr_integrity.py.
"""
import base64
import json
import re

from qtrust.config import QR_MAX_DZD, QR_MIN_DZD

SCHEMA_VERSION = 1
PREFIX = "QTRUST1:"
MAX_TEXT_CHARS = 1200
MAX_CLOCK_SKEW_SECONDS = 300
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 86400
CURRENCY = "DZD"

REQUIRED_FIELDS = ("v", "mid", "mnm", "rcv", "amt", "cur", "ref", "iat", "exp", "kid", "sig")
OPTIONAL_FIELDS = ("dsc",)
ALLOWED_FIELDS = frozenset(REQUIRED_FIELDS + OPTIONAL_FIELDS)
SIGNED_FIELDS = tuple(f for f in REQUIRED_FIELDS + OPTIONAL_FIELDS if f != "sig")

_MERCHANT_ID = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,31}$")
_ACCOUNT_ID = re.compile(r"^[A-Z0-9][A-Z0-9-]{3,31}$")
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{5,39}$")
_KEY_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_AMOUNT = re.compile(r"^(0|[1-9][0-9]{0,8})\.[0-9]{2}$")
_B64URL = re.compile(r"^[A-Za-z0-9_-]+$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class QRError(Exception):
    """A payload or image problem. `code` is a stable machine-readable identifier."""

    def __init__(self, code, message, fields=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fields = list(fields or [])


def canonical_body(payload):
    """Bytes covered by the signature: every field except 'sig', canonical JSON."""
    body = {k: payload[k] for k in SIGNED_FIELDS if k in payload}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def encode_payload(payload):
    """QR text for a complete (signed) payload dict. Fields are serialized canonically."""
    full = {k: payload[k] for k in sorted(payload)}
    raw = json.dumps(full, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return PREFIX + base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _no_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise QRError("MALFORMED", f"The payload contains the field '{key}' more than once.")
        obj[key] = value
    return obj


def decode_text(text):
    """Split the wire format into a JSON object (before schema checks)."""
    if not isinstance(text, str) or not text:
        raise QRError("MALFORMED", "The QR text is empty.")
    if len(text) > MAX_TEXT_CHARS:
        raise QRError("MALFORMED", f"The QR text is longer than {MAX_TEXT_CHARS} characters.")
    if not text.startswith("QTRUST"):
        raise QRError("MALFORMED", "The QR text is not a TQ2 payload (missing the 'QTRUST' prefix).")
    if not text.startswith(PREFIX):
        head = text.split(":", 1)[0]
        raise QRError("UNSUPPORTED_VERSION",
                      f"Unsupported payload format '{head}'. This release reads 'QTRUST1' only.")
    encoded = text[len(PREFIX):]
    if not encoded or not _B64URL.match(encoded):
        raise QRError("MALFORMED", "The payload is not valid base64url text.")
    padded = encoded + "=" * (-len(encoded) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicates)
    except QRError:
        raise
    except (ValueError, UnicodeDecodeError):
        raise QRError("MALFORMED", "The payload is not valid JSON in UTF-8.") from None
    if not isinstance(obj, dict):
        raise QRError("MALFORMED", "The payload must be a JSON object.")
    return obj


def validate_payload(obj, now):
    """Schema validation. Returns a clean payload dict. Raises QRError (never returns partial data).

    `now` (Unix seconds) is used only for the issue-time sanity check, not for expiry.
    Expiry is reported by qr_integrity so that it can be explained as its own result.
    """
    version = obj.get("v")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise QRError("UNSUPPORTED_VERSION",
                      f"Unsupported payload schema version {version!r}. This release reads version {SCHEMA_VERSION}.")
    missing = [f for f in REQUIRED_FIELDS if f not in obj]
    if missing:
        raise QRError("MISSING_FIELD", "Missing required fields: " + ", ".join(missing) + ".", missing)
    unexpected = sorted(set(obj) - ALLOWED_FIELDS)
    if unexpected:
        raise QRError("INVALID_FIELD", "Unexpected fields: " + ", ".join(unexpected) + ".", unexpected)

    bad = []

    def check(name, ok, message):
        if not ok:
            bad.append((name, message))

    check("mid", isinstance(obj["mid"], str) and bool(_MERCHANT_ID.match(obj["mid"])),
          "merchant identifier must be 3-32 characters of A-Z, 0-9 and '-'.")
    mnm = obj["mnm"]
    check("mnm", isinstance(mnm, str) and 1 <= len(mnm) <= 80 and not _CONTROL.search(mnm),
          "merchant name must be 1-80 characters without control characters.")
    check("rcv", isinstance(obj["rcv"], str) and bool(_ACCOUNT_ID.match(obj["rcv"])),
          "recipient account identifier must be 4-32 characters of A-Z, 0-9 and '-'.")
    amt = obj["amt"]
    amount_ok = False
    if isinstance(amt, str) and _AMOUNT.match(amt):
        amount_ok = QR_MIN_DZD <= float(amt) <= QR_MAX_DZD
    check("amt", amount_ok,
          f"amount must be a string with exactly two decimals between {QR_MIN_DZD:,.0f} and {QR_MAX_DZD:,.0f} DZD.")
    check("cur", obj["cur"] == CURRENCY, "currency must be 'DZD'.")
    check("ref", isinstance(obj["ref"], str) and bool(_REFERENCE.match(obj["ref"])),
          "transaction reference must be 6-40 characters of A-Z, a-z, 0-9 and '-'.")
    for name in ("iat", "exp"):
        v = obj[name]
        check(name, isinstance(v, int) and not isinstance(v, bool) and v > 0,
              f"{name} must be a positive integer Unix time.")
    if not bad and obj["exp"] <= obj["iat"]:
        bad.append(("exp", "expiry must be later than the issue time."))
    if not bad and obj["iat"] > now + MAX_CLOCK_SKEW_SECONDS:
        bad.append(("iat", "issue time is in the future."))
    if not bad and obj["exp"] - obj["iat"] > MAX_TTL_SECONDS:
        bad.append(("exp", f"validity window is longer than {MAX_TTL_SECONDS} seconds."))
    check("kid", isinstance(obj["kid"], str) and bool(_KEY_ID.match(obj["kid"])),
          "key identifier must be 1-32 characters of a-z, 0-9 and '-'.")
    sig = obj["sig"]
    check("sig", isinstance(sig, str) and len(sig) == 86 and bool(_B64URL.match(sig)),
          "signature must be 86 base64url characters (an Ed25519 signature).")
    if "dsc" in obj:
        d = obj["dsc"]
        check("dsc", isinstance(d, str) and len(d) <= 60 and not _CONTROL.search(d),
              "description must be at most 60 characters without control characters.")
    if bad:
        raise QRError("INVALID_FIELD", "Invalid field(s): " + " ".join(f"{n}: {m}" for n, m in bad),
                      [n for n, _ in bad])
    return {k: obj[k] for k in obj}


def parse_payload(text, now):
    """QR text -> validated payload dict (format only). Raises QRError."""
    return validate_payload(decode_text(text), now)


def public_view(payload):
    """Payload fields safe to show in the UI and API. The signature is reduced to a short fingerprint."""
    view = {k: payload[k] for k in SIGNED_FIELDS if k in payload}
    if "sig" in payload:
        view["sig_prefix"] = payload["sig"][:10] + "…"
    return view
