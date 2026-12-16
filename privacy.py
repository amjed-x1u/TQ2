"""Customer privacy: data minimisation in the analyst view, retention, erasure, and a check of the hashing secret.

Algeria's personal-data law (Law 18-07 of 10 June 2018, amended by Law 25-11 of 24 July 2025) gives people a
right to have their data erased and asks that data be kept no longer than needed. This module gives the
prototype the tools for that. It is not legal advice: a lawyer must review a real deployment.

* The analyst sees the payer's balance as a band ("50,000 to 100,000 DZD"). The exact value needs a reason,
  and every reveal is written to the audit log (which field, which case, the reason; never the value).
* `RETENTION_DAYS` (ASSUMPTION: 180 days, set by QTRUST_RETENTION_DAYS) is how long payment history is kept.
  Purging is an admin action: scoring never deletes anything, so a purge never happens during a decision.
* Erasure removes one customer's payments and devices from the history store, found by the salted hash.
"""
import os
from datetime import datetime, timedelta, timezone

from qtrust import config

RETENTION_DAYS = int(os.environ.get("QTRUST_RETENTION_DAYS", "180"))  # ASSUMPTION: the bank sets the real value

# Balance bands in DZD (ASSUMPTION: illustrative). The last band is open-ended.
BALANCE_BANDS = (0, 10_000, 50_000, 100_000, 500_000, 1_000_000)

REVEAL_EVENT = "PERSONAL_DATA_REVEALED"
MAX_REVEAL_REASON = 200


class PrivacyError(ValueError):
    pass


def using_demo_salt():
    """True when payer, receiver and device hashes use the public demonstration salt.

    With the public salt, anyone who has the database can test a known phone or account number against the
    hashes. A deployment sets QTRUST_HISTORY_SALT to a secret value."""
    return not os.environ.get(config.HISTORY_SALT_ENV)


def balance_band(amount):
    """(low, high) of the band that holds `amount`; high is None for the open-ended top band."""
    amount = max(0.0, float(amount))
    for low, high in zip(BALANCE_BANDS, BALANCE_BANDS[1:]):
        if amount < high:
            return low, high
    return BALANCE_BANDS[-1], None


def retention_cutoff(now=None, days=None):
    """Unix time before which history is older than the retention period."""
    now = now or datetime.now(timezone.utc)
    return int((now - timedelta(days=RETENTION_DAYS if days is None else days)).timestamp())


def reveal_entry(case, field, reason, ts=None):
    """Audit line for an analyst who looked at an exact value. It names the field, never the value."""
    reason = (reason or "").strip()
    if not reason:
        raise PrivacyError("A reason is required to see personal data.")
    if len(reason) > MAX_REVEAL_REASON:
        raise PrivacyError(f"The reason is longer than {MAX_REVEAL_REASON} characters.")
    return {
        "ref": case["ref"],
        "timestamp_utc": ts or datetime.now(timezone.utc).isoformat(),
        "event": REVEAL_EVENT,
        "field": field,
        "model_version": case["model_version"],
        "risk_score": round(case["risk_score"], 8),
        "decision": case["decision"],
        "explanation": "",
        "from_status": case["status"],
        "to_status": case["status"],
        "reason": reason,
    }


def record_reveal(store, ref, field, reason):
    """Record that an analyst revealed `field` of case `ref`, and return the audit entry."""
    case = store["cases"][ref]
    entry = reveal_entry(case, field, reason)
    store["audit"].append(entry)
    case.setdefault("revealed", []).append(field)
    return entry


def reveals(store):
    """Audit entries of revealed personal data, newest last."""
    return [e for e in store["audit"] if e["event"] == REVEAL_EVENT]


def data_entry(event, count, reason=""):
    """Audit line for an erasure or a purge: what was done and how many rows, with no identifier."""
    return {"ref": "-", "timestamp_utc": datetime.now(timezone.utc).isoformat(), "event": event,
            "model_version": "-", "risk_score": 0.0, "decision": "-", "explanation": "", "from_status": "",
            "to_status": "", "reason": (reason or "")[:MAX_REVEAL_REASON], "rows": int(count)}
