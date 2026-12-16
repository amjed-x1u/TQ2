"""QR endpoints for the TQ2 API (Flask blueprint, mounted under /api/qr).

Every endpoint returns JSON. Private keys are never returned. Input problems return 400 (or 413/422 for
images), with a stable "code" field. Assessments of a bad QR return 200 with the integrity result,
because a rejected QR is a valid, explained outcome of the assessment.
"""
import base64
import json

from flask import Blueprint, jsonify, request

from qtrust.qr.registry import DEFAULT_KEY_DIR
from qtrust.qr.image import MAX_IMAGE_BYTES, generate_png
from qtrust.qr.integrity import verify_qr
from qtrust.qr.issuer import issue_payload
from qtrust.qr.payload import MAX_TEXT_CHARS, QRError, decode_text, public_view, validate_payload
from qtrust.engine import MAX_BALANCE_DZD
from qtrust.qr.pipeline import DEMO_PAYER_CONTEXT, assess_qr
from qtrust.qr.scenarios import SCENARIO_IDS, SCENARIOS, run_scenario
from qtrust.qr.image import decode_image
from qtrust.qr.static import DEFAULT_STATIC_TTL_SECONDS, STATIC_PREFIX, issue_static, parse_static
from qtrust.qr.replay import DEFAULT_REPLAY_PATH, ReplayStore
import time

bp = Blueprint("qr", __name__, url_prefix="/api/qr")

MAX_JSON_BYTES = 16 * 1024

_state = {}  # filled by init_qr(); keeps the API module free of import-time side effects


def init_qr(service, registry, key_dir=DEFAULT_KEY_DIR, replay_path=DEFAULT_REPLAY_PATH):
    _state.update(service=service, registry=registry, key_dir=key_dir, replay_path=replay_path)


def _ref_store():
    """Single-use reference store, opened on first use (only /assess with consume_ref=true needs it)."""
    if "ref_store" not in _state:
        _state["ref_store"] = ReplayStore(_state.get("replay_path", DEFAULT_REPLAY_PATH))
    return _state["ref_store"]


def _flag(value):
    return value is True or (isinstance(value, str) and value.strip().lower() in ("true", "1", "on", "yes"))


def _json_body():
    """JSON object body or None. Enforces the 16 KB JSON limit used by the other endpoints."""
    if request.content_length and request.content_length > MAX_JSON_BYTES:
        return "too_large"
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _err(code, message, status):
    return jsonify(error=message, code=code), status


PAYER_FIELDS = ("payer_id", "payer_balance_dzd", "device_id", "device_age_days", "payer_wilaya")


def _payer_context(data):
    """Payer-side context from the request, or the demo default when none is given. "invalid" if unusable."""
    if not any(k in data for k in PAYER_FIELDS):
        return dict(DEMO_PAYER_CONTEXT)
    try:
        balance = float(data["payer_balance_dzd"])
    except (KeyError, TypeError, ValueError):
        return "invalid"
    if not 0 <= balance <= MAX_BALANCE_DZD:
        return "invalid"
    context = dict(DEMO_PAYER_CONTEXT)
    context["payer_balance_dzd"] = balance
    for key in ("payer_id", "device_id"):
        if data.get(key) not in (None, ""):
            context[key] = str(data[key])[:64]
    for key in ("device_age_days", "payer_wilaya"):
        if data.get(key) not in (None, ""):
            try:
                context[key] = float(data[key]) if key == "device_age_days" else int(data[key])
            except (TypeError, ValueError):
                return "invalid"
    return context


@bp.get("/merchants")
def list_merchants():
    reg = _state["registry"]
    return jsonify(notice=reg.data.get("notice"), merchants=reg.list_public())


@bp.get("/merchants/<merchant_id>")
def get_merchant(merchant_id):
    view = _state["registry"].public_view(merchant_id)
    if view is None:
        return _err("UNKNOWN_MERCHANT", "No merchant with this identifier is registered.", 404)
    return jsonify(view)


