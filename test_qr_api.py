"""QR API tests (Flask test client). Existing endpoints are checked for regressions as well."""
import base64
import io
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from PIL import Image  # noqa: E402


@pytest.fixture(scope="module")
def client():
    import app as qtrust_app
    return qtrust_app.app.test_client()


def test_generate_returns_text_image_and_no_private_material(client):
    r = client.post("/api/qr/generate", json={"merchant_id": "MER-DZ-0001", "amount": 850})
    assert r.status_code == 200
    body = r.get_json()
    assert body["qr_text"].startswith("QTRUST1:")
    assert base64.b64decode(body["png_base64"])[:8] == b"\x89PNG\r\n\x1a\n"
    # The PNG is random-looking base64, so it is excluded from the text search (it can contain "pem" by chance).
    text = repr({k: v for k, v in body.items() if k != "png_base64"}).lower()
    assert "private" not in text and "begin" not in text and "pem" not in text


@pytest.mark.parametrize("payload,status,code", [
    ({"merchant_id": "MER-DZ-0077", "amount": 850}, 404, "UNKNOWN_MERCHANT"),
    ({"merchant_id": "MER-DZ-0003", "amount": 850}, 409, "MERCHANT_INACTIVE"),
    ({"merchant_id": "MER-DZ-0004", "amount": 850}, 409, "MERCHANT_REVOKED"),
    ({"merchant_id": "MER-DZ-0001", "amount": 5}, 400, "INVALID_FIELD"),
    ({"merchant_id": "MER-DZ-0001"}, 400, "INVALID_REQUEST"),
])
def test_generate_error_codes(client, payload, status, code):
    r = client.post("/api/qr/generate", json=payload)
    assert r.status_code == status
    assert r.get_json()["code"] == code


def test_merchants_listing_and_lookup(client):
    r = client.get("/api/qr/merchants")
    assert r.status_code == 200
    ids = [m["merchant_id"] for m in r.get_json()["merchants"]]
    assert "MER-DZ-0001" in ids
    assert client.get("/api/qr/merchants/MER-DZ-0001").status_code == 200
    unknown = client.get("/api/qr/merchants/NOPE")
    assert unknown.status_code == 404 and unknown.get_json()["code"] == "UNKNOWN_MERCHANT"


def test_decode_verify_and_assess_round_trip(client):
    gen = client.post("/api/qr/generate", json={"merchant_id": "MER-DZ-0002", "amount": 1200}).get_json()
    payer = {"payer_id": "API-PAYER-QR", "payer_balance_dzd": 200000, "device_id": "usual-phone",
             "device_age_days": 400}
    png = base64.b64decode(gen["png_base64"])
    dec = client.post("/api/qr/decode", data={"file": (io.BytesIO(png), "q.png")},
                      content_type="multipart/form-data")
    assert dec.status_code == 200 and dec.get_json()["qr_text"] == gen["qr_text"]
    ver = client.post("/api/qr/verify", json={"qr_text": gen["qr_text"]})
    assert ver.get_json()["level"] == "VERIFIED"
    # the generated code is a static sticker (no amount inside): the payer types the amount at payment time
    asm = client.post("/api/qr/assess", json=dict(payer, qr_text=gen["qr_text"], amount=1200))
    body = asm.get_json()
    assert asm.status_code == 200
    assert body["integrity"]["level"] == "VERIFIED"
    assert body["risk"]["decision"] in ("APPROVE", "REVIEW")
    assert body["combined"]["action"] in ("APPROVE", "REVIEW")
    assert "fraud_finding" in body["combined"] and body["combined"]["fraud_finding"] is False


def test_assess_from_image_upload(client):
    gen = client.post("/api/qr/generate", json={"merchant_id": "MER-DZ-0001", "amount": 850}).get_json()
    png = base64.b64decode(gen["png_base64"])
    r = client.post("/api/qr/assess",
                    data={"file": (io.BytesIO(png), "q.png"), "payer_balance_dzd": "200000",
                          "recipient_balance_dzd": "5000"},
                    content_type="multipart/form-data")
    assert r.status_code == 200 and r.get_json()["input"]["kind"] == "image"


def test_bad_uploads_are_rejected_cleanly(client):
    r = client.post("/api/qr/decode", data={"file": (io.BytesIO(b"not an image"), "x.txt")},
                    content_type="multipart/form-data")
    assert r.status_code == 422 and r.get_json()["code"] == "UNSUPPORTED_IMAGE"
    blank = io.BytesIO()
    Image.new("RGB", (120, 120), "white").save(blank, "PNG")
    r = client.post("/api/qr/decode", data={"file": (io.BytesIO(blank.getvalue()), "b.png")},
                    content_type="multipart/form-data")
    assert r.status_code == 422 and r.get_json()["code"] == "UNREADABLE"
    r = client.post("/api/qr/decode", data={}, content_type="multipart/form-data")
    assert r.status_code == 400


def test_oversize_image_is_refused(client):
    big = b"\x89PNG\r\n\x1a\n" + b"0" * (2 * 1024 * 1024 + 100)
    r = client.post("/api/qr/decode", data={"file": (io.BytesIO(big), "big.png")},
                    content_type="multipart/form-data")
    assert r.status_code == 413 and r.get_json()["code"] == "IMAGE_TOO_LARGE"


def test_scenarios_endpoint(client):
    listing = client.get("/api/qr/scenarios").get_json()["scenarios"]
    assert len(listing) >= 8
    r = client.post("/api/qr/scenarios/amount_manipulation", json={})
    body = r.get_json()
    assert r.status_code == 200
    assert body["risk"]["decision"] == "BLOCK"
    assert body["combined"]["action"] == "BLOCK"
    assert client.post("/api/qr/scenarios/not_a_scenario").status_code == 404


def test_invalid_balances_rejected(client):
    r = client.post("/api/qr/assess", json={"qr_text": "QTRUST1:x", "payer_balance_dzd": -5,
                                            "recipient_balance_dzd": 1})
    assert r.status_code == 400 and r.get_json()["code"] == "INVALID_REQUEST"


# ---- regression of existing endpoints
def test_existing_health_and_model_info_unchanged(client):
    assert client.get("/api/health").get_json()["status"] == "ok"
    info = client.get("/api/model-info").get_json()
    assert len(info["features"]) == 24
    assert info["thresholds"]["levels"]["BLOCK"].startswith("risk score >=")


def test_existing_assess_still_works_and_limits_size(client):
    ok = client.post("/api/assess", json={"amount": 850, "payer_id": "P-API-1", "receiver_id": "MER-DZ-0001",
                                          "payer_balance_dzd": 200000, "device_age_days": 400,
                                          "receiver_registered_merchant": True, "qr_signed": True,
                                          "qr_signature_valid": True, "qr_label_match": True})
    assert ok.status_code == 200 and ok.get_json()["decision"] in ("APPROVE", "REVIEW", "BLOCK")
    bad = client.post("/api/assess", json={"amount": 850})
    assert bad.status_code == 400
    too_big = client.post("/api/assess", data="x" * 20000, content_type="application/json")
    assert too_big.status_code == 413


def test_existing_routes_present(client):
    rules = {r.rule for r in client.application.url_map.iter_rules()}
    for route in ("/", "/api/health", "/api/model-info", "/api/assess", "/api/assess"):
        assert route in rules
