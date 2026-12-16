"""TQ2 web server: the risk API and the QR payment API on one address (Flask).

Run (local only):   python app.py          (binds 127.0.0.1:5000, debug off)
Run (recommended):  waitress-serve --host=127.0.0.1 --port=5000 app:app

The risk engine is qtrust.engine.QRSimEngine (QR-Sim XGBoost). Its training data is SYNTHETIC.
APPROVE, REVIEW and BLOCK are recommendations for a human analyst. Nothing is blocked automatically.
"""
import logging
import os

from flask import Flask, jsonify, request

from qtrust import config
from qtrust.engine import QRSimEngine, ValidationError
from qtrust.history import HistoryStore
from qtrust.qr.api import bp as qr_bp, init_qr
from qtrust.qr.registry import MerchantRegistry, provision_demo_keys

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("qtrust")

app = Flask(__name__, static_folder=None)  # no static files are served; the API is JSON only
app.json.ensure_ascii = False  # UTF-8 JSON, readable text
# Global cap 3 MB: needed for QR image uploads. The JSON endpoints keep their own 16 KB limit.
app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024
JSON_LIMIT_BYTES = 16 * 1024  # a transaction payload is tiny

ENGINE = QRSimEngine(history=HistoryStore(config.HISTORY_PATH))
QR_REGISTRY = MerchantRegistry()
provision_demo_keys(QR_REGISTRY)
init_qr(ENGINE, QR_REGISTRY)
app.register_blueprint(qr_bp)


@app.get("/")
def index():
    """Short description of the service. The web interface is the Streamlit app (run_streamlit.bat)."""
    return jsonify({
        "service": "TQ2 instant QR payment risk (prototype, synthetic training data)",
        "web_interface": "run_streamlit.bat (Streamlit app on port 8501)",
        "endpoints": ["/api/health", "/api/model-info", "/api/assess", "/api/commit",
                      "/api/qr/generate", "/api/qr/verify", "/api/qr/assess", "/api/qr/scenarios"],
    })


@app.get("/api/health")
def health():
    return jsonify(status="ok", model=ENGINE.name, version=ENGINE.version)


@app.get("/api/model-info")
def model_info():
    return jsonify(ENGINE.info())


def _read_transaction():
    if request.content_length and request.content_length > JSON_LIMIT_BYTES:
        return None, (jsonify(error="Request is too large."), 413)
    data = request.get_json(silent=True)  # malformed JSON -> None -> clean 400 below
    try:
        return ENGINE.validate(data), None
    except ValidationError as e:
        return None, (jsonify(error=str(e)), 400)


@app.post("/api/assess")
def assess():
    """Score one payment. Read-only: nothing is written to the history."""
    tx, error = _read_transaction()
    if error:
        return error
    result = ENGINE.assess(tx)
    # Log only the decision and score: no amounts, balances or identifiers in logs.
    log.info("assess decision=%s score=%.5f", result["decision"], result["risk_score"])
    return jsonify(result)


@app.post("/api/commit")
def commit():
    """Record an accepted payment in the history, so later payments are scored against it."""
    tx, error = _read_transaction()
    if error:
        return error
    ENGINE.commit(tx)
    return jsonify(committed=True, history=ENGINE.history.counts())


@app.errorhandler(400)
def bad_request(_):
    return jsonify(error="Invalid request."), 400


@app.errorhandler(404)
def not_found(_):
    return jsonify(error="not found"), 404


@app.errorhandler(405)
def method_not_allowed(_):
    return jsonify(error="method not allowed"), 405


@app.errorhandler(413)
def too_large(_):
    return jsonify(error="Request is too large."), 413


@app.errorhandler(500)
def server_error(_):
    return jsonify(error="Internal server error."), 500


if __name__ == "__main__":
    # debug stays off: the Werkzeug debugger must never be exposed.
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
