"""QR layer tests: payload schema, cryptography, image handling, integrity checks, decision policy,
unified pipeline and attack scenarios.

The registry is copied to a temporary folder, so the shipped registry/merchants.json and any
local_keys folder are never modified by the test run.
"""
import base64
import io
import json
import os
import shutil
import sys
import time

import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from qtrust.qr import crypto as qr_crypto  # noqa: E402
from qtrust.qr.registry import MerchantRegistry, provision_demo_keys  # noqa: E402
from qtrust.qr.decision import combine  # noqa: E402
from qtrust.qr.image import decode_image, generate_png, MAX_IMAGE_BYTES  # noqa: E402
from qtrust.qr.integrity import verify_qr  # noqa: E402
from qtrust.qr.issuer import issue_payload, sign_fields  # noqa: E402
from qtrust.qr.payload import (PREFIX, QRError, canonical_body, decode_text, encode_payload,  # noqa: E402
                        parse_payload, validate_payload)
from qtrust.qr.pipeline import DEMO_PAYER_CONTEXT, assess_qr  # noqa: E402
from qtrust.qr.scenarios import SCENARIO_IDS, build_scenario, run_scenario  # noqa: E402

NOW = 1797328800  # fixed daytime moment, 15 Dec 2026 11:00 Algeria: the model reacts to the hour
SHIPPED_REGISTRY = os.path.join(ROOT, "registry", "merchants.json")


@pytest.fixture(scope="module")
def env(tmp_path_factory, service):
    base = tmp_path_factory.mktemp("qr")
    reg_path = os.path.join(base, "merchants.json")
    shutil.copy(SHIPPED_REGISTRY, reg_path)
    key_dir = os.path.join(base, "keys")
    registry = MerchantRegistry(reg_path)
    provision_demo_keys(registry, key_dir)
    return {"registry": registry, "key_dir": key_dir, "service": service}


class FixedRiskEngine:
    """Wraps the real engine and reports one fixed risk decision. Used to test the QR layer on its own:
    the rules that must hold whatever the risk model says."""

    def __init__(self, engine, decision="APPROVE", score=0.001):
        self._engine = engine
        self._decision = decision
        self._score = score

    def assess(self, tx):
        result = dict(self._engine.assess(tx))
        result.update(decision=self._decision, risk_score=self._score)
        return result

    def __getattr__(self, name):
        return getattr(self._engine, name)


def _legit(env, amount=850, now=NOW, ttl=900):
    _, text = issue_payload(env["registry"], "MER-DZ-0001", amount, now=now, ttl_seconds=ttl,
                            key_dir=env["key_dir"])
    return text


def _edit(text, **changes):
    """Change fields of a genuine payload WITHOUT re-signing (the tampering step)."""
    raw = base64.urlsafe_b64decode(text[len(PREFIX):] + "=" * (-len(text[len(PREFIX):]) % 4))
    obj = json.loads(raw)
    obj.update(changes)
    return encode_payload(obj)


def _codes(result):
    return result["failures"]


# ---------------------------------------------------------------- payload schema

def test_round_trip_and_canonical_body_is_stable(env):
    text = _legit(env)
    payload = parse_payload(text, NOW)
    assert payload["v"] == 1
    body1 = canonical_body(payload)
    body2 = canonical_body(dict(reversed(list(payload.items()))))
    assert body1 == body2, "canonical body must not depend on key order"
    assert encode_payload(payload) == text, "encoding the parsed payload reproduces the same text"


def test_reject_wrong_prefix_and_version(env):
    with pytest.raises(QRError) as e:
        decode_text("HELLO:abc")
    assert e.value.code == "MALFORMED"
    with pytest.raises(QRError) as e:
        decode_text("QTRUST2:abc")
    assert e.value.code == "UNSUPPORTED_VERSION"
    text = _legit(env)
    with pytest.raises(QRError) as e:
        parse_payload(_edit(text, v=2), NOW)
    assert e.value.code == "UNSUPPORTED_VERSION"


