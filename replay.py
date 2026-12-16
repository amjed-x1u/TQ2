"""Single-use payment reference store (replay protection for QR payments).

A payment reference is single-use per merchant: the dynamic QR's "ref" or a static sticker's
"payment_ref". Once a fully verified payment has used a (merchant, reference) pair, the same pair is
refused (check "replay", code REPLAY, critical). Failed or incomplete checks never consume a reference.

The store is a small SQLite file in data/ (gitignored). Use ":memory:" for tests and scenarios.
"""
import os
import sqlite3
import threading
from datetime import datetime, timezone

from qtrust import config

DEFAULT_REPLAY_PATH = config.REF_STORE_PATH


class ReplayStore:
    def __init__(self, path=DEFAULT_REPLAY_PATH):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS used_refs ("
            " merchant_id TEXT NOT NULL, ref TEXT NOT NULL, first_used_utc TEXT NOT NULL,"
            " PRIMARY KEY (merchant_id, ref))")
        self._db.commit()

    def seen(self, merchant_id, ref):
        with self._lock:
            row = self._db.execute("SELECT 1 FROM used_refs WHERE merchant_id = ? AND ref = ?",
                                   (merchant_id, ref)).fetchone()
        return row is not None

    def record(self, merchant_id, ref):
        """Mark the pair as used. Returns True if it was new, False if it had already been used."""
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO used_refs (merchant_id, ref, first_used_utc) VALUES (?, ?, ?)",
                (merchant_id, ref, stamp))
            self._db.commit()
        return cur.rowcount == 1

    def count(self):
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM used_refs").fetchone()[0]

    def reset(self):
        with self._lock:
            self._db.execute("DELETE FROM used_refs")
            self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()
