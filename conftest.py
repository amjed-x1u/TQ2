"""Shared test setup. Tests never touch the real payment history or decision log: they use memory."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# Set before any qtrust module reads the environment.
os.environ.setdefault("QTRUST_HISTORY_PATH", ":memory:")
os.environ.setdefault("QTRUST_DECISION_LOG", os.path.join(ROOT, "data", "test_decision_log.jsonl"))
os.environ.setdefault("QTRUST_REF_PATH", os.path.join(ROOT, "data", "test_qr_refs.sqlite"))
os.environ.setdefault("QTRUST_REPORTS_PATH", ":memory:")
os.environ.setdefault("QTRUST_ACCOUNTS_PATH", os.path.join(ROOT, "data", "test_accounts.sqlite"))

import pytest  # noqa: E402

from qtrust.engine import QRSimEngine  # noqa: E402
from qtrust.history import HistoryStore  # noqa: E402


@pytest.fixture()
def engine():
    """A fresh engine with an empty in-memory history."""
    return QRSimEngine(history=HistoryStore(":memory:", salt="test-salt"))


@pytest.fixture()
def base_tx():
    """A plausible ordinary shop payment (valid input for QRSimEngine.validate)."""
    return {
        "amount": 850.0, "category": "grocery", "t": 1767225600 + 14 * 3600,
        "payer_id": "PAYER-TEST-01", "receiver_id": "MER-DZ-0001", "device_id": "usual-phone",
        "device_age_days": 400.0, "payer_balance_dzd": 60000.0, "payer_wilaya": 16, "receiver_wilaya": 16,
        "is_p2p": False, "receiver_registered_merchant": True, "receiver_account_age_days": 900.0,
        "qr_signed": True, "qr_signature_valid": True, "qr_label_match": True,
    }


@pytest.fixture(scope="session")
def service():
    """Session-wide engine for the QR tests (memory history; they do not commit payments)."""
    return QRSimEngine(history=HistoryStore(":memory:", salt="test-session"))
