"""Model v2 (payment-graph features). The default model stays v1; v2 is chosen with QTRUST_MODEL_VERSION=2."""
import pytest

from qtrust import config
from qtrust.engine import QRSimEngine
from qtrust.history import HistoryStore
from qtrust.model_source import resolve_model_files

T0 = 1767225600 + 100 * 86400  # a fixed day, well after the start of the period
GRAPH = ["r_payments_7d", "r_new_payers_7d", "r_first_time_share_7d", "r_repeat_share_all", "p_new_receivers_24h"]


def _tx(payer, receiver, t, amount=1000):
    return {"amount": amount, "category": "grocery", "t": t, "payer_id": payer, "receiver_id": receiver,
            "device_id": "d", "device_age_days": 400, "payer_balance_dzd": 80000, "is_p2p": False,
            "receiver_registered_merchant": True, "receiver_account_age_days": 900, "qr_signed": True,
            "qr_signature_valid": True, "qr_label_match": True}


@pytest.fixture()
def v2(monkeypatch):
    monkeypatch.setattr(config, "MODEL_VERSION", "2")
    return QRSimEngine(history=HistoryStore(":memory:", salt="test"))


def _features(engine, tx):
    return engine.assess(engine.validate(tx))["features"]


def test_default_is_still_model_v1():
    assert config.MODEL_VERSION == "1"
    engine = QRSimEngine(history=HistoryStore(":memory:", salt="test"))
    assert engine.version == "1.0.0"
    assert all(f not in engine.meta["features"] for f in GRAPH)


def test_v2_loads_with_graph_features(v2):
    assert v2.version == "2.0.0"
    assert all(f in v2.meta["features"] for f in GRAPH)
    assert len(v2.meta["features"]) == 29


def test_v2_policy_comes_from_validation(v2):
    p = v2.meta["policy"]
    assert p["review_from"] < p["block_from"]
    assert "validation" in p["chosen_on"]


def test_unknown_version_is_refused(monkeypatch):
    with pytest.raises(ValueError):
        resolve_model_files("3")


def test_receiver_history_counts_only_earlier_payments(v2):
    h = v2.history
    v2.commit(_tx("A", "R", T0))                       # A's first time to R
    v2.commit(_tx("A", "R", T0 + 3600))                # A again
    v2.commit(_tx("B", "R", T0 + 7200))                # a new payer
    f = _features(v2, _tx("C", "R", T0 + 10800))       # scored after three earlier payments
    assert f["r_payments_7d"] == 3
    assert f["r_new_payers_7d"] == 2
    assert f["r_first_time_share_7d"] == pytest.approx(2 / 3, abs=1e-5)
    assert f["r_repeat_share_all"] == pytest.approx(1 - 2 / 3, abs=1e-5)


def test_same_second_payments_are_not_counted(v2):
    v2.commit(_tx("A", "R", T0))
    v2.commit(_tx("B", "R", T0))                        # same second as the payment scored below
    f = _features(v2, _tx("C", "R", T0))
    assert f["r_payments_7d"] == 0 and f["r_first_time_share_7d"] == -1.0


def test_window_is_seven_days(v2):
    v2.commit(_tx("A", "R", T0))
    f = _features(v2, _tx("C", "R", T0 + 8 * 86400))
    assert f["r_payments_7d"] == 0
    assert f["r_repeat_share_all"] == pytest.approx(0.0)  # all-time view still sees the earlier payment


def test_payer_fan_out_counts_first_time_receivers_in_24h(v2):
    v2.commit(_tx("A", "R1", T0))                       # first time to R1
    v2.commit(_tx("A", "R2", T0 + 3600))                # first time to R2
    v2.commit(_tx("A", "R1", T0 + 7200))                # not first time
    f = _features(v2, _tx("A", "R3", T0 + 10800))
    assert f["p_new_receivers_24h"] == 2


def test_no_history_gives_unknown_shares(v2):
    f = _features(v2, _tx("NEW", "NEWR", T0))
    assert f["r_payments_7d"] == 0
    assert f["r_first_time_share_7d"] == -1.0 and f["r_repeat_share_all"] == -1.0
