"""Paths and constants shared by the engine, the QR layer and the apps.

Everything is relative to the project root, so the project works from any folder on any machine.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Product name and release. The Python package and the QTRUST_* settings keep their old names, so existing
# deployments, imports and the signed QR format ("QTRUST1") keep working.
APP_NAME = "TQ2"
APP_VERSION = "2.0.0"
LOGO_PATH = os.path.join(ROOT, "ui", "assets", "tq2_logo.png")  # wide mark for the sidebar
ICON_PATH = os.path.join(ROOT, "ui", "assets", "tq2_icon.png")  # square mark for the browser tab

MODEL_DIR = os.path.join(ROOT, "model")
MODEL_PATH = os.path.join(MODEL_DIR, "qrsim_xgb.json")
META_PATH = os.path.join(MODEL_DIR, "qrsim_xgb_meta.json")
# Model v2 (adds payment-graph features). Chosen with QTRUST_MODEL_VERSION=2; the default stays v1.
MODEL_V2_PATH = os.path.join(MODEL_DIR, "qrsim_xgb_v2.json")
META_V2_PATH = os.path.join(MODEL_DIR, "qrsim_xgb_v2_meta.json")
MODEL_VERSION = os.environ.get("QTRUST_MODEL_VERSION", "1").strip()
# Optional: load the model from a Hugging Face model repo (for example "ilvmxua/qtrust-qrsim-xgb") instead of
# the local model/ folder. Empty = use the local files (default). Files are cached by huggingface_hub.
MODEL_REPO = os.environ.get("QTRUST_MODEL_REPO", "").strip()
MODEL_REPO_FILES = ("qrsim_xgb.json", "qrsim_xgb_meta.json")
REPORTS_DIR = os.path.join(ROOT, "reports")

DATA_DIR = os.path.join(ROOT, "data")
# Local SQLite files. Never committed (see .gitignore).
HISTORY_PATH = os.environ.get("QTRUST_HISTORY_PATH", os.path.join(DATA_DIR, "payment_history.sqlite"))
REF_STORE_PATH = os.environ.get("QTRUST_REF_PATH", os.path.join(DATA_DIR, "qr_refs.sqlite"))
# Append-only decision log (one JSON line per assessment or analyst disposition). No amounts, no identifiers.
DECISION_LOG_PATH = os.environ.get("QTRUST_DECISION_LOG", os.path.join(DATA_DIR, "decision_log.jsonl"))
# Sign-in accounts for the Streamlit app (salted password hashes only). Ignored by git.
REPORTS_PATH = os.environ.get("QTRUST_REPORTS_PATH", os.path.join(DATA_DIR, "community_reports.sqlite"))
ACCOUNTS_PATH = os.environ.get("QTRUST_ACCOUNTS_PATH", os.path.join(DATA_DIR, "accounts.sqlite"))
# The sign-in screen is OFF by default: the app opens straight away and needs no accounts. Set QTRUST_SIGNIN=on
# to require sign-in (customers and bank admins, see qtrust/accounts.py).
SIGNIN_ENABLED = os.environ.get("QTRUST_SIGNIN", "off").strip().lower() in ("1", "on", "true", "yes")

REGISTRY_PATH = os.path.join(ROOT, "registry", "merchants.json")
KEY_DIR = os.path.join(ROOT, "local_keys")
I18N_DIR = os.path.join(ROOT, "i18n")

# QR payment amounts (DZD). Shared by the QR payload, the issuer and the pipeline.
QR_MIN_DZD = 100.0
QR_MAX_DZD = 500_000.0

HISTORY_SALT_ENV = "QTRUST_HISTORY_SALT"
DEFAULT_HISTORY_SALT = "qtrust-demo-salt"  # demonstration only; a deployment loads a secret salt
CONSORTIUM_KEY_ENV = "QTRUST_CONSORTIUM_KEY"
DEFAULT_CONSORTIUM_KEY = "qtrust-demo-consortium-key"  # demonstration only; members share a secret key

DISCLAIMER_EN = (
    "Research prototype. The model is trained on SYNTHETIC data (QR-Sim DZ), not on real Algerian "
    "transactions. APPROVE, REVIEW and BLOCK are recommendations for a human analyst. A flagged payment is "
    "a candidate case, not a confirmed fraud. Only an analyst disposition confirms fraud."
)
