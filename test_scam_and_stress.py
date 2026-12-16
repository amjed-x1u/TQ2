"""Scam warning (option 4) and the stress test with unseen fraud patterns (option 7)."""
import json
import os
from types import SimpleNamespace

import pytest

from qtrust import scam, stress

SAFE = {"amount": 850.0, "balance": 200000.0, "payee_verified": True, "receiver_account_age_days": 900}


# ------------------------------------------------------------------ scam check
def test_shopping_at_a_verified_shop_gives_no_warning():
    assert scam.assess("shop_here", SAFE) == {"level": "none", "patterns": []}


@pytest.mark.parametrize("purpose,pattern", [("fine_or_bill", "fine_by_qr"), ("asked_by_caller", "caller_pressure"),
                                             ("prize_or_investment", "prize_upfront")])
def test_classic_scam_stories_stop(purpose, pattern):
    out = scam.assess(purpose, SAFE)
    assert out["level"] == "stop" and out["patterns"][0] == pattern


def test_online_seller_is_caution_alone_and_stop_with_a_risky_payment():
    assert scam.assess("online_seller", SAFE)["level"] == "caution"
    risky = dict(SAFE, amount=190000.0)
    out = scam.assess("online_seller", risky)
    assert out["level"] == "stop" and "drains_account" in out["patterns"]


def test_new_and_unverified_receivers_are_named():
    out = scam.assess("other", dict(SAFE, payee_verified=False, receiver_account_age_days=5))
    assert out["patterns"] == ["unverified_payee", "new_receiver"] and out["level"] == "caution"


def test_shop_here_never_adds_payment_patterns():
    # Shopping is covered by the QR checks; the scam check does not second-guess it.
    assert scam.assess("shop_here", dict(SAFE, amount=199000.0, payee_verified=False))["level"] == "none"


def test_unknown_purpose_is_refused():
    with pytest.raises(ValueError):
        scam.assess("lottery", SAFE)


@pytest.mark.parametrize("lang", scam.LANGS)
def test_every_pattern_has_text_in_every_language(lang):
    table = scam.texts(lang)
    for key in scam.PATTERNS + ("title_stop", "title_caution", "ack"):
        assert table[key].strip(), (lang, key)
    if lang != "en":  # really translated, not the English fallback
        assert table["fine_by_qr"] != scam.texts("en")["fine_by_qr"]


def _fake_client(payload=None, stop_reason="end_turn", error=None):
    def create(**kwargs):
        create.kwargs = kwargs
        if error:
            raise error
        return SimpleNamespace(stop_reason=stop_reason,
                               content=[SimpleNamespace(type="text", text=json.dumps(payload or {}))])
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))), create


def test_claude_rewrites_but_keeps_the_rules_level():
    result = scam.assess("asked_by_caller", SAFE)
    client, create = _fake_client({"title": "حبس!", "lines": ["سكّر التيليفون."]})
    out = scam.localized_warning(result, "dz", engine="claude", client=client)
    assert out["source"] == "claude" and out["lines"] == ["سكّر التيليفون."]
    sent = json.loads(create.kwargs["messages"][0]["content"])
    assert sent["level"] == "stop" and "200000" not in create.kwargs["messages"][0]["content"]
    assert create.kwargs["model"] == "claude-opus-5-5" and create.kwargs["fallbacks"] == "default"


@pytest.mark.parametrize("client_args", [dict(error=RuntimeError("down")), dict(stop_reason="refusal"),
                                         dict(payload={"title": "x", "lines": []})])
def test_claude_failure_falls_back_to_rule_texts(client_args):
    result = scam.assess("fine_or_bill", SAFE)
    client, _ = _fake_client(**client_args)
    out = scam.localized_warning(result, "fr", engine="claude", client=client)
    assert out["source"].startswith("rules (Claude unavailable")
    assert out["lines"] == [scam.texts("fr")["fine_by_qr"]]


def test_customer_page_locks_confirm_until_the_scam_warning_is_acknowledged():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    from qtrust import config
    from qtrust.qr.registry import MerchantRegistry
    from qtrust.qr.static import issue_static
    _, sticker = issue_static(MerchantRegistry(), "MER-DZ-0001")
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "customer_qr.py"), default_timeout=180)
    at.run()
    at.text_area(key="cust_qr_text").set_value(sticker)
    at.button(key="cust_check").click().run()
    assert not at.button(key="cust_confirm").disabled  # shopping: no warning
    purpose = [s for s in at.selectbox if s.key and s.key.startswith("scam_purpose_")][0]
    purpose.set_value("asked_by_caller").run()
    assert at.button(key="cust_confirm").disabled
    ack = [c for c in at.checkbox if c.key and c.key.startswith("scam_ack_")][0]
    ack.check().run()
    assert not at.button(key="cust_confirm").disabled
    assert not at.exception



