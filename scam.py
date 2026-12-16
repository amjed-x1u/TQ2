"""Scam warning for the payer, in their language (English, French, Arabic or Algerian Darija).

Fraud where the customer is tricked into paying (a fake fine, a "bank" caller, a prize, a fake seller) passes
every technical check: the payer authorises it. The only defence is to ask WHY they pay and to warn them when
the answer matches a known scam story. This module does that with fixed rules; nothing is learned.

    assess(purpose, facts, signs) -> {"level": "none" | "caution" | "stop", "patterns": [...]}
    warning(result, lang)  -> {"title", "lines"} in the chosen language (rule texts)
    claude_warning(...)    -> optional: Claude rewrites the SAME patterns in the chosen language. The level is
                              always the rules' level; Claude never lowers it. Any failure keeps the rule texts.

Warning signs are asked apart from the purpose, because a scammer on the phone often tells the victim what to
answer ("say you are buying something"). The largest losses in Algeria come from callers posing as Algérie Poste
or bank staff who obtain codes or push a fake app; any sign of that is a "stop", whatever the purpose.

"stop" asks the payer to tick "I have checked, this is not a scam" before Confirm works. It is friction, not a
block: the payer stays in charge of their own money, as in authorised-payment rules.

The Darija texts are a first draft written for this prototype; have a native speaker check them.
"""
import json

from qtrust import community

from qtrust.i18n import bundle

PURPOSES = ("shop_here", "online_seller", "fine_or_bill", "asked_by_caller", "prize_or_investment",
            "family_request", "other")
LANGS = ("en", "fr", "ar", "dz")
# Warning signs the payer can tick, whatever the purpose, and the pattern each one raises.
SIGNS = ("on_call", "posing_official", "asked_code", "install_app")
SIGN_PATTERNS = {"on_call": "live_coaching", "posing_official": "staff_impersonation",
                 "asked_code": "code_request", "install_app": "fake_app"}
STOP_PATTERNS = ("fine_by_qr", "caller_pressure", "prize_upfront", "live_coaching", "staff_impersonation",
                 "code_request", "fake_app")
PATTERNS = ("live_coaching", "staff_impersonation", "code_request", "fake_app", "fine_by_qr", "caller_pressure", "prize_upfront", "online_prepay", "family_impersonation",
            "drains_account", "unverified_payee", "new_receiver", "community_reports")
DRAIN_SHARE = 0.8
NEW_RECEIVER_DAYS = 30


def assess(purpose, facts, signs=()):
    """Scam level and matched patterns.

    facts: amount, balance (DZD), payee_verified (QR verified against the registry), receiver_account_age_days,
           community_reports (other customers' reports on this merchant; counted even when shopping, because a
           swapped sticker at a real shop is exactly where they help).
    signs: warning signs the payer ticked (see SIGNS); each one is a "stop", whatever the purpose.
    """
    if purpose not in PURPOSES:
        raise ValueError(f"unknown purpose {purpose!r}")
    unknown = [x for x in signs if x not in SIGNS]
    if unknown:
        raise ValueError(f"unknown warning sign {unknown[0]!r}")
    found = [SIGN_PATTERNS[x] for x in SIGNS if x in signs]  # fixed order, no duplicates
    story = {"fine_or_bill": "fine_by_qr", "asked_by_caller": "caller_pressure",
             "prize_or_investment": "prize_upfront", "online_seller": "online_prepay",
             "family_request": "family_impersonation"}.get(purpose)
    if story:
        if story not in found:
            found.append(story)
    if int(facts.get("community_reports") or 0) >= community.WARN_AT:
        found.append("community_reports")
    if purpose != "shop_here":
        balance = float(facts.get("balance") or 0)
        if balance > 0 and float(facts.get("amount") or 0) >= DRAIN_SHARE * balance:
            found.append("drains_account")
        if not facts.get("payee_verified", False):
            found.append("unverified_payee")
        age = facts.get("receiver_account_age_days")
        if age is not None and float(age) < NEW_RECEIVER_DAYS:
            found.append("new_receiver")
    if any(p in STOP_PATTERNS for p in found):
        level = "stop"
    elif story and len(found) >= 2:  # a risky story AND a risky payment
        level = "stop"
    elif found:
        level = "caution"
    else:
        level = "none"
    return {"level": level, "patterns": found}


