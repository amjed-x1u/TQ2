"""Shared warning list between banks (option 8) and merchant sticker self-check (option 9)."""
import os
import time

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from qtrust import config, consortium
from qtrust.merchant_check import RENEW_DAYS, check_sticker
from qtrust.qr.registry import MerchantRegistry
from qtrust.qr.scenarios import forged_sticker
from qtrust.qr.static import issue_static

REVIEW_FROM = 0.02057332545518875


# ------------------------------------------------------------------ option 8: the list itself
def test_token_is_keyed_stable_and_hides_the_account():
    a = consortium.token("R-18664", key=b"k1")
    assert a == consortium.token("R-18664", key=b"k1")
    assert a != consortium.token("R-18664", key=b"k2")
    assert a != consortium.token("R-18665", key=b"k1")
    assert "18664" not in a and len(a) == 32


def test_token_uses_the_configured_key(monkeypatch):
    monkeypatch.setenv(config.CONSORTIUM_KEY_ENV, "secret-one")
    one = consortium.token("R-1")
    monkeypatch.setenv(config.CONSORTIUM_KEY_ENV, "secret-two")
    assert consortium.token("R-1") != one


def test_shared_list_publish_check_and_expiry():
    lst = consortium.SharedList(key=b"k")
    lst.publish("R-7", bank="Bank A", reason="mule_watch", day=10, days=5)
    assert [e.bank for e in lst.check("R-7", 10)] == ["Bank A"]
    assert lst.check("R-7", 14) and not lst.check("R-7", 15) and not lst.check("R-7", 9)
    assert not lst.check("R-8", 11)
    lst.publish("R-7", bank="Bank B", reason="confirmed_fraud", day=12)
    assert {e.bank for e in lst.check("R-7", 13)} == {"Bank A", "Bank B"}


def test_entries_hold_no_account_number():
    lst = consortium.SharedList(key=b"k")
    lst.publish("R-424242", bank="Bank C", reason="mule_watch", day=1)
    (entry,) = lst.entries()
    assert set(entry) == {"token", "reason", "bank", "listed_day", "expires_day"}
    assert "424242" not in str(entry)


def test_unknown_reason_is_refused():
    with pytest.raises(ValueError):
        consortium.SharedList(key=b"k").publish("R-1", bank="A", reason="gossip", day=1)


def test_bank_assignment_is_stable_and_spread():
    ids = list(range(3000))
    banks = consortium.bank_of(ids)
    assert list(banks) == list(consortium.bank_of(ids))
    counts = pd.Series(banks).value_counts()
    assert set(counts.index) == {0, 1, 2} and counts.min() > 800


def test_pooled_counts_add_up_to_one_bank_seeing_everything():
    # Two banks, each with its own payers, paying the same receiver 9.
    frame = pd.DataFrame({
        "day": [5, 5, 6, 6, 6], "payer": [1, 2, 3, 4, 4], "receiver": [9, 9, 9, 9, 8],
        "receiver_new_for_payer": [1, 1, 1, 0, 1], "score": [0.5, 0.3, 0.4, 0.1, 0.0],
        "payer_bank": [0, 0, 1, 1, 1], "receiver_bank": [2, 2, 2, 2, 2],
    })
    pooled = consortium.pooled_features([consortium.bank_report(frame, b, 7, REVIEW_FROM) for b in (0, 1)])
    assert pooled.loc[9, "payers"] == 4 and pooled.loc[9, "payments"] == 4
    assert pooled.loc[9, "first_time"] == pytest.approx(0.75)
    assert pooled.loc[9, "mean_score"] == pytest.approx(1.3 / 4)
    report = consortium.bank_report(frame, 0, 7, REVIEW_FROM)
    assert set(report.columns) == {"payers", "payments", "first_time_payments", "score_sum"}


@pytest.fixture(scope="module")
def study():
    return consortium.study(REVIEW_FROM)


