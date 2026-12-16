"""QR security tests: static sticker format, expected-payee check, single-use payment references,
sticker-swap and replay scenarios, and the API options. All merchants are FICTIONAL demonstration merchants.

The registry is copied to a temporary folder, so the shipped registry and local_keys are never modified.
Reference stores use ":memory:" or a temporary file, never data/.
"""
import base64
import json
import os
import shutil
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from qtrust.qr.registry import MerchantRegistry, provision_demo_keys  # noqa: E402
from qtrust.qr.integrity import verify_qr  # noqa: E402
from qtrust.qr.issuer import issue_payload  # noqa: E402
from qtrust.qr.payload import PREFIX, QRError, encode_payload, parse_payload  # noqa: E402
from qtrust.qr.pipeline import DEMO_PAYER_CONTEXT, assess_qr  # noqa: E402
from qtrust.qr.scenarios import SCENARIO_IDS, build_scenario, run_scenario  # noqa: E402
from qtrust.qr.static import (DEFAULT_STATIC_TTL_SECONDS, MAX_STATIC_TTL_SECONDS, STATIC_PREFIX,  # noqa: E402
                       decode_static_text, encode_static, issue_static, parse_static)
from qtrust.qr.replay import ReplayStore  # noqa: E402

NOW = 1797328800  # fixed daytime moment, 15 Dec 2026 11:00 Algeria: the model reacts to the hour
SHIPPED_REGISTRY = os.path.join(ROOT, "registry", "merchants.json")


@pytest.fixture(scope="module")
def env(tmp_path_factory, service):
    base = tmp_path_factory.mktemp("qr_security")
    reg_path = os.path.join(base, "merchants.json")
    shutil.copy(SHIPPED_REGISTRY, reg_path)
    key_dir = os.path.join(base, "keys")
    registry = MerchantRegistry(reg_path)
    provision_demo_keys(registry, key_dir)
    return {"registry": registry, "key_dir": key_dir, "service": service}


def _static(env, merchant="MER-DZ-0001", now=NOW):
    _, text = issue_static(env["registry"], merchant, now=now, key_dir=env["key_dir"])
    return text


def _dynamic(env, merchant="MER-DZ-0001", amount=850, now=NOW):
    _, text = issue_payload(env["registry"], merchant, amount, now=now, ttl_seconds=900, key_dir=env["key_dir"])
    return text


def _static_obj(text):
    return decode_static_text(text)


def _codes(result):
    return result["failures"]


# ---------------------------------------------------------------- static sticker format

def test_static_sticker_has_no_amount_or_reference(env):
    text = _static(env)
    assert text.startswith(STATIC_PREFIX)
    obj = _static_obj(text)
    assert "amt" not in obj and "ref" not in obj
    assert obj["typ"] == "S"


def test_static_round_trip_verifies_with_payer_amount_and_reference(env):
    text = _static(env)
    r = verify_qr(text, env["registry"], NOW, amount=850, payment_ref="PAY123456")
    assert r["level"] == "VERIFIED", r["failures"]
    assert r["payload"]["mid"] == "MER-DZ-0001"


def test_static_without_amount_or_reference_is_incomplete(env):
    text = _static(env)
    r = verify_qr(text, env["registry"], NOW)
    assert r["level"] == "INCOMPLETE"
    assert "PAYMENT_DETAILS_REQUIRED" in _codes(r)
    only_amount = verify_qr(text, env["registry"], NOW, amount=850)
    assert only_amount["level"] == "INCOMPLETE"
    details = next(c for c in only_amount["checks"] if c["id"] == "payment_details")
    assert details["status"] == "fail" and "payment reference" in details["message"]
    assert "amount" not in details["message"].split("Missing:")[1]


