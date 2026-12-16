"""Decision agent: rules, guardrails, Claude fallback, control modes and the review-queue page.

No test calls the Claude API: a fake client stands in for it.
"""
import json
import os
from types import SimpleNamespace

import pytest

from qtrust import agent
from qtrust.workflow import (AGENT_APPROVED, AGENT_BLOCKED, ESCALATED, LEGITIMATE, OPEN, InvalidAction,
                             apply_disposition, new_store, record_agent_decision, record_assessment)

TH = {"review_from": 0.02057332545518875, "block_from": 0.467366486787796}
CLEAN_TX = {"amount": 850.0, "category": "grocery", "is_p2p": False, "payer_balance_dzd": 60000.0,
            "device_age_days": 400.0, "receiver_account_age_days": 900.0, "receiver_registered_merchant": True,
            "qr_signed": True, "qr_signature_valid": True, "qr_label_match": True,
            "payer_id": "P1", "receiver_id": "MER-1", "device_id": "dev-1"}
RISKY_TX = dict(CLEAN_TX, amount=95000.0, category="p2p", is_p2p=True, payer_balance_dzd=96000.0, device_age_days=2.0,
                receiver_account_age_days=2.0, receiver_registered_merchant=False, qr_signed=False,
                qr_signature_valid=False, qr_label_match=False)


def make_case(decision, score, tx=CLEAN_TX):
    return {"decision": decision, "risk_score": score, "thresholds": dict(TH), "transaction": dict(tx),
            "reasons": ["model reason"]}


def fake_client(payload=None, stop_reason="end_turn", error=None):
    def create(**kwargs):
        if error:
            raise error
        return SimpleNamespace(stop_reason=stop_reason,
                               content=[SimpleNamespace(type="text", text=json.dumps(payload))])
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))


# ------------------------------------------------------------------ rules engine

def test_model_block_stays_block():
    out = agent.decide(make_case("BLOCK", 0.99, RISKY_TX), engine="rules")
    assert out["decision"] == "BLOCK" and out["source"] == "rules"


def test_clean_low_score_is_approved():
    assert agent.decide(make_case("APPROVE", 0.001), engine="rules")["decision"] == "APPROVE"


def test_tampered_qr_is_always_blocked():
    tx = dict(CLEAN_TX, qr_signature_valid=False)
    assert agent.decide(make_case("APPROVE", 0.001, tx), engine="rules")["decision"] == "BLOCK"


def test_low_review_band_with_no_risk_facts_is_approved():
    assert agent.decide(make_case("REVIEW", 0.025), engine="rules")["decision"] == "APPROVE"


def test_high_review_band_with_risk_facts_is_blocked():
    assert agent.decide(make_case("REVIEW", 0.4, RISKY_TX), engine="rules")["decision"] == "BLOCK"


def test_mixed_evidence_goes_to_a_human():
    tx = dict(CLEAN_TX, device_age_days=2.0)  # one risk fact, middle of the band
    assert agent.decide(make_case("REVIEW", 0.1, tx), engine="rules")["decision"] == "REVIEW"


def test_model_approve_with_several_risk_facts_goes_to_review():
    assert agent.decide(make_case("APPROVE", 0.01, RISKY_TX), engine="rules")["decision"] == "REVIEW"


# ------------------------------------------------------------------ Claude engine and guardrails

def test_claude_decision_is_used():
    client = fake_client({"decision": "REVIEW", "reasons": ["Mixed evidence."]})
    out = agent.decide(make_case("REVIEW", 0.1), engine="claude", client=client)
    assert out == {"decision": "REVIEW", "rationale": ["Mixed evidence."], "source": "claude"}


def test_claude_cannot_approve_a_model_block():
    client = fake_client({"decision": "APPROVE", "reasons": ["Looks fine."]})
    out = agent.decide(make_case("BLOCK", 0.9), engine="claude", client=client)
    assert out["decision"] == "REVIEW"
    assert any("Guardrail" in r for r in out["rationale"])


def test_claude_cannot_approve_a_tampered_qr():
    client = fake_client({"decision": "APPROVE", "reasons": ["Looks fine."]})
    tx = dict(CLEAN_TX, qr_signature_valid=False)
    assert agent.decide(make_case("APPROVE", 0.001, tx), engine="claude", client=client)["decision"] == "BLOCK"


