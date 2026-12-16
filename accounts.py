"""Local sign-in accounts for the Streamlit app: customers and bank admins.

Each person has their own account. Passwords are never stored: only a salted PBKDF2-HMAC-SHA256 hash, written
as "pbkdf2_sha256$<iterations>$<salt hex>$<hash hex>", and checked in constant time. After MAX_FAILURES wrong
passwords in a row an account is locked for LOCK_SECONDS. An unknown name and a wrong password give the same
answer, and both cost one hash, so the form does not reveal which names exist.

Customers create their own accounts on the sign-in page. Bank admin accounts are created only from a terminal:

    python -m qtrust.accounts add-admin <username>

This protects the Streamlit interface only. The Flask API (app.py) is unchanged and has no sign-in.
For a real deployment, use the bank's identity provider (Streamlit st.login with OIDC) instead.
"""
import argparse
import getpass
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass

from qtrust import config

ROLES = ("customer", "admin")
ITERATIONS = 240_000
MIN_PASSWORD = 8
MAX_PASSWORD = 128
MAX_FAILURES = 5
LOCK_SECONDS = 300
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")


class AccountError(Exception):
    """A refused account action. `code` is one of: bad_username, weak_password, long_password, taken, bad_role,
    bad_credentials, locked."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Account:
    username: str
    role: str


def normalize_username(name):
    return (name or "").strip().lower()


def hash_password(password, iterations=ITERATIONS, salt=None):
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    try:
        scheme, iterations, salt_hex, hash_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), hash_hex)


# Checked against when the name is unknown, so a wrong name costs the same time as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


class AccountStore:
    """Accounts in one SQLite file (default data/accounts.sqlite, set by QTRUST_ACCOUNTS_PATH)."""

    def __init__(self, path=None):
        self.path = path or config.ACCOUNTS_PATH
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS accounts (username TEXT PRIMARY KEY, role TEXT NOT NULL, "
                "pw_hash TEXT NOT NULL, created_at REAL NOT NULL, failed INTEGER NOT NULL DEFAULT 0, "
                "locked_until REAL NOT NULL DEFAULT 0)")

    def create(self, username, password, role="customer", now=None):
        name = normalize_username(username)
        if not USERNAME_RE.match(name):
            raise AccountError("bad_username")
        if role not in ROLES:
            raise AccountError("bad_role")
        if len(password or "") < MIN_PASSWORD:
            raise AccountError("weak_password")
        if len(password) > MAX_PASSWORD:
            raise AccountError("long_password")
        pw_hash = hash_password(password)
        try:
            with self._lock, self._db:
                self._db.execute("INSERT INTO accounts (username, role, pw_hash, created_at) VALUES (?, ?, ?, ?)",
                                 (name, role, pw_hash, now if now is not None else time.time()))
        except sqlite3.IntegrityError:
            raise AccountError("taken") from None
        return Account(name, role)

    def authenticate(self, username, password, now=None):
        now = now if now is not None else time.time()
        name = normalize_username(username)
        with self._lock:
            row = self._db.execute("SELECT role, pw_hash, failed, locked_until FROM accounts WHERE username = ?",
                                   (name,)).fetchone()
        if row is None:
            verify_password(password or "", _DUMMY_HASH)
            raise AccountError("bad_credentials")
        role, pw_hash, failed, locked_until = row
        if locked_until > now:
            raise AccountError("locked")
        if not verify_password(password or "", pw_hash):
            failed += 1
            locked = now + LOCK_SECONDS if failed >= MAX_FAILURES else 0
            with self._lock, self._db:
                self._db.execute("UPDATE accounts SET failed = ?, locked_until = ? WHERE username = ?",
                                 (0 if locked else failed, locked, name))
            raise AccountError("locked" if locked else "bad_credentials")
        with self._lock, self._db:
            self._db.execute("UPDATE accounts SET failed = 0, locked_until = 0 WHERE username = ?", (name,))
        return Account(name, role)

    def count(self, role=None):
        with self._lock:
            if role is None:
                return self._db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
            return self._db.execute("SELECT COUNT(*) FROM accounts WHERE role = ?", (role,)).fetchone()[0]


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m qtrust.accounts",
                                     description="Create TQ2 sign-in accounts (the password is typed, never shown).")
    parser.add_argument("command", choices=["add-admin", "add-customer"])
    parser.add_argument("username")
    parser.add_argument("--db", help="accounts file (default: QTRUST_ACCOUNTS_PATH or data/accounts.sqlite)")
    args = parser.parse_args(argv)
    password = getpass.getpass("Password (8 characters or more): ")
    if password != getpass.getpass("Repeat the password: "):
        print("The two passwords differ. Nothing was created.", file=sys.stderr)
        return 1
    role = "admin" if args.command == "add-admin" else "customer"
    try:
        account = AccountStore(args.db).create(args.username, password, role=role)
    except AccountError as e:
        print(f"Not created: {e.code}", file=sys.stderr)
        return 1
    print(f"Created {account.role} account '{account.username}'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
