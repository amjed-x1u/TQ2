"""Controlled attack simulations on TQ2 QR payloads (research prototype, fictional merchants only).

Each scenario starts from a REAL payload signed by a registered demonstration key, then changes it
the way an attacker might (for example by editing the recipient after signing). The modified QR text is
then run through the real pipeline. Nothing here is a verdict in advance: every result is produced by
the verification and AI code paths.

A scenario's "expected" value is the designed outcome, used by the tests. It is not an input to the
verification logic.
"""
import secrets
import time

from qtrust.qr import crypto as qr_crypto
from qtrust.qr.registry import DEFAULT_KEY_DIR
from qtrust.qr.issuer import issue_for_scenarios, issue_payload, sign_fields
from qtrust.qr.payload import PREFIX, canonical_body, encode_payload
from qtrust.qr.pipeline import assess_qr
from qtrust.qr.static import issue_static
from qtrust.qr.replay import ReplayStore

ATTACKER_ACCOUNT = "DEMO-ACC-0009"  # fictional recipient used only in simulations

SCENARIOS = [
    ("valid", "Legitimate QR (control case)", "A genuine payload, unmodified."),
    ("recipient_substitution", "Recipient substitution",
     "The recipient account is replaced after signing."),
    ("amount_manipulation", "Amount manipulation",
     "The amount is raised after signing."),
    ("merchant_id_manipulation", "Merchant ID manipulation",
     "The merchant ID is changed to another registered merchant after signing."),
    ("expired", "Expired QR", "A genuine, correctly signed payload whose validity window has ended."),
    ("invalid_signature", "Invalid signature", "One signature character is altered."),
    ("unknown_merchant", "Unknown merchant",
     "A payload signed by a key that the registry does not know, under an unregistered merchant ID."),
    ("inactive_merchant", "Inactive merchant", "A genuine payload from a merchant that is registered but inactive."),
    ("revoked_key", "Revoked signing key", "A payload signed with a key that has been revoked."),
    ("malformed", "Malformed payload", "The payload text is truncated so it is not valid base64 JSON."),
    ("sticker_swap", "Sticker swap",
     "A genuine static sticker of another registered merchant (MER-DZ-0002) is placed on the stall of "
     "MER-DZ-0001. The payer expects MER-DZ-0001, and types the amount."),
    ("replayed_qr", "Replayed QR",
     "A genuine dynamic QR is presented a second time after its first fully verified use."),
]

SCENARIO_IDS = [s[0] for s in SCENARIOS]
_ALTER = {"A": "B", "B": "C", "C": "D"}


def _base_fields(registry, merchant_id, amount, now, ttl):
    """Unsigned, schema-valid fields for a registered merchant with active key kid demo-k1 (or the active one)."""
    m = registry.merchant(merchant_id)
    key = next(k for k in m["keys"] if k["status"] == "active")
    return {"v": 1, "mid": m["merchant_id"], "mnm": m["display_name"], "rcv": m["recipient_account"],
            "amt": f"{float(amount):.2f}", "cur": "DZD", "ref": "SIM" + secrets.token_hex(4).upper(),
            "iat": int(now), "exp": int(now) + int(ttl), "kid": key["kid"]}