# Rule texts live in the translation files (i18n/<lang>.json, section "scam"); Darija is the section
# "scam_darija" of i18n/ar.json. A missing line falls back to English.
def texts(lang):
    """Title, line and checkbox texts for one warning language (en, fr, ar or dz)."""
    english = bundle("en")["scam"]
    if lang == "dz":
        table = bundle("ar").get("scam_darija", {})
    elif lang in ("fr", "ar"):
        table = bundle(lang).get("scam", {})
    else:
        table = english
    return {k: table.get(k) or english[k] for k in english}


def language_name(lang):
    """The language's own name ("Français", and so on), for the language picker."""
    return texts(lang)["self_name"]


def warning(result, lang="en"):
    """Title and one line per pattern, in `lang` (en, fr, ar or dz). Empty for level "none"."""
    table = texts(lang)
    if result["level"] == "none":
        return {"title": "", "lines": [], "ack": table["ack"]}
    return {"title": table["title_" + result["level"]], "lines": [table[p] for p in result["patterns"]],
            "ack": table["ack"]}


LANGUAGE_NAMES = {"en": "English", "fr": "French", "ar": "Modern Standard Arabic",
                  "dz": "Algerian Arabic (Darija) in Arabic script"}
CLAUDE_MODEL = "claude-opus-5-5"
CLAUDE_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "lines": {"type": "array", "items": {"type": "string"}}},
    "required": ["title", "lines"],
    "additionalProperties": False,
}
CLAUDE_SYSTEM = (
    "You write short payment-scam warnings for a bank app in Algeria. You receive the warning level and the scam "
    "patterns that a rule engine found, plus the rule texts. Rewrite them in the requested language so an ordinary "
    "person understands at once: a title of at most 8 words and one sentence per pattern, same order, same meaning. "
    "Keep every safety instruction (hang up, call the number on the card, pay only in the official app). Do not add "
    "patterns, do not soften a 'stop' level, do not add amounts, names or numbers. Reply with JSON only."
)


def claude_warning(result, lang, client=None):
    """Claude's wording of the rule warning in `lang`. Raises on any failure; the caller keeps the rule texts."""
    import anthropic

    rule = warning(result, "en")
    client = client or anthropic.Anthropic()
    response = client.beta.messages.create(
        model=CLAUDE_MODEL, max_tokens=2000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": CLAUDE_SCHEMA}},
        system=CLAUDE_SYSTEM,
        messages=[{"role": "user", "content": json.dumps({
            "language": LANGUAGE_NAMES.get(lang, "English"), "level": result["level"],
            "patterns": result["patterns"], "rule_title": rule["title"], "rule_lines": rule["lines"]})}],
    )
    if response.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"Claude stopped with {response.stop_reason}.")
    data = json.loads(next(b.text for b in response.content if b.type == "text"))
    lines = [str(x).strip() for x in data.get("lines", []) if str(x).strip()]
    title = str(data.get("title", "")).strip()
    if not title or len(lines) != len(result["patterns"]):
        raise ValueError("Claude returned an incomplete warning.")
    return {"title": title, "lines": lines, "ack": texts(lang)["ack"]}


def localized_warning(result, lang, engine="rules", client=None):
    """Warning text plus its source. The Claude engine is used only when asked; it falls back to the rules."""
    if result["level"] == "none":
        return {**warning(result, lang), "source": "rules"}
    if engine == "claude":
        try:
            return {**claude_warning(result, lang, client=client), "source": "claude"}
        except Exception as e:  # noqa: BLE001 - any failure keeps the rule texts
            return {**warning(result, lang), "source": f"rules (Claude unavailable: {type(e).__name__})"}
    return {**warning(result, lang), "source": "rules"}