@pytest.mark.parametrize("client", [
    fake_client(error=RuntimeError("network down")),
    fake_client({"decision": "MAYBE", "reasons": ["?"]}),
    fake_client({"decision": "APPROVE", "reasons": []}),
    fake_client({"decision": "APPROVE", "reasons": ["x"]}, stop_reason="refusal"),
])
def test_claude_failure_falls_back_to_rules_and_says_so(client):
    out = agent.decide(make_case("BLOCK", 0.99, RISKY_TX), engine="claude", client=client)
    assert out["decision"] == "BLOCK"
    assert out["source"].startswith("rules (Claude unavailable")


def test_claude_sees_no_identifiers():
    facts = agent.case_facts(make_case("REVIEW", 0.1, RISKY_TX))
    text = json.dumps(facts)
    for secret in ("P1", "MER-1", "dev-1", "payer_id", "receiver_id", "device_id"):
        assert secret not in text


def test_engine_defaults_to_rules(monkeypatch):
    monkeypatch.delenv("QTRUST_AGENT_ENGINE", raising=False)
    assert agent.engine_name() == "rules"
    monkeypatch.setenv("QTRUST_AGENT_ENGINE", "claude")
    assert agent.engine_name() == "claude"


# ------------------------------------------------------------------ control modes in the workflow

def _store_with_case(service_result):
    store = new_store()
    return store, record_assessment(store, service_result)


@pytest.fixture
def risky_result():
    from qtrust.engine import QRSimEngine
    from qtrust.history import HistoryStore
    engine = QRSimEngine(history=HistoryStore(":memory:"))
    payload = {k: v for k, v in RISKY_TX.items()}
    payload.update({"t": 1767000000, "payer_wilaya": 16, "receiver_wilaya": 31})
    return engine.assess(engine.validate(payload))


def test_human_mode_only_recommends(risky_result):
    store, case = _store_with_case(risky_result)
    record_agent_decision(store, case["ref"], "BLOCK", ["r"], "rules", "human")
    assert case["status"] == OPEN
    assert case["agent"]["applied"] is False
    assert store["audit"][-1]["event"] == "AGENT_RECOMMENDATION"


def test_agent_mode_applies_block_and_analyst_can_override(risky_result):
    store, case = _store_with_case(risky_result)
    record_agent_decision(store, case["ref"], "BLOCK", ["r"], "rules", "agent")
    assert case["status"] == AGENT_BLOCKED
    assert store["audit"][-1]["event"] == "AGENT_DECISION"
    apply_disposition(store, case["ref"], LEGITIMATE, "analyst override")
    assert case["status"] == LEGITIMATE


def test_agent_mode_applies_approve(risky_result):
    store, case = _store_with_case(risky_result)
    record_agent_decision(store, case["ref"], "APPROVE", ["r"], "rules", "agent")
    assert case["status"] == AGENT_APPROVED


def test_agent_review_leaves_the_case_with_a_human(risky_result):
    store, case = _store_with_case(risky_result)
    record_agent_decision(store, case["ref"], "REVIEW", ["r"], "rules", "agent")
    assert case["status"] == OPEN


def test_agent_never_overrides_a_human_escalation(risky_result):
    store, case = _store_with_case(risky_result)
    apply_disposition(store, case["ref"], ESCALATED)
    record_agent_decision(store, case["ref"], "APPROVE", ["r"], "rules", "agent")
    assert case["status"] == ESCALATED
    assert case["agent"]["applied"] is False


def test_agent_cannot_confirm_fraud(risky_result):
    store, case = _store_with_case(risky_result)
    with pytest.raises(InvalidAction):
        record_agent_decision(store, case["ref"], "CONFIRMED_FRAUD", ["r"], "rules", "agent")
    with pytest.raises(InvalidAction):
        record_agent_decision(store, case["ref"], "BLOCK", ["r"], "rules", "robot")


def test_audit_line_holds_no_amounts(risky_result):
    store, case = _store_with_case(risky_result)
    record_agent_decision(store, case["ref"], "BLOCK", ["Amount 95000 DZD is high."], "rules", "agent")
    line = json.dumps(store["audit"][-1])
    assert "95000" not in line and "Amount" not in line


# ------------------------------------------------------------------ review-queue page

def test_review_queue_agent_mode_decides_open_cases(risky_result, tmp_path, monkeypatch):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    from qtrust import config
    monkeypatch.setattr(config, "DECISION_LOG_PATH", str(tmp_path / "log.jsonl"))
    monkeypatch.delenv("QTRUST_AGENT_ENGINE", raising=False)
    store, case = _store_with_case(risky_result)
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "review_queue.py"), default_timeout=180)
    at.session_state["store"] = store
    at.session_state["agent_mode"] = "agent"
    at.run()
    assert [e.value for e in at.exception] == []
    assert store["cases"][case["ref"]]["status"] == AGENT_BLOCKED


