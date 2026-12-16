"""Translations for user-facing assessment text: English (default), French and Arabic.

All non-English text lives in i18n/<lang>.json (UTF-8). Source code and the default API stay English,
so a missing or broken translation never changes a decision: it can only change the wording.
"""
import json
import os
from functools import lru_cache

from qtrust import config

I18N_DIR = config.I18N_DIR
LANGUAGES = ("en", "fr", "ar")


def normalize(lang):
    lang = (lang or "en").strip().lower()[:2]
    return lang if lang in LANGUAGES else "en"


@lru_cache(maxsize=None)
def bundle(lang):
    with open(os.path.join(I18N_DIR, f"{normalize(lang)}.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def feature_label(name, lang="en", value=None):
    """Label of a feature. For 0/1 features with value 0 the negated label is used ("not a transfer")."""
    if value is not None and value == 0:
        off = bundle(lang).get("features_off", {}).get(name) or bundle("en").get("features_off", {}).get(name)
        if off:
            return off
    return bundle(lang)["features"].get(name) or bundle("en")["features"].get(name, name)


def text(key, lang="en", **values):
    template = bundle(lang)["text"].get(key) or bundle("en")["text"][key]
    return template.format(**values)


def ui(key, lang="en", **values):
    """Interface string from the 'ui' section.

    Missing in this language: English. Missing in English too: the key itself, so a page never crashes on a
    missing translation (the test suite checks that no key is missing).
    """
    table = bundle(lang).get("ui", {})
    template = table.get(key) or bundle("en").get("ui", {}).get(key) or key
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError):
        return template


def direction(lang):
    return bundle(lang)["direction"]


def decision_label(decision, lang="en"):
    return text("label." + decision, lang)


def explanation(score, decision, policy, top, lang="en"):
    """One readable paragraph: decision with thresholds, then the features that raised / lowered the risk."""
    parts = [text(decision, lang, score=f"{score:.4f}", t_verify=f"{policy.t_verify:.4f}",
                  t_review=f"{policy.t_review:.4f}")]
    sep = text("sep", lang)
    up = [feature_label(t["feature"], lang, t.get("feature_value")) for t in top if t["contribution"] > 0][:3]
    down = [feature_label(t["feature"], lang, t.get("feature_value")) for t in top if t["contribution"] < 0][:2]
    if up:
        parts.append(text("raised", lang, items=sep.join(up)))
    if down:
        parts.append(text("lowered", lang, items=sep.join(down)))
    return " ".join(parts)
