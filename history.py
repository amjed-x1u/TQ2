"""Payment history store (SQLite) for the QR-Sim features.

The model needs the payer's and the receiver's PAST activity. This store answers one question per
assessment: "what happened BEFORE this payment?". Only committed (earlier) payments are counted.
Scoring never writes to the store; `commit()` does, once a payment is accepted.

Privacy
    * Payer, receiver and device identifiers are stored as salted SHA-256 hashes, never in clear text.
    * Amounts and times are stored next to the hashes. No names, no balances, no account numbers.
    * The database lives under data/ and is excluded from git.

Definitions match training (training/features_qrsim.py); see docs/MODEL.md section "Features".
"""
import hashlib
import os
import sqlite3
import threading

from qtrust import config

DAY = 86400
HOUR = 3600


class HistoryStore:
    def __init__(self, path=":memory:", salt=None):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._salt = (salt or os.environ.get(config.HISTORY_SALT_ENV) or config.DEFAULT_HISTORY_SALT).encode()
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        with self._lock:
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS payments (
                    payer TEXT NOT NULL, receiver TEXT NOT NULL, ts INTEGER NOT NULL,
                    amount REAL NOT NULL, first_pair INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS ix_payer_ts ON payments (payer, ts);
                CREATE INDEX IF NOT EXISTS ix_receiver_ts ON payments (receiver, ts);
                CREATE TABLE IF NOT EXISTS devices (
                    payer TEXT NOT NULL, device TEXT NOT NULL, first_ts INTEGER NOT NULL,
                    age_at_first REAL NOT NULL, PRIMARY KEY (payer, device));
            """)
            self._db.commit()

    # ------------------------------------------------------------------ helpers
    def _key(self, value):
        return hashlib.sha256(self._salt + b"|" + str(value).encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------ reads (earlier payments only)
    def payer_state(self, payer_id, t):
        p = self._key(payer_id)
        with self._lock:
            n, total, last = self._db.execute(
                "SELECT COUNT(*), COALESCE(SUM(amount), 0), MAX(ts) FROM payments WHERE payer = ? AND ts <= ?",
                (p, t)).fetchone()
            c1h = self._db.execute(
                "SELECT COUNT(*) FROM payments WHERE payer = ? AND ts <= ? AND ts >= ?",
                (p, t, t - HOUR)).fetchone()[0]
            c24h = self._db.execute(
                "SELECT COUNT(*) FROM payments WHERE payer = ? AND ts <= ? AND ts >= ?",
                (p, t, t - DAY)).fetchone()[0]
        return {"prev_count": int(n), "prev_amount_sum": float(total),
                "last_ts": None if last is None else int(last), "count_1h": int(c1h), "count_24h": int(c24h)}

    def device_first(self, payer_id, device_id):
        """(first_ts, age_at_first) for this payer's device, or None when the device is new to the payer."""
        with self._lock:
            row = self._db.execute("SELECT first_ts, age_at_first FROM devices WHERE payer = ? AND device = ?",
                                   (self._key(payer_id), self._key(device_id))).fetchone()
        return None if row is None else (int(row[0]), float(row[1]))

    def pair_seen(self, payer_id, receiver_id):
        with self._lock:
            return self._db.execute("SELECT 1 FROM payments WHERE payer = ? AND receiver = ? LIMIT 1",
                                    (self._key(payer_id), self._key(receiver_id))).fetchone() is not None

    def receiver_state(self, receiver_id, t):
        r = self._key(receiver_id)
        with self._lock:
            n = self._db.execute("SELECT COUNT(*) FROM payments WHERE receiver = ? AND ts <= ?", (r, t)).fetchone()[0]
            c24h = self._db.execute(
                "SELECT COUNT(*) FROM payments WHERE receiver = ? AND ts <= ? AND ts >= ?",
                (r, t, t - DAY)).fetchone()[0]
            new_payers = self._db.execute(
                "SELECT COALESCE(SUM(first_pair), 0) FROM payments WHERE receiver = ? AND ts <= ? AND ts >= ?",
                (r, t, t - DAY)).fetchone()[0]
        return {"prev_count": int(n), "count_24h": int(c24h), "new_payers_24h": int(new_payers)}

    def receiver_graph(self, receiver_id, t, window=7 * DAY):
        """Who pays this receiver, strictly before t (same-second payments are not counted, as in training): payments in the window, how many were a payer's first time to it,
        and the all-time totals used for the repeat-payer share (model v2)."""
        r = self._key(receiver_id)
        with self._lock:
            c, new = self._db.execute(
                "SELECT COUNT(*), COALESCE(SUM(first_pair), 0) FROM payments WHERE receiver = ? AND ts < ? AND ts >= ?",
                (r, t, t - window)).fetchone()
            n_all, new_all = self._db.execute(
                "SELECT COUNT(*), COALESCE(SUM(first_pair), 0) FROM payments WHERE receiver = ? AND ts < ?",
                (r, t)).fetchone()
        return {"count_window": int(c), "new_payers_window": int(new), "count_all": int(n_all),
                "new_payers_all": int(new_all)}

    def payer_new_receivers(self, payer_id, t, window=DAY):
        """How many first-time receivers this payer paid in the window before t (fan-out, model v2)."""
        with self._lock:
            return int(self._db.execute(
                "SELECT COALESCE(SUM(first_pair), 0) FROM payments WHERE payer = ? AND ts < ? AND ts >= ?",
                (self._key(payer_id), t, t - window)).fetchone()[0])

    # ------------------------------------------------------------------ write (after the payment is accepted)
    def commit(self, payer_id, receiver_id, device_id, ts, amount, device_age_days):
        """Record one accepted payment. Call once per payment, after the decision."""
        p, r, d = self._key(payer_id), self._key(receiver_id), self._key(device_id)
        with self._lock:
            first_pair = self._db.execute(
                "SELECT 1 FROM payments WHERE payer = ? AND receiver = ? LIMIT 1", (p, r)).fetchone() is None
            self._db.execute("INSERT INTO payments (payer, receiver, ts, amount, first_pair) VALUES (?, ?, ?, ?, ?)",
                             (p, r, int(ts), float(amount), int(first_pair)))
            known = self._db.execute("SELECT 1 FROM devices WHERE payer = ? AND device = ?", (p, d)).fetchone()
            if known is None:
                # The age the device reports at its first sight is kept; it grows from there.
                self._db.execute("INSERT INTO devices (payer, device, first_ts, age_at_first) VALUES (?, ?, ?, ?)",
                                 (p, d, int(ts), float(device_age_days)))
            self._db.commit()

    def counts(self):
        with self._lock:
            return {"payments": self._db.execute("SELECT COUNT(*) FROM payments").fetchone()[0],
                    "devices": self._db.execute("SELECT COUNT(*) FROM devices").fetchone()[0]}

    def oldest(self):
        """Time of the oldest stored payment, or None."""
        with self._lock:
            row = self._db.execute("SELECT MIN(ts) FROM payments").fetchone()
        return None if row[0] is None else int(row[0])

    def purge_before(self, cutoff_ts):
        """Delete payments older than `cutoff_ts` (retention). Devices first seen before it go too.

        Admin action only: scoring never calls it. Counts over all past payments (a payer's earlier payments)
        then cover the retention period only. Returns {"payments": n, "devices": n} deleted."""
        with self._lock:
            p = self._db.execute("DELETE FROM payments WHERE ts < ?", (int(cutoff_ts),)).rowcount
            d = self._db.execute("DELETE FROM devices WHERE first_ts < ?", (int(cutoff_ts),)).rowcount
            self._db.commit()
        return {"payments": p, "devices": d}

    def forget(self, customer_id):
        """Erase one customer: their payments as payer and as receiver, and their devices.

        The identifier is hashed with the same salt, so the clear value is never stored or compared.
        Returns {"payments": n, "devices": n} deleted (0 and 0 when the customer is unknown)."""
        k = self._key(customer_id)
        with self._lock:
            p = self._db.execute("DELETE FROM payments WHERE payer = ? OR receiver = ?", (k, k)).rowcount
            d = self._db.execute("DELETE FROM devices WHERE payer = ?", (k,)).rowcount
            self._db.commit()
        return {"payments": p, "devices": d}

    def reset(self):
        """Delete all history. Used by the demo page and tests; never called by scoring."""
        with self._lock:
            self._db.execute("DELETE FROM payments")
            self._db.execute("DELETE FROM devices")
            self._db.commit()