def test_static_signature_covers_the_merchant_identity(env):
    """Swap in MER-DZ-0002's name and account but keep the signature: only the signature check can catch it."""
    text = _static(env)
    other = env["registry"].merchant("MER-DZ-0002")
    obj = _static_obj(text)
    obj.update(mid="MER-DZ-0002", mnm=other["display_name"], rcv=other["recipient_account"])
    r = verify_qr(encode_static(obj), env["registry"], NOW, amount=850, payment_ref="PAY123456")
    assert r["level"] == "CRITICAL"
    assert _codes(r) == ["INVALID_SIGNATURE"]


def test_static_rejects_amount_or_reference_fields(env):
    text = _static(env)
    obj = _static_obj(text)
    with_amount = dict(obj, amt="850.00")
    with pytest.raises(QRError) as e:
        parse_static(encode_static(with_amount), NOW)
    assert e.value.code == "INVALID_FIELD" and "amt" in e.value.fields
    with_ref = dict(obj, ref="QTABCDEF")
    with pytest.raises(QRError) as e:
        parse_static(encode_static(with_ref), NOW)
    assert e.value.code == "INVALID_FIELD" and "ref" in e.value.fields


def test_static_type_is_signed_and_checked(env):
    obj = _static_obj(_static(env))
    del obj["typ"]
    with pytest.raises(QRError) as e:
        parse_static(encode_static(obj), NOW)
    assert e.value.code == "MISSING_FIELD"
    obj["typ"] = "D"
    with pytest.raises(QRError) as e:
        parse_static(encode_static(obj), NOW)
    assert e.value.code == "INVALID_FIELD"


def test_static_validity_window_limits(env):
    with pytest.raises(QRError) as e:
        issue_static(env["registry"], "MER-DZ-0001", ttl_seconds=60, now=NOW, key_dir=env["key_dir"])
    assert e.value.code == "INVALID_FIELD"
    with pytest.raises(QRError) as e:
        issue_static(env["registry"], "MER-DZ-0001", ttl_seconds=MAX_STATIC_TTL_SECONDS + 1, now=NOW,
                     key_dir=env["key_dir"])
    assert e.value.code == "INVALID_FIELD"
    assert DEFAULT_STATIC_TTL_SECONDS <= MAX_STATIC_TTL_SECONDS


def test_static_issue_refuses_inactive_merchants(env):
    with pytest.raises(QRError) as e:
        issue_static(env["registry"], "MER-DZ-0003", now=NOW, key_dir=env["key_dir"])
    assert e.value.code == "MERCHANT_INACTIVE"


def test_dynamic_payload_is_not_read_as_static(env):
    with pytest.raises(QRError):
        parse_static(_dynamic(env), NOW)
    with pytest.raises(QRError):
        parse_payload(_static(env), NOW)


# ---------------------------------------------------------------- expected payee (sticker swap)

def test_expected_merchant_mismatch_is_critical_for_dynamic_qr(env):
    r = verify_qr(_dynamic(env, merchant="MER-DZ-0002"), env["registry"], NOW,
                  expected_merchant_id="MER-DZ-0001", ref_store=None)
    assert r["level"] == "CRITICAL"
    assert "BENEFICIARY_MISMATCH" in _codes(r)


def test_expected_merchant_match_passes(env):
    r = verify_qr(_static(env), env["registry"], NOW, expected_merchant_id="MER-DZ-0001",
                  amount=850, payment_ref="PAY123456")
    assert r["level"] == "VERIFIED"
    beneficiary = next(c for c in r["checks"] if c["id"] == "beneficiary")
    assert beneficiary["status"] == "pass"


def test_sticker_swap_is_refused_by_the_pipeline(env, service):
    result = run_scenario("sticker_swap", service, env["registry"], DEMO_PAYER_CONTEXT, now=NOW,
                          key_dir=env["key_dir"])
    assert result["combined"]["action"] == "BLOCK"
    assert "BENEFICIARY_MISMATCH" in _codes(result["integrity"])
    assert result["input"]["qr_type"] == "static"


def test_sticker_swap_would_pass_without_the_payee_check(env):
    """Documents the gap the payee check closes: the swapped sticker is genuine, so it verifies on its own."""
    text, _ = build_scenario("sticker_swap", env["registry"], NOW, key_dir=env["key_dir"])
    r = verify_qr(text, env["registry"], NOW, amount=850, payment_ref="PAY123456")
    assert r["level"] == "VERIFIED"


