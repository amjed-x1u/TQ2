"""Security checklist for the Security center page: what is protected, and what still uses demo settings.

Each check returns {"id", "status", "params"}: status is "pass", "warn" or "fail". The page translates the
title and the detail from the id and the status. Checks only read settings and files; they change nothing.
"""
import os

from qtrust import audit, config, privacy, velocity


def _gitignored(pattern):
    path = os.path.join(config.ROOT, ".gitignore")
    if not os.path.exists(path):
        return False
    with open(path, encoding="utf-8") as f:
        return any(line.strip() == pattern for line in f)


def posture(streamlit_options=None):
    """The checklist. `streamlit_options` maps option names to values (the page passes st.get_option)."""
    opts = streamlit_options or {}
    log = audit.verify()
    checks = [
        {"id": "audit_chain", "status": "pass" if log["ok"] else "fail",
         "params": {"chained": log["chained"], "legacy": log["legacy"], "line": log["first_bad"] or 0}},
        {"id": "audit_key", "status": "warn" if audit.using_demo_key() else "pass", "params": {}},
        {"id": "history_salt", "status": "warn" if privacy.using_demo_salt() else "pass", "params": {}},
        {"id": "consortium_key", "status": "warn" if not os.environ.get(config.CONSORTIUM_KEY_ENV) else "pass",
         "params": {}},
        {"id": "signing_keys", "status": "pass" if _gitignored("local_keys/") else "fail", "params": {}},
        {"id": "data_files", "status": "pass" if _gitignored("data/*.sqlite") else "fail", "params": {}},
        {"id": "signin", "status": "pass" if config.SIGNIN_ENABLED else "warn", "params": {}},
        {"id": "api_auth", "status": "warn", "params": {}},
        {"id": "qr_speed", "status": "pass",
         "params": {"n": velocity.MAX_CHECKS, "minutes": velocity.WINDOW_SECONDS // 60}},
    ]
    if "server.enableXsrfProtection" in opts:
        checks.append({"id": "xsrf", "status": "pass" if opts["server.enableXsrfProtection"] else "fail",
                       "params": {}})
    if "client.showErrorDetails" in opts:
        hidden = opts["client.showErrorDetails"] in (False, "none")
        checks.append({"id": "error_details", "status": "pass" if hidden else "warn", "params": {}})
    return checks


def score(checks):
    """(passed, total)."""
    return sum(c["status"] == "pass" for c in checks), len(checks)
