"""Community scam reports: customers flag a QR code; other payers, the shop and the analysts see it.

Idea adapted from community-report features in open QR-safety projects: the people who meet a scam first are
customers. One report proves nothing, so reports only WARN, never block: a rival shop could file false ones.

* One report per customer per merchant counts. The customer is stored only as a salted hash (the history salt),
  enough to stop one person from reporting 50 times, not enough to know who they are.
* Only reports from the last `WINDOW_DAYS` count (ASSUMPTION: 30). From `WARN_AT` reports (ASSUMPTION: 3) the
  payer's scam check names it, and the merchant self-check tells the shop its sticker may have been swapped.
* An analyst confirms or dismisses a merchant's reports. Dismissed reports stop counting; confirmed ones stay.
"""
import hashlib
import os
import sqlite3
import threading
import time

from qtrust import config

WINDOW_DAYS = 30   # ASSUMPTION
WARN_AT = 3        # ASSUMPTION
REASONS = ("asked_code", "posing_official", "swapped_sticker", "wrong_name", "fake_fine", "other")
OUTCOMES = ("confirmed", "dismissed")
DAY = 86400


class ReportStore:
    def __init__(self, path=":memory:", salt=None):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._salt = (salt or os.environ.get(config.HISTORY_SALT_ENV) or config.DEFAULT_HISTORY_SALT).encode()
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        with self._lock:
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS reports (
                    merchant TEXT NOT NULL, reporter TEXT NOT NULL, reason TEXT NOT NULL, ts INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open', PRIMARY KEY (merchant, reporter));
            """)
            self._db.commit()

    def _key(self, value):
        return hashlib.sha256(self._salt + b"|report|" + str(value).encode("utf-8")).hexdigest()

    def report(self, merchant_id, reporter_id, reason, now=None):
        """File a report. Returns False when this customer already reported this merchant (nothing changes)."""
        if reason not in REASONS:
            raise ValueError(f"unknown reason {reason!r}")
        if not merchant_id or not reporter_id:
            raise ValueError("merchant and reporter are required")
        now = int(now if now is not None else time.time())
        with self._lock:
            cur = self._db.execute("INSERT OR IGNORE INTO reports (merchant, reporter, reason, ts) VALUES (?, ?, ?, ?)",
                                   (merchant_id, self._key(reporter_id), reason, now))
            self._db.commit()
        return cur.rowcount == 1

    def count(self, merchant_id, now=None, days=WINDOW_DAYS):
        """Reports that count: not dismissed, filed in the last `days` days."""
        now = int(now if now is not None else time.time())
        with self._lock:
            return int(self._db.execute(
                "SELECT COUNT(*) FROM reports WHERE merchant = ? AND status != 'dismissed' AND ts >= ?",
                (merchant_id, now - days * DAY)).fetchone()[0])

    def flagged(self, merchant_id, now=None):
        return self.count(merchant_id, now) >= WARN_AT

    def summary(self, now=None, days=WINDOW_DAYS):
        """One row per merchant with reports in the window: count, last time, reasons, analyst status."""
        now = int(now if now is not None else time.time())
        with self._lock:
            rows = self._db.execute(
                "SELECT merchant, reason, ts, status FROM reports WHERE ts >= ? ORDER BY ts", (now - days * DAY,)
            ).fetchall()
        out = {}
        for merchant, reason, ts, status in rows:
            m = out.setdefault(merchant, {"merchant_id": merchant, "count": 0, "last_ts": ts, "reasons": {},
                                          "status": "open"})
            if status != "dismissed":
                m["count"] += 1
            m["last_ts"] = max(m["last_ts"], ts)
            m["reasons"][reason] = m["reasons"].get(reason, 0) + 1
            if status != "open":
                m["status"] = status
        return sorted(out.values(), key=lambda m: (-m["count"], -m["last_ts"]))

    def resolve(self, merchant_id, outcome):
        """An analyst's verdict on all of a merchant's reports. Returns how many reports it covers."""
        if outcome not in OUTCOMES:
            raise ValueError(f"unknown outcome {outcome!r}")
        with self._lock:
            n = self._db.execute("UPDATE reports SET status = ? WHERE merchant = ?", (outcome, merchant_id)).rowcount
            self._db.commit()
        return n

    def clear(self):
        """Delete every report (tests and demo reset only)."""
        with self._lock:
            self._db.execute("DELETE FROM reports")
            self._db.commit()
