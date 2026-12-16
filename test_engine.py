"""Risk engine: input rules, decisions, reasons, and the rule that scoring never writes history."""
import pytest

from qtrust.demo import hard_case
from qtrust.engine import QRSimEngine, ValidationError
from qtrust.history import HistoryStore
from qtrust.policy import DECISIONS, TwoThresholdPolicy


def test_valid_payment_is_accepted_and_scored(engine, base_tx):
    tx = engine.validate(base_tx)
    result = engine.assess(tx)
    assert result["decision"] in DECISIONS
    assert 0.0 < result["risk_score"] < 1.0
    assert result["fraud_finding"] is False
    assert result["model"]["engine"] == "qrsim"
    assert len(result["reasons"]) <= 3
    assert result["thresholds"]["review_from"] < result["thresholds"]["block_from"]


@pytest.mark.parametrize("field,value", [
    ("amount", 0), ("amount", -5), ("amount", "850"), ("amount", True), ("amount", float("nan")),
    ("category", "casino"), ("payer_wilaya", 59), ("payer_wilaya", True), ("receiver_id", "bad id!"),
    ("payer_id", ""), ("payer_id", "x" * 65), ("payer_balance_dzd", -1), ("is_p2p", "yes"),
    ("qr_signed", 1), ("t", -1), ("device_age_days", -3),
])
def test_invalid_fields_are_refused(engine, base_tx, field, value):
    raw = dict(base_tx, **{field: value})
    with pytest.raises(ValidationError):
        engine.validate(raw)


def test_payer_balance_is_required_because_the_model_uses_it(engine, base_tx):
    raw = dict(base_tx)
    raw.pop("payer_balance_dzd")
    with pytest.raises(ValidationError, match="payer_balance_dzd is required"):
        engine.validate(raw)


def test_required_fields_are_refused(engine, base_tx):
    for key in ("amount", "payer_id", "receiver_id"):
        raw = dict(base_tx)
        raw.pop(key)
        with pytest.raises(ValidationError):
            engine.validate(raw)


def test_defaults_fill_missing_optional_fields(engine, base_tx):
    raw = {"amount": 300, "payer_id": "P1", "receiver_id": "R1", "payer_balance_dzd": 5000}
    tx = engine.validate(raw)
    assert tx["category"] == "grocery"
    assert tx["device_id"] == "main-device"
    assert tx["qr_label_match"] is True
    assert tx["receiver_account_age_days"] == 700


def test_assess_never_writes_history(engine, base_tx):
    tx = engine.validate(base_tx)
    before = engine.history.counts()
    engine.assess(tx)
    engine.assess(tx)
    assert engine.history.counts() == before


def test_commit_writes_history_and_changes_later_scores(engine, base_tx):
    tx = engine.validate(base_tx)
    assert engine.history.counts()["payments"] == 0
    engine.commit(tx)
    assert engine.history.counts()["payments"] == 1
    later = engine.validate(dict(base_tx, t=base_tx["t"] + 3600))
    assert engine.assess(later)["features"]["payer_prev_count"] == 1


def test_critical_qr_signals_never_lower_risk(engine, base_tx):
    good = engine.assess(engine.validate(base_tx))["risk_score"]
    unsigned = engine.assess(engine.validate(dict(base_tx, qr_signed=False, qr_signature_valid=False,
                                                  receiver_registered_merchant=False)))["risk_score"]
    assert unsigned > good


def test_policy_boundaries_are_inclusive_on_the_upper_band():
    policy = TwoThresholdPolicy(0.02, 0.5)
    assert policy.decide(0.0199) == "APPROVE"
    assert policy.decide(0.02) == "REVIEW"
    assert policy.decide(0.4999) == "REVIEW"
    assert policy.decide(0.5) == "BLOCK"


def test_policy_rejects_bad_thresholds():
    with pytest.raises(ValueError):
        TwoThresholdPolicy(0.5, 0.2)
    with pytest.raises(ValueError):
        TwoThresholdPolicy(0.0, 0.5)


def test_engine_info_lists_features_and_decisions(engine):
    info = engine.info()
    assert len(info["features"]) == 24
    assert info["decisions"] == ["APPROVE", "REVIEW", "BLOCK"]
    assert info["data_status"].startswith("SYNTHETIC")


def test_hard_case_clear_scenario_is_blocked(engine):
    runs = hard_case(engine, "A")
    assert all(r["decision"] == "BLOCK" for r in runs)


def test_hard_case_borderline_scenario_is_not_blocked(engine):
    runs = hard_case(engine, "B")
    assert all(r["decision"] != "BLOCK" for r in runs)
    assert any(r["reasons"] for r in runs)  # the burst is still shown to the analyst


def test_every_shipped_merchant_category_reaches_the_model():
    """A registry category the model does not know must be mapped, or every payment to that merchant fails."""
    import json
    from qtrust.qr.pipeline import model_category
    from qtrust import config
    with open(config.REGISTRY_PATH, encoding="utf-8") as f:
        data = json.load(f)
    merchants = data["merchants"] if isinstance(data, dict) and "merchants" in data else list(data.values())
    engine = QRSimEngine(history=HistoryStore(":memory:"))
    for m in merchants:
        category = model_category((m.get("metadata") or {}).get("category", "grocery"))
        assert category in engine.categories, (m.get("merchant_id"), category)