@bp.post("/generate")
def generate():
    data = _json_body()
    if data is None or data == "too_large":
        return _err("INVALID_REQUEST", "A JSON object of at most 16 KB is required.", 400)
    static = _flag(data.get("static"))
    if "merchant_id" not in data or (not static and "amount" not in data):
        return _err("INVALID_REQUEST", "merchant_id is required, and amount for a dynamic QR.", 400)
    try:
        if static:
            # Static sticker: no amount and no reference inside. The payer types the amount in the app.
            payload, text = issue_static(
                _state["registry"], data["merchant_id"], description=data.get("description") or None,
                ttl_seconds=data.get("ttl_seconds", DEFAULT_STATIC_TTL_SECONDS), key_dir=_state["key_dir"])
        else:
            payload, text = issue_payload(
                _state["registry"], data["merchant_id"], data["amount"],
                description=data.get("description") or None,
                ttl_seconds=data.get("ttl_seconds", 900), key_dir=_state["key_dir"])
    except QRError as e:
        status = 404 if e.code == "UNKNOWN_MERCHANT" else 409 if e.code in (
            "MERCHANT_INACTIVE", "MERCHANT_REVOKED", "NO_ACTIVE_KEY") else 400
        return _err(e.code, e.message, status)
    png = generate_png(text)
    return jsonify(qr_text=text, png_base64=base64.b64encode(png).decode("ascii"),
                   payload=public_view(payload), note="Test QR for the TQ2 prototype. Fictional merchant.")


@bp.post("/decode")
def decode():
    upload = request.files.get("file")
    if upload is None:
        return _err("INVALID_REQUEST", "Upload an image in the 'file' field.", 400)
    data = upload.read(MAX_IMAGE_BYTES + 1)
    try:
        text = decode_image(data)
    except QRError as e:
        return _err(e.code, e.message, 413 if e.code == "IMAGE_TOO_LARGE" else 422)
    try:
        if text.startswith(STATIC_PREFIX):
            payload = public_view(parse_static(text, int(time.time())))
        else:
            payload = public_view(validate_payload(decode_text(text), int(time.time())))
        readable = True
    except QRError as e:
        payload, readable = None, False
    return jsonify(decoded=True, qr_text=text, payload_readable=readable,
                   payload=payload)


@bp.post("/verify")
def verify():
    data = _json_body()
    if data is None or data == "too_large":
        return _err("INVALID_REQUEST", "A JSON object of at most 16 KB is required.", 400)
    text = data.get("qr_text")
    if not isinstance(text, str) or len(text) > MAX_TEXT_CHARS:
        return _err("INVALID_REQUEST", "qr_text must be text of at most 1200 characters.", 400)
    return jsonify(verify_qr(text, _state["registry"], int(time.time())))


@bp.post("/assess")
def assess():
    """Unified pipeline. Accepts JSON {qr_text, amount?, payer_id?, payer_balance_dzd?, device_id?,
    device_age_days?, payer_wilaya?} or a multipart form with 'file' (PNG/JPEG) and the same optional fields."""
    if request.files.get("file") is not None:
        upload = request.files["file"]
        image = upload.read(MAX_IMAGE_BYTES + 1)
        form = request.form
        text = None
        data = {k: form.get(k) for k in PAYER_FIELDS if form.get(k) is not None}
    else:
        data = _json_body()
        if data is None or data == "too_large":
            return _err("INVALID_REQUEST", "A JSON object of at most 16 KB, or a multipart image upload, is required.", 400)
        text = data.get("qr_text")
        if not isinstance(text, str) or len(text) > MAX_TEXT_CHARS:
            return _err("INVALID_REQUEST", "qr_text must be text of at most 1200 characters.", 400)
        image = None
    context = _payer_context(data)
    if context == "invalid":
        return _err("INVALID_REQUEST", "Balances must be numbers between 0 and 100,000,000 DZD.", 400)
    # Payment options (optional). consume_ref=true records a fully verified reference as used.
    expected = data.get("expected_merchant_id")
    if expected is not None and not isinstance(expected, str):
        return _err("INVALID_REQUEST", "expected_merchant_id must be text.", 400)
    consume = _flag(data.get("consume_ref"))
    try:
        result = assess_qr(_state["service"], _state["registry"], text=text, image_bytes=image,
                           payer_context=context, amount=data.get("amount") or None,
                           expected_merchant_id=expected or None,
                           payment_ref=data.get("payment_ref") or None,
                           ref_store=_ref_store() if consume else None, consume=consume)
    except QRError as e:
        return _err(e.code, e.message, 413 if e.code == "IMAGE_TOO_LARGE" else 422)
    return jsonify(result)


@bp.get("/scenarios")
def list_scenarios():
    return jsonify(scenarios=[{"id": s[0], "label": s[1], "description": s[2]} for s in SCENARIOS])


@bp.post("/scenarios/<name>")
def scenario(name):
    if name not in SCENARIO_IDS:
        return _err("UNKNOWN_SCENARIO", "Unknown attack scenario.", 404)
    data = _json_body()
    if data is None or data == "too_large":
        data = {}
    context = _payer_context(data)
    if context == "invalid":
        return _err("INVALID_REQUEST", "Balances must be numbers between 0 and 100,000,000 DZD.", 400)
    result = run_scenario(name, _state["service"], _state["registry"], context, key_dir=_state["key_dir"])
    return jsonify(result)
