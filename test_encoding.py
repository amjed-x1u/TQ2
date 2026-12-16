"""Text-encoding regression tests.

Every text file in the project must be valid UTF-8, must not contain common mojibake
(UTF-8 bytes decoded as cp1252/Latin-1, e.g. Arabic shown as a capital O-stroke or U-grave
followed by a symbol), and Arabic must reach the browser and the Streamlit pages unchanged.

The mojibake patterns are built with chr() so that this source file stays ASCII-only.
"""
import json
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".venv", ".venv_train", "__pycache__", ".pytest_cache", ".git", "node_modules"}
SKIP_PATHS = {os.path.normpath(ROOT / "training" / "data")}
TEXT_SUFFIXES = {".py", ".md", ".json", ".html", ".txt", ".bat", ".csv", ".toml", ".js", ".example"}
TEXT_NAMES = {".gitignore", ".env.example"}

# Double-encoded UTF-8 signatures:
#   a lead letter (U+00D8, U+00D9, U+00C2, U+00C3) followed by a Latin-1 supplement symbol,
#   the cp1252 bytes of an en/em dash or quote (U+00E2 U+20AC), or a replacement character (U+FFFD).
_LEADS = "".join(chr(c) for c in (0xD8, 0xD9, 0xC2, 0xC3))
# Symbols that cp1252 produces from UTF-8 continuation bytes: Latin-1 0x80-0xBF plus the cp1252 specials.
_CP1252_SYMBOLS = (chr(0x80) + "-" + chr(0xBF) + chr(0x152) + chr(0x153) + chr(0x160) + chr(0x161)
                   + chr(0x178) + chr(0x17D) + chr(0x17E) + chr(0x192) + chr(0x2C6) + chr(0x2DC)
                   + chr(0x2013) + "-" + chr(0x203A) + chr(0x20AC) + chr(0x2122))
MOJIBAKE = re.compile("[" + _LEADS + "][" + _CP1252_SYMBOLS + "]"
                      + "|" + chr(0xE2) + chr(0x20AC) + "|" + chr(0xFFFD))
ARABIC_LETTER = re.compile("[" + chr(0x0621) + "-" + chr(0x064A) + "]")


def text_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS
                       and os.path.normpath(os.path.join(dirpath, d)) not in SKIP_PATHS]
        for name in filenames:
            path = Path(dirpath) / name
            if path.suffix.lower() in TEXT_SUFFIXES or name in TEXT_NAMES:
                yield path


FILES = sorted(text_files())


def test_detector_catches_real_double_encoding():
    # Negative control: the detector must flag Arabic that was mis-decoded as cp1252.
    sample = "نموذج تجريبي".encode("utf-8").decode("cp1252", errors="replace")
    assert MOJIBAKE.search(sample)
    assert not MOJIBAKE.search("نموذج تجريبي")


def test_scan_found_project_files():
    names = {p.name for p in FILES}
    assert {"engine.py", "README.md", "qrsim_xgb.json"} <= names


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_file_is_strict_utf8(path):
    path.read_bytes().decode("utf-8")  # raises UnicodeDecodeError on any non-UTF-8 byte


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_mojibake(path):
    text = path.read_text(encoding="utf-8")
    hits = [text[max(0, m.start() - 20):m.end() + 20] for m in MOJIBAKE.finditer(text)]
    assert not hits, f"mojibake in {path.relative_to(ROOT)}: {hits[:3]}"


# Developer-only folders may keep Arabic test data; everything a user or reviewer reads must be English.
NON_USER_FACING_DIRS = {"tests", "training", "reproduction", "reports"}


def _user_facing(path):
    return path.relative_to(ROOT).parts[0] not in NON_USER_FACING_DIRS


@pytest.mark.parametrize("path", [p for p in FILES if _user_facing(p)], ids=lambda p: str(p.relative_to(ROOT)))
def test_user_facing_file_has_no_arabic(path):
    # The only place for Arabic is the Arabic translation file (multilingual interface: EN / FR / AR).
    if path.relative_to(ROOT).as_posix() == "i18n/ar.json":
        pytest.skip("Arabic translation file")
    text = path.read_text(encoding="utf-8")
    hits = [text[max(0, m.start() - 30):m.end() + 30] for m in ARABIC_LETTER.finditer(text)]
    assert not hits, f"Arabic text in {path.relative_to(ROOT)}: {hits[:3]}"


@pytest.mark.parametrize("path", [p for p in FILES if p.suffix == ".py"], ids=lambda p: p.name)
def test_python_sources_have_no_bom(path):
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize("path", [p for p in FILES if p.suffix == ".bat"], ids=lambda p: p.name)
def test_batch_launchers_are_ascii(path):
    # cmd.exe reads .bat files with the console code page; ASCII avoids any mis-decoding.
    path.read_bytes().decode("ascii")


def test_service_messages_are_english_and_clean():
    from qtrust.config import DISCLAIMER_EN
    from qtrust.engine import QRSimEngine, ValidationError
    from qtrust.history import HistoryStore
    engine = QRSimEngine(history=HistoryStore(":memory:"))
    with pytest.raises(ValidationError) as exc:
        engine.validate({"amount": 0, "payer_id": "P1", "receiver_id": "R1", "payer_balance_dzd": 1000})
    message = str(exc.value)
    assert message.startswith("amount must be")
    assert not ARABIC_LETTER.search(message)
    assert not MOJIBAKE.search(message)
    assert DISCLAIMER_EN.startswith("Research prototype") and not ARABIC_LETTER.search(DISCLAIMER_EN)


def test_flask_json_carries_english_errors():
    from app import app
    client = app.test_client()
    resp = client.post("/api/assess", json={"amount": 500})
    assert resp.status_code == 400
    assert resp.mimetype == "application/json"
    body = resp.get_data()
    body.decode("utf-8")                          # the wire format is UTF-8
    assert b"\\u" not in body                     # not escaped to \u sequences
    text = json.loads(body)["error"]
    assert text.startswith("Missing required fields: ") and not MOJIBAKE.search(text)


def test_flask_model_info_disclaimer_is_english():
    from app import app
    resp = app.test_client().get("/api/model-info")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["disclaimer"].startswith("Research prototype. The model is trained on SYNTHETIC data")
    assert "disclaimer_ar" not in body
    assert not ARABIC_LETTER.search(resp.get_data(as_text=True))


def test_arabic_translation_is_clean_utf8_and_rtl():
    data = json.loads((ROOT / "i18n" / "ar.json").read_text(encoding="utf-8"))
    assert data["direction"] == "rtl"
    blob = json.dumps(data, ensure_ascii=False)
    assert ARABIC_LETTER.search(blob) and not MOJIBAKE.search(blob)


