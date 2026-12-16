"""Flask API contract: /api/assess (read-only), /api/commit (writes history), /api/model-info, error handling."""
import pytest

import app as api


@pytest.fixture()
def client():
    api.app.config["TESTING"] = True
    api.ENGINE.history.reset()
    with api.app.test_client() as c:
        yield c


PAYMENT = {"amount": 850, "category": "grocery", "payer_id": "API-PAYER-1", "receiver_id": "MER-DZ-0001",
           "device_id": "usual-phone", "device_age_days": 400, "payer_balance_dzd": 60000,
           "receiver_registered_merchant": True, "qr_signed": True, "qr_signature_valid": True,
           "qr_label_match": True}


def test_health(client):
    body = client.get("/api/health").get_json()
    assert body["status"] == "ok" and body["model"] == api.ENGINE.name


def test_model_info_describes_the_model(client):
    body = client.get("/api/model-info").get_json()
    assert len(body["features"]) == 24
    assert body["decisions"] == ["APPROVE", "REVIEW", "BLOCK"]
    assert body["data_status"].startswith("SYNTHETIC")


def test_assess_returns_a_decision_and_reasons(client):
    response = client.post("/api/assess", json=PAYMENT)
    assert response.status_code == 200
    body = response.get_json()
    assert body["decision"] in ("APPROVE", "REVIEW", "BLOCK")
    assert body["fraud_finding"] is False
    assert "reasons" in body and "signals" in body


def test_assess_does_not_write_history(client):
    client.post("/api/assess", json=PAYMENT)
    assert api.ENGINE.history.counts()["payments"] == 0


def test_commit_writes_history(client):
    response = client.post("/api/commit", json=PAYMENT)
    assert response.status_code == 200
    body = response.get_json()
    assert body["committed"] is True and body["history"]["payments"] == 1


def test_invalid_payment_is_refused_with_a_message(client):
    response = client.post("/api/assess", json=dict(PAYMENT, amount=-10))
    assert response.status_code == 400
    assert "amount" in response.get_json()["error"]


def test_malformed_json_is_refused(client):
    response = client.post("/api/assess", data="not json", content_type="application/json")
    assert response.status_code == 400


def test_oversized_body_is_refused(client):
    big = dict(PAYMENT, payer_id="x" * 20000)
    response = client.post("/api/assess", json=big)
    assert response.status_code in (400, 413)


def test_unknown_route_returns_json_404(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.get_json()["error"] == "not found"


def test_server_binds_only_to_loopback_in_source():
    import inspect
    src = inspect.getsource(api)
    assert 'host="127.0.0.1"' in src and "debug=False" in src