def test_reject_missing_and_unexpected_fields(env):
    text = _legit(env)
    obj = json.loads(base64.urlsafe_b64decode(text[len(PREFIX):] + "=" * (-len(text[len(PREFIX):]) % 4)))
    del obj["rcv"]
    bad = encode_payload(obj)
    with pytest.raises(QRError) as e:
        parse_payload(bad, NOW)
    assert e.value.code == "MISSING_FIELD" and "rcv" in e.value.fields
    obj["rcv"] = "DEMO-ACC-0001"
    obj["extra"] = "x"
    with pytest.raises(QRError) as e:
        parse_payload(encode_payload(obj), NOW)
    assert e.value.code == "INVALID_FIELD" and "extra" in e.value.fields


def test_reject_bad_types_and_values(env):
    text = _legit(env)
    with pytest.raises(QRError):
        parse_payload(_edit(text, amt=850.0), NOW)          # amount must be a string
    with pytest.raises(QRError):
        parse_payload(_edit(text, amt="850"), NOW)          # two decimals required
    with pytest.raises(QRError):
        parse_payload(_edit(text, amt="50.00"), NOW)        # below the QR minimum
    with pytest.raises(QRError):
        parse_payload(_edit(text, cur="USD"), NOW)
    with pytest.raises(QRError):
        parse_payload(_edit(text, iat=True), NOW)           # bool is not an integer
    with pytest.raises(QRError):
        parse_payload(_edit(text, exp=NOW - 10_000, iat=NOW), NOW)  # expiry before issue
    with pytest.raises(QRError):
        parse_payload(_edit(text, dsc="bad\x00text"), NOW)


def test_reject_duplicate_keys_and_non_object(env):
    dup = PREFIX + base64.urlsafe_b64encode(b'{"v":1,"v":1}').rstrip(b"=").decode()
    with pytest.raises(QRError) as e:
        decode_text(dup)
    assert e.value.code == "MALFORMED"
    arr = PREFIX + base64.urlsafe_b64encode(b'[1,2]').rstrip(b"=").decode()
    with pytest.raises(QRError):
        decode_text(arr)


def test_reject_oversize_and_invalid_base64():
    with pytest.raises(QRError):
        decode_text(PREFIX + "A" * 2000)
    with pytest.raises(QRError):
        decode_text(PREFIX + "not base64 !!")
    with pytest.raises(QRError):
        decode_text("")


# ---------------------------------------------------------------- cryptography

def test_sign_and_verify_round_trip():
    key = qr_crypto.generate_private_key()
    pub = qr_crypto.public_key_b64(key)
    msg = b"canonical body"
    sig = qr_crypto.sign(key, msg)
    assert len(sig) == 86
    assert qr_crypto.verify(pub, msg, sig) is True


def test_verify_rejects_modified_message_wrong_key_and_garbage():
    key = qr_crypto.generate_private_key()
    other = qr_crypto.generate_private_key()
    pub = qr_crypto.public_key_b64(key)
    sig = qr_crypto.sign(key, b"original")
    assert qr_crypto.verify(pub, b"modified", sig) is False
    assert qr_crypto.verify(qr_crypto.public_key_b64(other), b"original", sig) is False
    assert qr_crypto.verify("not-a-key", b"original", sig) is False
    assert qr_crypto.verify(pub, b"original", "A" * 10) is False
    assert qr_crypto.verify(pub, b"original", None) is False


def test_private_key_is_not_in_registry(env):
    text = json.dumps(env["registry"].data)
    assert "PRIVATE" not in text and "d:" not in text
    for m in env["registry"].data["merchants"]:
        for k in m["keys"]:
            assert set(k) == {"kid", "alg", "public_key", "status"}


# ---------------------------------------------------------------- image handling

def test_generate_and_decode_round_trip(env):
    text = _legit(env)
    png = generate_png(text)
    assert decode_image(png) == text


