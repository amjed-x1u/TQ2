"""Security: tamper-evident decision log, QR-check speed limit, Security center checklist."""
import json
import os

import pytest
from streamlit.testing.v1 import AppTest

from qtrust import audit, config, security, velocity
from qtrust.workflow import append_decision_log, read_decision_log


def entry(i):
    return {"ref": f"QT-{i}", "timestamp_utc": f"2026-12-16T0{i}:00:00", "event": "ASSESSED", "decision": "REVIEW",
            "risk_score": 0.2, "model_version": "t", "explanation": "", "from_status": "", "to_status": "OPEN",
            "reason": ""}


@pytest.fixture()
def log(tmp_path):
    path = str(tmp_path / "log.jsonl")
    for i in range(4):
        append_decision_log(entry(i), path)
    return path


def lines(path):
    with open(path, encoding="utf-8") as f:
        return f.readlines()


def write(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(rows)


def test_untouched_log_verifies_and_reads_as_before(log):
    assert audit.verify(log) == {"ok": True, "lines": 4, "chained": 4, "legacy": 0, "first_bad": None, "reason": ""}
    assert [e["ref"] for e in read_decision_log(log)] == ["QT-0", "QT-1", "QT-2", "QT-3"]


def test_caller_entry_is_not_changed(tmp_path):
    e = entry(1)
    append_decision_log(e, str(tmp_path / "x.jsonl"))
    assert "chain" not in e


def test_an_edited_line_is_found(log):
    rows = lines(log)
    row = json.loads(rows[2])
    row["decision"] = "APPROVE"  # someone hides a REVIEW
    rows[2] = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
    write(log, rows)
    out = audit.verify(log)
    assert not out["ok"] and out["first_bad"] == 3 and out["reason"] == "altered"


def test_a_deleted_line_is_found(log):
    rows = lines(log)
    del rows[1]
    write(log, rows)
    out = audit.verify(log)
    assert not out["ok"] and out["first_bad"] == 2 and out["reason"] == "broken_link"


def test_a_hand_added_line_is_found(log):
    write(log, lines(log) + [json.dumps(entry(9)) + "\n"])
    out = audit.verify(log)
    assert not out["ok"] and out["first_bad"] == 5 and out["reason"] == "unchained"


def test_a_damaged_line_is_found(log):
    rows = lines(log)
    rows[0] = rows[0][:20] + "\n"
    write(log, rows)
    assert audit.verify(log)["reason"] == "not_json"


def test_a_different_key_cannot_verify(log, monkeypatch):
    monkeypatch.setenv(audit.AUDIT_KEY_ENV, "another-secret")
    assert not audit.verify(log)["ok"]


def test_legacy_lines_before_the_chain_are_accepted(tmp_path):
    path = str(tmp_path / "old.jsonl")
    write(path, [json.dumps(entry(i)) + "\n" for i in range(2)])  # written before chaining existed
    append_decision_log(entry(5), path)
    append_decision_log(entry(6), path)
    out = audit.verify(path)
    assert out["ok"] and out["legacy"] == 2 and out["chained"] == 2


def test_missing_log_is_ok(tmp_path):
    assert audit.verify(str(tmp_path / "none.jsonl"))["ok"]


# ---- speed limit
def test_speed_limit_allows_then_refuses_then_recovers():
    times = []
    for i in range(3):
        assert velocity.allow(times, 100 + i, max_checks=3, window=60) == (True, 0)
    ok, wait = velocity.allow(times, 110, max_checks=3, window=60)
    assert not ok and wait == 51  # the first check leaves the window at 160
    assert velocity.allow(times, 161, max_checks=3, window=60)[0]


def test_customer_page_refuses_too_many_checks():
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "customer_qr.py"), default_timeout=180)
    at.session_state["cust_check_times"] = [__import__("time").time()] * velocity.MAX_CHECKS
    at.run()
    at.text_area(key="cust_qr_text").set_value("QTRUST1-S.x")
    at.button(key="cust_check").click().run()
    assert not at.exception
    assert any("Too many checks" in e.value for e in at.error)
    assert "cust_case" not in at.session_state


# ---- Security center
def test_posture_flags_demo_settings(monkeypatch):
    for env in (audit.AUDIT_KEY_ENV, config.HISTORY_SALT_ENV, config.CONSORTIUM_KEY_ENV):
        monkeypatch.delenv(env, raising=False)
    checks = {c["id"]: c["status"] for c in security.posture({"server.enableXsrfProtection": True,
                                                              "client.showErrorDetails": False})}
    assert checks["audit_key"] == checks["history_salt"] == checks["consortium_key"] == "warn"
    assert checks["signing_keys"] == checks["data_files"] == checks["xsrf"] == checks["error_details"] == "pass"
    assert checks["api_auth"] == "warn"


def test_posture_passes_when_secrets_are_set(monkeypatch):
    monkeypatch.setenv(audit.AUDIT_KEY_ENV, "a")
    monkeypatch.setenv(config.HISTORY_SALT_ENV, "b")
    monkeypatch.setenv(config.CONSORTIUM_KEY_ENV, "c")
    monkeypatch.setattr(config, "SIGNIN_ENABLED", True)
    checks = {c["id"]: c["status"] for c in security.posture({"server.enableXsrfProtection": False})}
    assert checks["audit_key"] == checks["history_salt"] == checks["signin"] == "pass"
    assert checks["xsrf"] == "fail"


def test_security_center_page_renders_and_verifies():
    at = AppTest.from_file(os.path.join(config.ROOT, "app_pages", "security_center.py"), default_timeout=180).run()
    assert not at.exception
    at.button(key="sec_verify").click().run()
    assert not at.exception
    assert at.session_state["sec_verify_result"]["ok"] in (True, False)