def test_study_sharing_counts_beats_alone(study):
    assert study["rule"] is not None and study["banks"] == 3
    alone, shared, pooled = study["alone"], study["shared"], study["pooled"]
    assert 0.5 < study["cross_bank_share"] < 0.8          # most mule money crosses banks
    assert pooled["mule_payments_held"] > alone["mule_payments_held"] + 0.05
    assert pooled["mule_payments_held_other_bank"] > alone["mule_payments_held_other_bank"]
    assert pooled["legit_held"] < shared["legit_held"]      # counts are cleaner than a union of verdicts
    assert pooled["legit_held"] < 0.005
    assert pooled["accounts_found"] >= alone["accounts_found"]
    assert study["accounts_active"] >= pooled["accounts_found"]


# ------------------------------------------------------------------ option 9: sticker self-check
@pytest.fixture(scope="module")
def registry():
    return MerchantRegistry()


def _status(report):
    return {r["id"]: r["status"] for r in report["rows"]}


def test_own_sticker_is_ok(registry):
    _, text = issue_static(registry, "MER-DZ-0001")
    report = check_sticker(text, registry, "MER-DZ-0001")
    assert report["verdict"] == "ok"
    assert set(_status(report).values()) == {"pass"}


def test_swapped_account_must_be_replaced(registry):
    report = check_sticker(forged_sticker(registry, "MER-DZ-0001"), registry, "MER-DZ-0001")
    status = _status(report)
    assert report["verdict"] == "replace_now"
    assert status["genuine"] == "fail" and status["pays_you"] == "fail" and status["yours"] == "pass"


def test_another_shops_genuine_sticker_must_be_replaced(registry):
    _, text = issue_static(registry, "MER-DZ-0002")
    report = check_sticker(text, registry, "MER-DZ-0001")
    status = _status(report)
    assert report["verdict"] == "replace_now" and report["shown_merchant"] == "MER-DZ-0002"
    assert status["genuine"] == "pass"
    assert status["yours"] == status["pays_you"] == status["your_name"] == "fail"


def test_unreadable_sticker_must_be_replaced(registry):
    report = check_sticker("https://example.com/pay", registry, "MER-DZ-0001")
    assert report["verdict"] == "replace_now" and _status(report)["readable"] == "fail"


def test_ageing_and_expired_stickers_need_renewal(registry):
    now = int(time.time())
    _, old = issue_static(registry, "MER-DZ-0001", now=now - (90 - RENEW_DAYS + 4) * 86400)
    report = check_sticker(old, registry, "MER-DZ-0001", now=now)
    assert report["verdict"] == "renew" and _status(report)["fresh"] == "warn"
    _, gone = issue_static(registry, "MER-DZ-0001", now=now - 100 * 86400)
    report = check_sticker(gone, registry, "MER-DZ-0001", now=now)
    assert report["verdict"] == "renew" and _status(report)["fresh"] == "fail"


# ------------------------------------------------------------------ pages
def _page(name):
    return os.path.join(config.ROOT, "app_pages", name)


@pytest.mark.parametrize("button, verdict", [("merch_demo_real", "ok"), ("merch_demo_swapped", "replace_now"),
                                             ("merch_demo_other", "replace_now")])
def test_merchant_page_demo_buttons(button, verdict):
    at = AppTest.from_file(_page("merchant_selfcheck.py"), default_timeout=60).run()
    assert not at.exception
    at.button(key=button).click().run()
    at.button(key="merch_check").click().run()
    assert not at.exception
    assert at.session_state["merch_report"]["verdict"] == verdict
    boxes = {"ok": at.success, "replace_now": at.error}[verdict]
    assert len(boxes) >= 1


def test_merchant_page_makes_a_fresh_sticker():
    at = AppTest.from_file(_page("merchant_selfcheck.py"), default_timeout=60).run()
    at.button(key="merch_make").click().run()
    assert not at.exception
    mid, text = at.session_state["merch_fresh"]
    assert text.startswith("QTRUST1-S")
    assert check_sticker(text, MerchantRegistry(), mid)["verdict"] == "ok"


def test_a_printed_sticker_reads_back_from_its_photo(registry):
    from qtrust.qr.image import decode_image, generate_png
    _, text = issue_static(registry, "MER-DZ-0005")
    assert check_sticker(decode_image(generate_png(text)), registry, "MER-DZ-0005")["verdict"] == "ok"
