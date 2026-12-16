"""Analyst assistant: help the analyst decide a case faster. It never decides.

For one case it gives:
  similar   the most similar past payments (validation days of QR-Sim DZ, by the model's own inputs) and how
            many of them really were fraud, with the most common fraud scenario among them
  checks    what to verify for this case, chosen from the case's own facts by fixed rules
  lean      what the similar payments suggest (lean fraud, lean legitimate, unclear), never applied
  note      a draft reason for the audit log, without amounts, balances or account identifiers

Optional: Claude rewrites the draft note in plain words (QTRUST_AGENT_ENGINE=claude). The facts come from the
rules; Claude only phrases them, and any failure keeps the rule note.
"""
import json
import math
import re
from functools import lru_cache

import numpy as np

from qtrust import reference
from qtrust.i18n import ui

K = 50
LEAN_FRAUD, LEAN_LEGIT = 0.6, 0.05
MISSING = -1.0  # e.g. minutes since the last payment when there is none


@lru_cache(maxsize=1)
def _neighbours_index(seed=2026):
    """Scaled validation-day features, their labels and scenarios."""
    frame, X, names = reference.load(seed)
    rows = np.flatnonzero((frame.day >= reference.VALIDATION_FIRST_DAY)
                          & (frame.day < reference.TEST_FIRST_DAY))
    data = np.nan_to_num(X[rows].astype(np.float64), nan=MISSING)
    centre = np.median(data, axis=0)
    spread = np.subtract(*np.percentile(data, [75, 25], axis=0))
    spread = np.where(spread > 0, spread, data.std(axis=0))
    spread = np.where(spread > 0, spread, 1.0)
    return {"names": names, "centre": centre, "spread": spread, "data": (data - centre) / spread,
            "fraud": frame.fraud.to_numpy()[rows], "scenario": frame.scenario.to_numpy()[rows]}


def similar(features, k=K, index=None):
    """The k nearest validation payments to this case. None when the case has no stored features."""
    index = index or _neighbours_index()
    if not features or any(n not in features for n in index["names"]):
        return None
    x = np.array([MISSING if features[n] is None or (isinstance(features[n], float) and math.isnan(features[n]))
                  else float(features[n]) for n in index["names"]])
    z = (x - index["centre"]) / index["spread"]
    dist = np.einsum("ij,ij->i", index["data"] - z, index["data"] - z)
    near = np.argpartition(dist, k)[:k]
    fraud = index["fraud"][near]
    scen = index["scenario"][near][fraud]
    top = None
    if len(scen):
        values, counts = np.unique(scen, return_counts=True)
        top = reference.SCENARIOS[int(values[np.argmax(counts)])]
    return {"n": int(k), "fraud": int(fraud.sum()), "share": float(fraud.mean()), "top_scenario": top}


def checks(case):
    """Ids of the things to verify for this case, from its own facts (most important first)."""
    f, tx = case.get("features") or {}, case.get("transaction") or {}
    out = []
    if tx.get("qr_signed") and not tx.get("qr_signature_valid", True):
        out.append("qr_signature")
    if not tx.get("qr_label_match", True):
        out.append("qr_label")
    if f.get("device_new") or float(tx.get("device_age_days", 999)) < 7:
        out.append("device")
    if f.get("amount_to_balance", 0) >= 0.5:
        out.append("balance")
    if tx.get("is_p2p") and f.get("receiver_new_for_payer"):
        out.append("new_receiver")
    if float(tx.get("receiver_account_age_days", 9999)) < 30:
        out.append("young_account")
    if f.get("receiver_new_payers_24h", 0) >= 3:
        out.append("crowd")
    if f.get("payer_tx_count_1h", 0) >= 2:
        out.append("burst")
    if f.get("amount_to_payer_mean", 0) >= 5:
        out.append("unusual_amount")
    if f.get("is_night"):
        out.append("night")
    return out or ["none"]


def lean(sim):
    if sim is None:
        return "unknown"
    if sim["share"] >= LEAN_FRAUD:
        return "fraud"
    if sim["share"] <= LEAN_LEGIT:
        return "legit"
    return "unclear"


def draft_note(case, sim, check_ids, lang="en"):
    """A reason for the audit log in `lang`: decision, score, similar cases and checks. No amounts or ids."""
    parts = [ui("asst.note_head", lang, decision=case["decision"], score=f"{case['risk_score']:.4f}")]
    if sim:
        parts.append(ui("asst.note_similar", lang, fraud=sim["fraud"], n=sim["n"]))
    named = [ui("asst.chk_" + c, lang) for c in check_ids if c != "none"]
    if named:
        parts.append(ui("asst.note_checks", lang, checks="; ".join(named[:3])))
    return " ".join(parts)


def advise(case, lang="en", index=None):
    """Everything the assistant shows for one case."""
    sim = similar(case.get("features"), index=index)
    ids = checks(case)
    return {"similar": sim, "checks": ids, "lean": lean(sim), "note": draft_note(case, sim, ids, lang),
            "source": "rules"}


CLAUDE_MODEL = "claude-opus-5-5"
CLAUDE_SCHEMA = {"type": "object", "properties": {"note": {"type": "string"}}, "required": ["note"],
                 "additionalProperties": False}
CLAUDE_SYSTEM = (
    "You help a fraud analyst at an Algerian bank write the reason for a case decision. You receive facts from a "
    "rule engine: the model decision and score, how many similar past payments were fraud, and the checks to do. "
    "Write one short paragraph (at most 60 words) in the requested language that a colleague understands at once. "
    "Use only the facts given. Do not add amounts, balances, names, account numbers or a final verdict: the "
    "analyst decides. Reply with JSON only."
)
LANGUAGE_NAMES = {"en": "English", "fr": "French", "ar": "Modern Standard Arabic"}


def claude_note(case, advice, lang="en", client=None):
    """Claude's wording of the rule note. Raises on any failure; the caller keeps the rule note."""
    import anthropic

    client = client or anthropic.Anthropic()
    facts = {"language": LANGUAGE_NAMES.get(lang, "English"), "decision": case["decision"],
             "risk_score": round(float(case["risk_score"]), 4), "similar": advice["similar"],
             "checks": [ui("asst.chk_" + c, "en") for c in advice["checks"]], "rule_note": advice["note"]}
    response = client.beta.messages.create(
        model=CLAUDE_MODEL, max_tokens=2000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": CLAUDE_SCHEMA}},
        system=CLAUDE_SYSTEM, messages=[{"role": "user", "content": json.dumps(facts)}],
    )
    if response.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"Claude stopped with {response.stop_reason}.")
    note = str(json.loads(next(b.text for b in response.content if b.type == "text")).get("note", "")).strip()
    sim = advice["similar"] or {}
    allowed = {f"{case['risk_score']:.4f}", str(sim.get("fraud", "")), str(sim.get("n", ""))}
    if not note or any(num not in allowed for num in re.findall(r"\d+(?:[.,]\d+)?", note)):
        raise ValueError("Claude's note is empty or adds numbers that are not in the facts.")
    return note


def advise_with_engine(case, lang="en", engine="rules", client=None, index=None):
    advice = advise(case, lang, index=index)
    if engine == "claude":
        try:
            advice["note"], advice["source"] = claude_note(case, advice, lang, client=client), "claude"
        except Exception as e:  # noqa: BLE001 - any failure keeps the rule note
            advice["source"] = f"rules (Claude unavailable: {type(e).__name__})"
    return advice
