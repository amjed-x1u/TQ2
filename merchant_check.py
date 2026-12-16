"""Merchant self-check: is the QR sticker on my counter really mine, and does it pay me?

Quishing at a shop works by covering the shop's sticker with one that pays someone else. The customer can
check (see the customer page), but the shop is best placed to notice first: it knows which code it put up.
The merchant scans or photographs the sticker on display; the app runs the same integrity checks a payer's
app runs and answers in shop words:

    readable   the code is a TQ2 sticker the app can read
    genuine    signed with a key registered to a merchant, and the signature is valid (nothing was edited)
    yours      it is YOUR merchant identifier, not another shop's genuine sticker
    pays_you   the money goes to the account registered for your shop
    your_name  it shows your registered shop name
    registration  your registration and signing key are active
    fresh      not expired; "renew soon" when fewer than RENEW_DAYS days are left

Verdict: "replace_now" when any of readable/genuine/yours/pays_you/your_name/registration fails (do not let
customers pay with it), "renew" when it expired or expires soon, otherwise "ok".
Nothing here changes the QR format, the signing or the checks: it reads verify_qr's results.
"""
import time

from qtrust.qr.integrity import verify_qr

RENEW_DAYS = 14
GROUPS = {
    "readable": ("format",),
    "genuine": ("key_known", "key_status", "signature"),
    "yours": ("beneficiary",),
    "pays_you": ("recipient_match",),
    "your_name": ("merchant_name_match",),
    "registration": ("merchant_known", "merchant_status"),
}
BLOCKING = ("readable", "genuine", "yours", "pays_you", "your_name", "registration")


def check_sticker(text, registry, merchant_id, now=None):
    """Rows {id, status: pass|fail|warn|skip, days_left?} and a verdict for the sticker `text`."""
    now = int(now if now is not None else time.time())
    result = verify_qr(text, registry, now, expected_merchant_id=merchant_id)
    by_id = {c["id"]: c for c in result["checks"]}
    rows = []
    for group, ids in GROUPS.items():
        states = [by_id[i]["status"] for i in ids if i in by_id]
        if any(s == "fail" for s in states):
            status = "fail"
        elif states and all(s == "pass" for s in states):
            status = "pass"
        else:
            status = "skip"
        rows.append({"id": group, "status": status})
    payload = result["payload"] or {}
    # "Pays you" and "your name" are judged against YOUR registry entry, so a genuine sticker of another shop
    # fails them too (verify_qr compares the sticker with the shop it names).
    me = registry.merchant(merchant_id) or {}
    for row, field, mine in (("pays_you", "rcv", me.get("recipient_account")),
                             ("your_name", "mnm", me.get("display_name"))):
        target = next(r for r in rows if r["id"] == row)
        if field not in payload or mine is None:
            target["status"] = "skip"
        elif payload[field] != mine:
            target["status"] = "fail"
    days_left = None
    if "exp" in payload:
        days_left = (int(payload["exp"]) - now) / 86400
        fresh = "fail" if days_left < 0 else "warn" if days_left < RENEW_DAYS else "pass"
    else:
        fresh = "skip"
    rows.append({"id": "fresh", "status": fresh, "days_left": days_left})
    status = {r["id"]: r["status"] for r in rows}
    if any(status[g] in ("fail", "skip") for g in BLOCKING):
        verdict = "replace_now"
    elif fresh in ("fail", "warn"):
        verdict = "renew"
    else:
        verdict = "ok"
    return {"verdict": verdict, "rows": rows, "level": result["level"],
            "shown_merchant": payload.get("mid"), "shown_name": payload.get("mnm")}