# ---------------------------------------------------------------- single-use payment references

def test_dynamic_reference_is_single_use_with_store(env, tmp_path):
    store = ReplayStore(str(tmp_path / "refs.sqlite"))
    text = _dynamic(env)
    ref = parse_payload(text, NOW)["ref"]
    first = verify_qr(text, env["registry"], NOW, ref_store=store, consume=True)
    assert first["level"] == "VERIFIED"
    second = verify_qr(text, env["registry"], NOW, ref_store=store, consume=True)
    assert second["level"] == "CRITICAL" and "REPLAY" in _codes(second)
    assert store.seen("MER-DZ-0001", ref)


def test_replay_store_persists_across_instances(tmp_path):
    path = str(tmp_path / "refs.sqlite")
    ReplayStore(path).record("MER-DZ-0001", "QTABCDEF01")
    reopened = ReplayStore(path)
    assert reopened.seen("MER-DZ-0001", "QTABCDEF01")
    assert reopened.count() == 1
    reopened.reset()
    assert reopened.count() == 0


def test_static_reference_is_single_use_per_merchant():
    store = ReplayStore(":memory:")
    assert store.record("MER-DZ-0001", "PAYAAAA111") is True
    assert store.record("MER-DZ-0001", "PAYAAAA111") is False
    assert store.record("MER-DZ-0002", "PAYAAAA111") is True  # same reference, other merchant: allowed


def test_static_payment_refused_on_second_use(env):
    store = ReplayStore(":memory:")
    text = _static(env)
    first = verify_qr(text, env["registry"], NOW, amount=850, payment_ref="PAYAAAA111",
                      ref_store=store, consume=True)
    assert first["level"] == "VERIFIED"
    again = verify_qr(text, env["registry"], NOW, amount=850, payment_ref="PAYAAAA111",
                      ref_store=store, consume=True)
    assert again["level"] == "CRITICAL" and "REPLAY" in _codes(again)
    fresh = verify_qr(text, env["registry"], NOW, amount=850, payment_ref="PAYBBBB222",
                      ref_store=store, consume=True)
    assert fresh["level"] == "VERIFIED"


def test_failed_or_incomplete_checks_do_not_consume_the_reference(env):
    store = ReplayStore(":memory:")
    tampered = _dynamic(env)
    obj = json.loads(base64.urlsafe_b64decode(tampered[len(PREFIX):] + "=" * (-len(tampered[len(PREFIX):]) % 4)))
    obj["mid"] = "MER-DZ-0001"
    sig = obj["sig"]
    mid = len(sig) // 2
    obj["sig"] = sig[:mid] + ("A" if sig[mid] != "A" else "B") + sig[mid + 1:]
    bad = encode_payload(obj)
    r = verify_qr(bad, env["registry"], NOW, ref_store=store, consume=True)
    assert r["level"] == "CRITICAL"
    assert store.count() == 0

    incomplete = verify_qr(_static(env), env["registry"], NOW, ref_store=store, consume=True)
    assert incomplete["level"] == "INCOMPLETE"
    assert store.count() == 0


def test_pipeline_rejects_malformed_payment_options(env, service):
    text = _static(env)
    with pytest.raises(QRError) as e:
        assess_qr(service, env["registry"], text=text, amount=5)
    assert e.value.code == "INVALID_FIELD"
    with pytest.raises(QRError) as e:
        assess_qr(service, env["registry"], text=text, amount=850, payment_ref="bad ref!")
    assert e.value.code == "INVALID_FIELD"


def test_pipeline_uses_the_payer_amount_for_static_sticker(env, service):
    result = assess_qr(service, env["registry"], text=_static(env), payer_context=DEMO_PAYER_CONTEXT, now=NOW,
                       amount=850, payment_ref="PAYCCCC333")
    assert result["integrity"]["level"] == "VERIFIED"
    assert result["transaction"]["amount"] == 850.0
    assert result["risk"] is not None


