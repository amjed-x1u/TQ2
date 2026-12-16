"""Shared warning list between banks: share what an account did, never who the customer is.

Problem: the bank that sends a payment decides whether to send it, but it sees only its own customers'
payments. A mule account at another bank looks quiet from there: only a few of the mule's payers bank with
the sender. Each bank alone sees part of the crowd.

Design (a prototype of what a consortium or the central bank could run):
  token     HMAC-SHA256(consortium key, account id): the same account gives the same token at every member
            bank, and the list holds no account number. The key is shared only between members.
  entry     {token, reason, bank, listed_day, expires_day}: no amount, no name, no customer data
  use       before sending, the payer's bank checks the receiver's token. A hit means "hold for review and warn
            the customer", never an automatic block: a listing is one bank's signal, not a court decision.
  expiry    entries expire after ENTRY_DAYS unless the listing bank renews them

Limit, stated plainly: a member who holds the key can test whether any account number it already knows is on
the list. That is the point of the list, and why the key stays inside the consortium.

`study()` measures what sharing adds on QR-Sim DZ: payers and accounts are spread over N_BANKS banks; each bank
builds the mule watch list of qtrust/mules.py from the payments it can see (its customers' outgoing payments
and the payments into accounts it holds). "Alone" checks a payment against the sender's own list; "shared"
against all members' lists (verdicts shared). "Pooled" shares counts instead: each bank reports, per account
token, how many of ITS customers paid it, how many for the first time, and their score total (no amounts); the
counts are added up and the rule is applied once to the whole crowd.
"""
import hashlib
import hmac
import os
from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

from qtrust import config, mules, reference

N_BANKS = 3
ENTRY_DAYS = 30
REASONS = ("mule_watch", "confirmed_fraud")
MODES = ("alone", "shared", "pooled")


def consortium_key():
    return (os.environ.get(config.CONSORTIUM_KEY_ENV) or config.DEFAULT_CONSORTIUM_KEY).encode("utf-8")


def token(account_id, key=None):
    """The account's token on the shared list (32 hex characters)."""
    return hmac.new(key or consortium_key(), str(account_id).encode("utf-8"), hashlib.sha256).hexdigest()[:32]


@dataclass(frozen=True)
class Entry:
    token: str
    reason: str
    bank: str
    listed_day: int
    expires_day: int


class SharedList:
    """The list as members see it: tokens only."""

    def __init__(self, key=None):
        self.key = key or consortium_key()
        self._entries = {}

    def publish(self, account_id, *, bank, reason, day, days=ENTRY_DAYS):
        if reason not in REASONS:
            raise ValueError(f"unknown reason {reason!r}")
        entry = Entry(token(account_id, self.key), reason, bank, int(day), int(day) + int(days))
        self._entries[(entry.token, bank)] = entry  # a bank renews its own entry; other banks keep theirs
        return entry

    def check(self, account_id, day):
        """Active entries for this account on `day` (empty when it is not listed)."""
        tk = token(account_id, self.key)
        return [e for (t, _), e in self._entries.items() if t == tk and e.listed_day <= day < e.expires_day]

    def entries(self):
        return [asdict(e) for e in self._entries.values()]


def bank_of(ids, n_banks=N_BANKS, salt="bank"):
    """Stable assignment of payers or accounts to banks (same id, same bank)."""
    return np.array([int(hashlib.sha256(f"{salt}|{i}".encode()).hexdigest()[:8], 16) % n_banks for i in ids])


def _bank_columns(frame, n_banks):
    payers, receivers = frame.payer.unique(), frame.receiver.unique()
    pb = dict(zip(payers, bank_of(payers, n_banks, "payer")))
    rb = dict(zip(receivers, bank_of(receivers, n_banks, "account")))
    return frame.assign(payer_bank=frame.payer.map(pb).astype(int), receiver_bank=frame.receiver.map(rb).astype(int))


def bank_report(frame, bank, day, review_from, window=mules.WINDOW_DAYS):
    """What one bank sends for `day`: per receiving account, counts from ITS OWN customers' payments in the
    window before `day`. No amounts, no payer ids. (Indexed by account here; a real report uses tokens.)"""
    past = frame[(frame.payer_bank == bank) & (frame.day >= day - window) & (frame.day < day)]
    g = past.groupby("receiver")
    return pd.DataFrame({"payers": g.payer.nunique(), "payments": g.size(),
                         "first_time_payments": g.receiver_new_for_payer.sum(), "score_sum": g.score.sum()})


