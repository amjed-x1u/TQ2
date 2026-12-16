"""Every integrity check and status the QR layer can produce has a label in every interface language.

A missing label used to crash the analyst page (KeyError on 'status.skipped'), so this test lists the statuses
the code can emit and checks that each one is translated in English, French and Arabic.
"""
import pytest

from qtrust.i18n import bundle
from qtrust.qr.integrity import CHECK_LABELS

LANGS = ("en", "fr", "ar")
# Statuses written by qtrust/qr/integrity.py (_check calls): pass, fail, skipped.
STATUSES = ("pass", "fail", "skipped")


@pytest.mark.parametrize("lang", LANGS)
def test_every_check_has_a_label(lang):
    ui = bundle(lang)["ui"]
    missing = [c for c in CHECK_LABELS if f"check.{c}" not in ui]
    assert missing == [], f"{lang}: missing check labels {missing}"


@pytest.mark.parametrize("lang", LANGS)
def test_every_status_has_a_label(lang):
    ui = bundle(lang)["ui"]
    missing = [s for s in STATUSES if f"status.{s}" not in ui]
    assert missing == [], f"{lang}: missing status labels {missing}"


def test_languages_have_the_same_ui_keys():
    en = set(bundle("en")["ui"])
    for lang in ("fr", "ar"):
        assert set(bundle(lang)["ui"]) == en, lang