def test_pipeline_without_amount_runs_no_risk_model(env, service):
    result = assess_qr(service, env["registry"], text=_static(env), payer_context=DEMO_PAYER_CONTEXT, now=NOW)
    assert result["integrity"]["level"] == "INCOMPLETE"
    assert result["transaction"] is None and result["risk"] is None
    assert result["combined"]["action"] == "VERIFY"


def test_replayed_qr_scenario_is_refused_on_second_use(env, service):
    result = run_scenario("replayed_qr", service, env["registry"], DEMO_PAYER_CONTEXT, now=NOW,
                          key_dir=env["key_dir"])
    assert result["combined"]["action"] == "BLOCK"
    assert "REPLAY" in _codes(result["integrity"])
    assert "First use" in result["input"]["description"]


def test_new_scenarios_are_listed_and_old_ones_unchanged(env, service):
    assert {"sticker_swap", "replayed_qr"} <= set(SCENARIO_IDS)
    valid = run_scenario("valid", service, env["registry"], DEMO_PAYER_CONTEXT, now=NOW, key_dir=env["key_dir"])
    assert valid["integrity"]["level"] == "VERIFIED"


# ---------------------------------------------------------------- API

@pytest.fixture(scope="module")
def client():
    import app as qtrust_app
    return qtrust_app.app.test_client()


@pytest.fixture
def memory_refs(monkeypatch):
    from qtrust.qr import api as qr_api
    store = ReplayStore(":memory:")
    monkeypatch.setitem(qr_api._state, "ref_store", store)
    return store


def test_api_generates_a_static_sticker_without_amount(client):
    r = client.post("/api/qr/generate", json={"merchant_id": "MER-DZ-0001", "static": True})
    assert r.status_code == 200
    body = r.get_json()
    assert body["qr_text"].startswith(STATIC_PREFIX)
    assert "amt" not in body["payload"] and "ref" not in body["payload"]


def test_api_decodes_static_sticker_from_image(client):
    gen = client.post("/api/qr/generate", json={"merchant_id": "MER-DZ-0002", "static": True}).get_json()
    import io
    png = base64.b64decode(gen["png_base64"])
    dec = client.post("/api/qr/decode", data={"file": (io.BytesIO(png), "q.png")},
                      content_type="multipart/form-data")
    assert dec.status_code == 200
    assert dec.get_json()["payload_readable"] is True


def test_api_assess_sticker_swap_is_held(client):
    gen = client.post("/api/qr/generate", json={"merchant_id": "MER-DZ-0002", "static": True}).get_json()
    r = client.post("/api/qr/assess", json={"qr_text": gen["qr_text"], "amount": 850,
                                             "payment_ref": "PAYAPI00001", "expected_merchant_id": "MER-DZ-0001"})
    assert r.status_code == 200
    assert r.get_json()["combined"]["action"] == "BLOCK"


def test_api_consume_ref_blocks_second_payment(client, memory_refs):
    gen = client.post("/api/qr/generate", json={"merchant_id": "MER-DZ-0001", "amount": 850}).get_json()
    body = {"qr_text": gen["qr_text"], "consume_ref": True}
    first = client.post("/api/qr/assess", json=body).get_json()
    assert first["integrity"]["level"] == "VERIFIED"
    second = client.post("/api/qr/assess", json=body).get_json()
    assert "REPLAY" in second["integrity"]["failures"]
    assert second["combined"]["action"] == "BLOCK"


def test_api_without_consume_does_not_record_references(client, memory_refs):
    gen = client.post("/api/qr/generate", json={"merchant_id": "MER-DZ-0001", "amount": 850}).get_json()
    for _ in range(2):
        r = client.post("/api/qr/assess", json={"qr_text": gen["qr_text"]}).get_json()
        assert r["integrity"]["level"] == "VERIFIED"
    assert memory_refs.count() == 0