def pooled_features(reports):
    """Add the banks' reports up. A payer banks with one bank only, so distinct payers simply add up."""
    total = pd.concat(reports).groupby(level=0).sum()
    return pd.DataFrame({"payers": total.payers, "payments": total.payments,
                         "first_time": total.first_time_payments / total.payments,
                         "mean_score": total.score_sum / total.payments})


def study(review_from, seed=2026, n_banks=N_BANKS):
    """Alone versus shared, on the test days, with the mule rule chosen in qtrust/mules.py."""
    picked = mules.study(review_from, seed)["rules"].get("crowd_model")
    if not picked:
        return {"rule": None}
    rule = mules.Rule(**picked["rule"])
    frame, _, _ = reference.load(seed)
    frame = _bank_columns(frame, n_banks)
    test_days = range(reference.TEST_FIRST_DAY, int(frame.day.max()) + 1)
    rows, found = [], {"alone": set(), "shared": set(), "pooled": set()}
    active = set()
    for day in test_days:
        lists = []
        for b in range(n_banks):
            seen = frame[(frame.payer_bank == b) | (frame.receiver_bank == b)]
            feats = mules.receiver_features(seen, day, review_from)
            lists.append(set(feats.index[mules.watched(feats, rule)]))
        shared = set().union(*lists)
        pooled = pooled_features([bank_report(frame, b, day, review_from) for b in range(n_banks)])
        pooled_list = set(pooled.index[mules.watched(pooled, rule)])
        today = frame[frame.day == day]
        alone_hit = np.array([r in lists[b] for r, b in zip(today.receiver, today.payer_bank)])
        shared_hit = today.receiver.isin(shared).to_numpy()
        pooled_hit = today.receiver.isin(pooled_list).to_numpy()
        rows.append(pd.DataFrame({"fraud": today.fraud.to_numpy(), "kind": today.receiver_kind.to_numpy(),
                                  "receiver": today.receiver.to_numpy(), "alone": alone_hit, "shared": shared_hit,
                                  "pooled": pooled_hit,
                                  "own_account": (today.payer_bank == today.receiver_bank).to_numpy()}))
        is_fraud_acc = today.receiver_kind.isin(mules.FRAUD_KINDS).to_numpy()
        active |= set(today.receiver[is_fraud_acc])
        for mode, hit in (("alone", alone_hit), ("shared", shared_hit), ("pooled", pooled_hit)):
            found[mode] |= set(today.receiver[hit & is_fraud_acc])
    table = pd.concat(rows, ignore_index=True)
    to_mules = table.kind.isin(mules.FRAUD_KINDS).to_numpy()
    legit = ~table.fraud.to_numpy()
    out = {"rule": asdict(rule), "banks": n_banks, "test_days": [test_days[0], test_days[-1]]}
    for mode in MODES:
        hit = table[mode].to_numpy()
        other = to_mules & ~table.own_account.to_numpy()
        out[mode] = {
            "mule_payments_held": float(hit[to_mules].mean()) if to_mules.any() else 0.0,
            "mule_payments_held_other_bank": float(hit[other].mean()) if other.any() else 0.0,
            "legit_held": float(hit[legit].mean()) if legit.any() else 0.0,
            "accounts_found": len(found[mode]),
        }
    out["mule_payments"] = int(to_mules.sum())
    out["accounts_active"] = len(active)
    out["cross_bank_share"] = float((to_mules & ~table.own_account.to_numpy()).sum() / max(to_mules.sum(), 1))
    return out


def demo_list(review_from, seed=2026):
    """A shared list for the page's lookup box: the last test day's watch list, published by each account's bank."""
    res = mules.study(review_from, seed)
    wl = res.get("watch_list")
    shared = SharedList()
    if wl is None:
        return shared
    banks = bank_of(wl.receiver, N_BANKS, "account")
    for r, b in zip(wl.receiver, banks):
        shared.publish(f"R-{r}", bank=f"Bank {'ABC'[b]}", reason="mule_watch", day=res["last_day"])
    return shared