def test_review_queue_agent_mode_applies_an_earlier_recommendation(risky_result, tmp_path, monkeypatch):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    from qtrust import config
    monkeypatch.setattr(config, "DECISION_LOG_PATH", str(tmp_path / "log.jsonl"))
    monkeypatch.delenv("QTRUST_AGENT_ENGINE", raising=False)
    store, case = _store_with_case(risky_result)
    record_agent_decision(store, case["ref"], "BLOCK", ["r"], "rules", "human")  # recommendation only
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "review_queue.py"), default_timeout=180)
    at.session_state["store"] = store
    at.session_state["agent_mode"] = "agent"
    at.run()
    assert store["cases"][case["ref"]]["status"] == AGENT_BLOCKED


def test_review_queue_human_mode_changes_nothing(risky_result):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    from qtrust import config
    store, case = _store_with_case(risky_result)
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "review_queue.py"), default_timeout=180)
    at.session_state["store"] = store
    at.run()
    assert [e.value for e in at.exception] == []
    assert store["cases"][case["ref"]]["status"] == OPEN


# ------------------------------------------------------------------ Grok engine (xAI): no network in tests

FAKE_KEY = "test-not-a-real-key"


def _grok_reply(content, finish="stop"):
    return {"choices": [{"message": {"content": content}, "finish_reason": finish}]}


def test_engine_can_be_grok(monkeypatch):
    monkeypatch.setenv("QTRUST_AGENT_ENGINE", "Grok")
    assert agent.engine_name() == "grok"
    monkeypatch.setenv("QTRUST_AGENT_ENGINE", "something-else")
    assert agent.engine_name() == "rules"


def test_grok_decides_and_sends_only_facts(monkeypatch):
    monkeypatch.setenv(agent.GROK_KEY_ENV, FAKE_KEY)
    monkeypatch.delenv(agent.GROK_MODEL_ENV, raising=False)
    seen = {}

    def post(url, headers, body):
        seen.update(url=url, headers=headers, body=body)
        return _grok_reply(json.dumps({"decision": "REVIEW", "reasons": ["Mixed evidence."]}))

    out = agent.decide(make_case("REVIEW", 0.1, RISKY_TX), engine="grok", post=post)
    assert out["source"] == "grok" and out["decision"] == "REVIEW"
    assert seen["url"] == "https://api.x.ai/v1/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer " + FAKE_KEY
    assert seen["body"]["model"] == agent.GROK_DEFAULT_MODEL
    assert seen["body"]["response_format"]["type"] == "json_schema"
    sent = json.dumps(seen["body"]["messages"])
    for secret in ("P1", "MER-1", "dev-1", "payer_id", "receiver_id", "device_id"):
        assert secret not in sent


def test_grok_model_can_be_changed(monkeypatch):
    monkeypatch.setenv(agent.GROK_MODEL_ENV, "grok-test")
    assert agent.grok_model() == "grok-test"


def test_grok_without_key_falls_back_to_rules(monkeypatch):
    monkeypatch.delenv(agent.GROK_KEY_ENV, raising=False)
    called = []
    out = agent.decide(make_case("BLOCK", 0.99, RISKY_TX), engine="grok", post=lambda *a: called.append(a))
    assert not called, "no request without a key"
    assert out["decision"] == "BLOCK" and out["source"] == "rules (Grok unavailable: RuntimeError)"


def test_grok_bad_answer_or_error_falls_back(monkeypatch):
    monkeypatch.setenv(agent.GROK_KEY_ENV, FAKE_KEY)
    for post in (lambda *a: _grok_reply('{"decision": "MAYBE", "reasons": ["x"]}'),
                 lambda *a: _grok_reply("not json"),
                 lambda *a: _grok_reply("{}", finish="length")):
        out = agent.decide(make_case("REVIEW", 0.1, RISKY_TX), engine="grok", post=post)
        assert out["source"].startswith("rules (Grok unavailable")

    def boom(*a):
        raise OSError("network down")
    out = agent.decide(make_case("REVIEW", 0.1, RISKY_TX), engine="grok", post=boom)
    assert out["source"] == "rules (Grok unavailable: OSError)"


def test_guardrails_still_apply_to_grok(monkeypatch):
    monkeypatch.setenv(agent.GROK_KEY_ENV, FAKE_KEY)
    post = lambda *a: _grok_reply(json.dumps({"decision": "APPROVE", "reasons": ["Looks fine."]}))  # noqa: E731
    out = agent.decide(make_case("BLOCK", 0.99, RISKY_TX), engine="grok", post=post)
    assert out["decision"] == "REVIEW" and out["source"] == "grok"