# ------------------------------------------------------------------ warning signs (impersonation scams)
@pytest.mark.parametrize("sign,pattern", list(scam.SIGN_PATTERNS.items()))
def test_any_warning_sign_stops_even_when_shopping(sign, pattern):
    out = scam.assess("shop_here", SAFE, [sign])
    assert out == {"level": "stop", "patterns": [pattern]}


def test_signs_come_first_in_a_fixed_order_without_duplicates():
    out = scam.assess("asked_by_caller", SAFE, ["asked_code", "on_call", "asked_code"])
    assert out["patterns"] == ["live_coaching", "code_request", "caller_pressure"]


def test_no_sign_keeps_the_old_result():
    for purpose in scam.PURPOSES:
        assert scam.assess(purpose, SAFE, []) == scam.assess(purpose, SAFE)


def test_unknown_sign_is_refused():
    with pytest.raises(ValueError):
        scam.assess("shop_here", SAFE, ["aliens"])


@pytest.mark.parametrize("lang", scam.LANGS)
def test_every_sign_text_is_translated(lang):
    for pattern in scam.SIGN_PATTERNS.values():
        assert scam.texts(lang)[pattern].strip()
        if lang != "en":
            assert scam.texts(lang)[pattern] != scam.texts("en")[pattern], (lang, pattern)


def test_customer_page_stops_a_coached_shopper_until_acknowledged():
    """The scammer said "choose shopping", but the payer ticks that someone asked for a code."""
    from streamlit.testing.v1 import AppTest
    from qtrust import config
    from qtrust.qr.registry import MerchantRegistry
    from qtrust.qr.static import issue_static
    _, sticker = issue_static(MerchantRegistry(), "MER-DZ-0001")
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "customer_qr.py"), default_timeout=180)
    at.run()
    at.text_area(key="cust_qr_text").set_value(sticker)
    at.button(key="cust_check").click().run()
    assert not at.button(key="cust_confirm").disabled
    signs = [g for g in at.button_group if g.key and g.key.startswith("scam_signs_")][0]
    signs.set_value(["asked_code"]).run()
    assert at.button(key="cust_confirm").disabled
    assert any("Never share your secret code" in m.value for m in at.markdown)
    [c for c in at.checkbox if c.key and c.key.startswith("scam_ack_")][0].check().run()
    assert not at.button(key="cust_confirm").disabled
    signs = [g for g in at.button_group if g.key and g.key.startswith("scam_signs_")][0]
    signs.set_value(["asked_code", "on_call"]).run()
    assert at.button(key="cust_confirm").disabled  # a new sign asks again
    assert not at.exception

# ------------------------------------------------------------------ stress test
def test_stress_patterns_run_through_the_engine_and_are_repeatable():
    spec = stress.PATTERNS["ato_drain"]
    a = stress.run_pattern(spec, n=20, seed=11)
    b = stress.run_pattern(spec, n=20, seed=11)
    assert a == b
    assert a["payments"] == 20 and a["approve"] + a["review"] + a["block"] == 20


def test_burst_patterns_score_every_payment():
    out = stress.run_pattern(stress.PATTERNS["slow_drip"], n=10, seed=3)
    assert out["payments"] == 10 * stress.PATTERNS["slow_drip"]["burst"]


def test_control_and_fraud_patterns_are_labelled():
    assert stress.PATTERNS["control_shopping"]["fraud"] is False
    assert all(spec["fraud"] for name, spec in stress.PATTERNS.items() if name != "control_shopping")


def test_precision_at_rate_by_hand():
    assert stress.precision_at_rate(1.0, 0.0, 0.01) == 1.0
    assert stress.precision_at_rate(0.9, 0.01, 0.01) == pytest.approx(0.009 / (0.009 + 0.0099))
    assert stress.precision_at_rate(0.0, 0.0, 0.01) == 0.0


def test_stress_page_runs_a_custom_pattern():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    from qtrust import config
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "fraud_stress.py"), default_timeout=300)
    at.run()
    assert not at.exception
    at.number_input[2].set_value(20)  # simulated payers, to keep the test quick
    at.button[0].click().run()
    assert not at.exception
    assert at.session_state["stress_custom_result"]["payments"] == 20


def test_simulation_page_shows_the_fraud_rate_table():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    from qtrust import config
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "model_simulation.py"), default_timeout=300)
    at.run()
    at.slider[0].set_value(500)
    at.button[0].click().run()  # run the simulation first
    assert not at.exception
    at.select_slider(key="sim_rate").set_value(0.08).run()
    assert not at.exception
    table = at.dataframe[-2].value  # the fraud-rate table sits just before the sample table
    assert len(table) == 2 and table.iloc[0, 3].endswith("%")


def test_no_app_file_looks_like_a_test_to_pytest():
    # pytest imports files named test_*.py or *_test.py; a Streamlit page imported that way breaks later tests.
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    bad = [p.name for folder in ("app_pages", "qtrust", "ui") for p in (root / folder).rglob("*.py")
           if p.name.startswith("test_") or p.name.endswith("_test.py")]
    assert not bad