def build_scenario(name, registry, now, *, merchant_id="MER-DZ-0001", amount=850, key_dir=DEFAULT_KEY_DIR):
    """Return (qr_text_or_None, description). Raises KeyError for an unknown scenario name."""
    now = int(now)
    if name == "sticker_swap":
        _, text = issue_static(registry, "MER-DZ-0002", now=now, key_dir=key_dir)
        return text, "Genuine static sticker of MER-DZ-0002, placed where MER-DZ-0001 is expected."
    if name == "replayed_qr":
        _, text = issue_payload(registry, merchant_id, amount, now=now, key_dir=key_dir)
        return text, "Genuine payload, presented a second time."
    if name == "malformed":
        _, genuine = issue_payload(registry, merchant_id, amount, now=now, key_dir=key_dir)
        return genuine[: len(PREFIX) + 12], "Payload truncated to 12 characters after the prefix."
    if name == "valid":
        _, text = issue_payload(registry, merchant_id, amount, now=now, key_dir=key_dir)
        return text, "Genuine payload."
    if name == "expired":
        # Issued 2 hours ago with a 15-minute validity: genuinely signed, genuinely expired.
        _, text = issue_for_scenarios(registry, merchant_id, amount, reference=_ref(), now=now,
                                      ttl_seconds=900, issued_at=now - 7200, key_dir=key_dir)
        return text, "Signed 2 hours ago with a 15-minute validity."
    if name == "inactive_merchant":
        _, text = issue_for_scenarios(registry, "MER-DZ-0003", amount, reference=_ref(), now=now,
                                      ttl_seconds=900, key_dir=key_dir)
        return text, "Signed by MER-DZ-0003 (registered, inactive)."
    if name == "revoked_key":
        _, text = issue_for_scenarios(registry, "MER-DZ-0005", amount, reference=_ref(), now=now,
                                      ttl_seconds=900, kid="demo-k1", key_dir=key_dir)
        return text, "Signed with MER-DZ-0005 key demo-k1 (revoked)."
    if name == "unknown_merchant":
        private = qr_crypto.generate_private_key()  # not in the registry
        fields = _base_fields(registry, "MER-DZ-0001", amount, now, 900)
        fields["mid"] = "MER-DZ-0099"
        fields["mnm"] = "Boutique inconnue (fictive)"
        fields["rcv"] = ATTACKER_ACCOUNT
        fields["kid"] = "demo-k1"
        return encode_payload(sign_fields(fields, private)), "Signed by a key outside the registry."
    if name == "recipient_substitution":
        _, text = issue_payload(registry, merchant_id, amount, now=now, key_dir=key_dir)
        payload = _decode_for_edit(text)
        payload["rcv"] = ATTACKER_ACCOUNT
        return encode_payload(payload), f"Recipient changed to {ATTACKER_ACCOUNT} after signing."
    if name == "amount_manipulation":
        _, text = issue_payload(registry, merchant_id, amount, now=now, key_dir=key_dir)
        payload = _decode_for_edit(text)
        payload["amt"] = f"{float(payload['amt']) * 20:.2f}"
        if float(payload["amt"]) > 500_000:
            payload["amt"] = "499999.00"
        return encode_payload(payload), f"Amount changed to {payload['amt']} DZD after signing."
    if name == "merchant_id_manipulation":
        _, text = issue_payload(registry, merchant_id, amount, now=now, key_dir=key_dir)
        payload = _decode_for_edit(text)
        payload["mid"] = "MER-DZ-0002" if merchant_id != "MER-DZ-0002" else "MER-DZ-0001"
        return encode_payload(payload), f"Merchant ID changed to {payload['mid']} after signing."
    if name == "invalid_signature":
        _, text = issue_payload(registry, merchant_id, amount, now=now, key_dir=key_dir)
        payload = _decode_for_edit(text)
        sig = payload["sig"]
        # Change a middle character. The last base64url character carries only 2 of its 6 bits for an
        # Ed25519 signature, so altering it can leave the decoded signature unchanged.
        middle = len(sig) // 2
        payload["sig"] = sig[:middle] + ("A" if sig[middle] != "A" else "B") + sig[middle + 1:]
        return encode_payload(payload), "One middle signature character altered."
    raise KeyError(name)


def forged_sticker(registry, merchant_id, *, key_dir=DEFAULT_KEY_DIR, now=None):
    """A fake sticker for the customer demo: a genuine sticker of `merchant_id` whose recipient account was
    replaced by the attacker's after signing. It still shows the shop's name, which is what fools people."""
    import base64
    import json
    from qtrust.qr.static import STATIC_PREFIX, encode_static

    _, text = issue_static(registry, merchant_id, key_dir=key_dir, now=now)
    body = text[len(STATIC_PREFIX):]
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode("utf-8"))
    payload["rcv"] = ATTACKER_ACCOUNT
    return encode_static(payload)


def _ref():
    return "SIM" + secrets.token_hex(4).upper()


def _decode_for_edit(text):
    """Decode a genuine payload into a dict so one field can be changed (the attack step)."""
    import base64
    import json
    raw = base64.urlsafe_b64decode(text[len(PREFIX):] + "=" * (-len(text[len(PREFIX):]) % 4))
    return json.loads(raw.decode("utf-8"))


def run_scenario(name, service, registry, payer_context, now=None, *, amount=850, key_dir=DEFAULT_KEY_DIR):
    """Build a scenario payload and run it through the real pipeline. Returns the pipeline result.

    Scenarios that need payment options run with them: the sticker swap is paid to the expected merchant
    MER-DZ-0001 with the typed amount and a fresh reference. The replay scenario first verifies and consumes
    the QR in a fresh in-memory store, then presents it again. The store is never shared with the Lab.
    """
    now = int(time.time() if now is None else now)
    text, description = build_scenario(name, registry, now, amount=amount, key_dir=key_dir)
    options = {}
    if name == "sticker_swap":
        options = {"expected_merchant_id": "MER-DZ-0001", "amount": amount,
                   "payment_ref": "PAY" + secrets.token_hex(4).upper()}
    elif name == "replayed_qr":
        store = ReplayStore(":memory:")
        first = assess_qr(service, registry, text=text, payer_context=payer_context, now=now,
                          ref_store=store, consume=True)
        description += f" First use: {first['combined']['action']}."
        options = {"ref_store": store, "consume": True}
    result = assess_qr(service, registry, text=text, payer_context=payer_context, now=now, scenario=name,
                       **options)
    result["input"]["description"] = description
    return result