def test_decode_rejects_unsupported_oversize_and_unreadable():
    with pytest.raises(QRError) as e:
        decode_image(b"hello world")
    assert e.value.code == "UNSUPPORTED_IMAGE"
    with pytest.raises(QRError) as e:
        decode_image(b"\x89PNG\r\n\x1a\n" + b"0" * (MAX_IMAGE_BYTES + 10))
    assert e.value.code == "IMAGE_TOO_LARGE"
    blank = io.BytesIO()
    Image.new("RGB", (200, 200), "white").save(blank, "PNG")
    with pytest.raises(QRError) as e:
        decode_image(blank.getvalue())
    assert e.value.code == "UNREADABLE"
    with pytest.raises(QRError) as e:
        decode_image(b"")
    assert e.value.code == "UNREADABLE"


def test_decode_rejects_truncated_png(env):
    png = generate_png(_legit(env))
    with pytest.raises(QRError):
        decode_image(png[: len(png) // 3])


def test_decode_rejects_two_codes_in_one_image(env):
    a = Image.open(io.BytesIO(generate_png(_legit(env)))).convert("RGB")
    b = Image.open(io.BytesIO(generate_png(_legit(env, amount=900)))).convert("RGB")
    canvas = Image.new("RGB", (a.width * 2 + 40, a.height + 40), "white")
    canvas.paste(a, (0, 20))
    canvas.paste(b, (a.width + 40, 20))
    buf = io.BytesIO()
    canvas.save(buf, "PNG")
    with pytest.raises(QRError) as e:
        decode_image(buf.getvalue())
    assert e.value.code == "MULTIPLE_CODES"


# ---------------------------------------------------------------- integrity checks

def test_genuine_payload_verifies(env):
    result = verify_qr(_legit(env), env["registry"], NOW)
    assert result["level"] == "VERIFIED"
    assert result["failures"] == []
    assert all(c["status"] == "pass" for c in result["checks"])


def test_integrity_reports_each_failure_with_its_own_code(env):
    text = _legit(env)
    cases = {
        "RECIPIENT_MISMATCH": _edit(text, rcv="DEMO-ACC-0009"),
        "INVALID_SIGNATURE": _edit(text, amt="17000.00"),
        "MERCHANT_NAME_MISMATCH": _edit(text, mnm="Autre commerce (fictif)"),
    }
    for code, tampered in cases.items():
        result = verify_qr(tampered, env["registry"], NOW)
        assert result["level"] == "CRITICAL", code
        assert code in result["failures"], (code, result["failures"])


def test_unknown_inactive_revoked_merchant_and_key(env):
    unknown = build_scenario("unknown_merchant", env["registry"], NOW, key_dir=env["key_dir"])[0]
    inactive = build_scenario("inactive_merchant", env["registry"], NOW, key_dir=env["key_dir"])[0]
    revoked = build_scenario("revoked_key", env["registry"], NOW, key_dir=env["key_dir"])[0]
    assert "UNKNOWN_MERCHANT" in verify_qr(unknown, env["registry"], NOW)["failures"]
    assert "MERCHANT_INACTIVE" in verify_qr(inactive, env["registry"], NOW)["failures"]
    assert "REVOKED_KEY" in verify_qr(revoked, env["registry"], NOW)["failures"]
    for t in (unknown, inactive, revoked):
        assert verify_qr(t, env["registry"], NOW)["level"] == "CRITICAL"


def test_unknown_key_for_known_merchant(env):
    text = _legit(env)
    result = verify_qr(_edit(text, kid="demo-k9"), env["registry"], NOW)
    assert result["level"] == "CRITICAL" and "UNKNOWN_KEY" in result["failures"]


def test_expired_payload_is_expired_not_critical(env):
    text = build_scenario("expired", env["registry"], NOW, key_dir=env["key_dir"])[0]
    result = verify_qr(text, env["registry"], NOW)
    assert result["level"] == "EXPIRED"
    assert result["failures"] == ["EXPIRED"]
    # The signature itself is still valid: expiry is a separate, explained result.
    sig = next(c for c in result["checks"] if c["id"] == "signature")
    assert sig["status"] == "pass"


def test_malformed_payload_is_unverified(env):
    text = build_scenario("malformed", env["registry"], NOW, key_dir=env["key_dir"])[0]
    result = verify_qr(text, env["registry"], NOW)
    assert result["level"] == "UNVERIFIED"
    assert result["payload"] is None


def test_public_view_never_contains_full_signature(env):
    result = verify_qr(_legit(env), env["registry"], NOW)
    assert "sig" not in result["payload"]
    assert result["payload"]["sig_prefix"].endswith("…")


# ---------------------------------------------------------------- decision policy

@pytest.mark.parametrize("qr_level,risk_decision,expected", [
    ("VERIFIED", "APPROVE", "APPROVE"),
    ("VERIFIED", "REVIEW", "REVIEW"),
    ("VERIFIED", "BLOCK", "BLOCK"),
    ("EXPIRED", "APPROVE", "VERIFY"),
    ("EXPIRED", "REVIEW", "REVIEW"),
    ("UNVERIFIED", "APPROVE", "VERIFY"),
    ("CRITICAL", "APPROVE", "BLOCK"),
    ("CRITICAL", "REVIEW", "BLOCK"),
    ("CRITICAL", None, "BLOCK"),
    ("VERIFIED", None, "APPROVE"),
])
def test_combined_policy_precedence(qr_level, risk_decision, expected):
    ai = None if risk_decision is None else {"decision": risk_decision, "risk_score": 0.5, "threshold": 0.0037}
    combined = combine(qr_level, [], ai)
    assert combined["action"] == expected
    assert combined["fraud_finding"] is False
    assert combined["risk_decision_unchanged"] == risk_decision


# ---------------------------------------------------------------- unified pipeline (integration)

def test_legitimate_qr_passes_integrity_and_gets_risk_assessment(env):
    result = assess_qr(env["service"], env["registry"], text=_legit(env, amount=850),
                       payer_context=DEMO_PAYER_CONTEXT, now=NOW)
    assert result["integrity"]["level"] == "VERIFIED"
    assert result["risk"] is not None
    assert result["risk"]["decision"] == "APPROVE"
    assert result["combined"]["action"] == "APPROVE"


def test_valid_qr_with_review_risk_model_is_review(env):
    result = assess_qr(FixedRiskEngine(env["service"], "REVIEW", 0.1), env["registry"], text=_legit(env, amount=120000),
                       payer_context=DEMO_PAYER_CONTEXT, now=NOW)
    assert result["integrity"]["level"] == "VERIFIED"
    assert result["risk"]["decision"] == "REVIEW"
    assert result["combined"]["action"] == "REVIEW"


def test_manipulated_amount_detected_even_when_risk_is_low(env):
    """Acceptance criterion: the AI assigns a low risk score, but the verification layer detects the tampering."""
    text = build_scenario("amount_manipulation", env["registry"], NOW, key_dir=env["key_dir"])[0]
    result = assess_qr(FixedRiskEngine(env["service"]), env["registry"], text=text,
                       payer_context=DEMO_PAYER_CONTEXT, now=NOW)
    assert result["risk"]["decision"] == "APPROVE", "precondition: the AI model alone sees a low risk"
    assert result["integrity"]["level"] == "CRITICAL"
    assert "INVALID_SIGNATURE" in result["integrity"]["failures"]
    assert result["combined"]["action"] == "BLOCK"


@pytest.mark.parametrize("scenario,expected_code,expected_action", [
    ("recipient_substitution", "RECIPIENT_MISMATCH", "BLOCK"),
    ("merchant_id_manipulation", "RECIPIENT_MISMATCH", "BLOCK"),
    ("invalid_signature", "INVALID_SIGNATURE", "BLOCK"),
    ("unknown_merchant", "UNKNOWN_MERCHANT", "BLOCK"),
    ("inactive_merchant", "MERCHANT_INACTIVE", "BLOCK"),
    ("revoked_key", "REVOKED_KEY", "BLOCK"),
    ("expired", "EXPIRED", "VERIFY"),
    ("malformed", "MALFORMED", "VERIFY"),
])
def test_attack_scenarios_are_detected(env, scenario, expected_code, expected_action):
    result = run_scenario(scenario, FixedRiskEngine(env["service"]), env["registry"], DEMO_PAYER_CONTEXT,
                          now=NOW, key_dir=env["key_dir"])
    assert expected_code in result["integrity"]["failures"], result["integrity"]["failures"]
    assert result["combined"]["action"] == expected_action
    assert result["input"]["scenario"] == scenario


def test_recipient_substitution_with_low_risk_model(env):
    result = run_scenario("recipient_substitution", FixedRiskEngine(env["service"]), env["registry"], DEMO_PAYER_CONTEXT,
                          now=NOW, key_dir=env["key_dir"])
    assert result["risk"]["decision"] == "APPROVE"
    assert result["combined"]["action"] == "BLOCK"


def test_pipeline_without_balances_skips_risk_model_and_says_so(env):
    result = assess_qr(env["service"], env["registry"], text=_legit(env), payer_context=None, now=NOW)
    assert result["risk"] is None
    assert result["integrity"]["level"] == "VERIFIED"
    assert any("payer context" in r for r in result["combined"]["reasons"])


def test_pipeline_from_image_matches_text(env):
    text = _legit(env)
    by_text = assess_qr(env["service"], env["registry"], text=text, payer_context=DEMO_PAYER_CONTEXT, now=NOW)
    by_image = assess_qr(env["service"], env["registry"], image_bytes=generate_png(text),
                         payer_context=DEMO_PAYER_CONTEXT, now=NOW)
    assert by_image["input"]["kind"] == "image"
    assert by_text["combined"]["action"] == by_image["combined"]["action"]
    assert by_text["risk"]["risk_score"] == by_image["risk"]["risk_score"]


def test_ai_scores_are_unchanged_by_qr_layer(env):
    """Regression: the QR layer must not alter the model's score or threshold for the same transaction."""
    svc = env["service"]
    tx = svc.validate({"amount": 850, "category": "grocery", "payer_id": "REG-PAYER", "receiver_id": "MER-DZ-0001",
                       "device_id": "usual-phone", "device_age_days": 400, "payer_balance_dzd": 200000,
                       "receiver_registered_merchant": True, "qr_signed": True, "qr_signature_valid": True})
    before = svc.assess(tx)
    assess_qr(env["service"], env["registry"], text=_legit(env, 850), payer_context=DEMO_PAYER_CONTEXT, now=NOW)
    after = svc.assess(tx)
    assert before["risk_score"] == after["risk_score"]
    assert before["thresholds"] == after["thresholds"]
    assert before["decision"] == after["decision"]


def test_tampered_signature_bytes_differ_from_original(env):
    """Guard against a no-op tamper: changing one signature character must change the decoded bytes."""
    key = qr_crypto.generate_private_key()
    sig = qr_crypto.sign(key, b"body")
    middle = len(sig) // 2
    altered = sig[:middle] + ("A" if sig[middle] != "A" else "B") + sig[middle + 1:]
    assert base64.urlsafe_b64decode(sig + "==") != base64.urlsafe_b64decode(altered + "==")
    assert qr_crypto.verify(qr_crypto.public_key_b64(key), b"body", altered) is False


def test_scenario_ids_cover_directive_attack_types():
    required = {"recipient_substitution", "amount_manipulation", "merchant_id_manipulation", "expired",
                "invalid_signature", "unknown_merchant", "inactive_merchant", "malformed"}
    assert required <= set(SCENARIO_IDS)


def test_issue_refuses_non_active_merchants(env):
    with pytest.raises(QRError) as e:
        issue_payload(env["registry"], "MER-DZ-0003", 850, key_dir=env["key_dir"])
    assert e.value.code == "MERCHANT_INACTIVE"
    with pytest.raises(QRError) as e:
        issue_payload(env["registry"], "MER-DZ-0004", 850, key_dir=env["key_dir"])
    assert e.value.code == "MERCHANT_REVOKED"
    with pytest.raises(QRError) as e:
        issue_payload(env["registry"], "MER-DZ-0077", 850, key_dir=env["key_dir"])
    assert e.value.code == "UNKNOWN_MERCHANT"
