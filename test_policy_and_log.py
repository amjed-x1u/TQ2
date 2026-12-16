"""Reasons read well and the decision log is append-only and free of amounts or identifiers."""
import json

from qtrust.policy import describe_signal
from qtrust.workflow import append_decision_log, audit_entry, new_store, read_decision_log, record_assessment


def test_known_features_have_plain_sentences():
    text = describe_signal("receiver_registered_merchant", 0.0, {}, {})
    assert text == "The receiver is not a registered merchant."
    assert describe_signal("payer_tx_count_1h", 5.0, {}, {}) == "The payer made 5 earlier payments in the last hour."


def test_unknown_feature_has_a_fallback():
    assert describe_signal("some_new_feature", 2.0, {}, {}) == "some new feature = 2."


def test_decision_log_is_append_only_and_has_no_amounts(tmp_path, engine, base_tx):
    path = str(tmp_path / "log.jsonl")
    store = new_store()
    result = engine.assess(engine.validate(base_tx))
    case = record_assessment(store, result)
    append_decision_log(store["audit"][-1], path=path)
    append_decision_log(store["audit"][-1], path=path)
    lines = read_decision_log(path=path)
    assert len(lines) == 2
    assert lines[0]["ref"] == case["ref"]
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert "850" not in text and "PAYER-TEST-01" not in text and "MER-DZ-0001" not in text


def test_audit_entry_contains_no_transaction_fields(engine, base_tx):
    store = new_store()
    case = record_assessment(store, engine.assess(engine.validate(base_tx)))
    entry = audit_entry(case, event="ASSESSED")
    assert "transaction" not in entry and "amount" not in json.dumps(entry)
