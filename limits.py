"""The payer's own daily safety limit, with a delay before a higher limit applies.

Idea adapted from BaridiMob, whose published rule caps the total of a day's transfers (50,000 DZD a day on its
official site). Here the payer chooses the cap. Lowering it applies at once. Raising it applies only after
`RAISE_DELAY_HOURS` (ASSUMPTION: 24), because scam callers often tell their victim to raise the limit "to
unblock" a payment: by the time it applies, the victim has usually hung up and called their bank.
"""
DEFAULT_LIMIT_DZD = 50_000.0   # ASSUMPTION: the same figure as BaridiMob's published daily cap
MIN_LIMIT_DZD = 1_000.0
MAX_LIMIT_DZD = 500_000.0      # the QR payment maximum (config.QR_MAX_DZD)
RAISE_DELAY_HOURS = 24         # ASSUMPTION
DAY = 86400


def new_state(limit=DEFAULT_LIMIT_DZD):
    return {"limit": float(limit), "pending": None, "spent": []}


def current_limit(state, now):
    """The limit in force at `now`; a pending raise whose time has come is applied."""
    pending = state.get("pending")
    if pending and now >= pending["from_ts"]:
        state["limit"], state["pending"] = pending["value"], None
    return state["limit"]


def set_limit(state, value, now):
    """Ask for a new limit. Returns "applied" (lower or equal) or "pending" (a raise, from_ts in the future)."""
    value = float(value)
    if not MIN_LIMIT_DZD <= value <= MAX_LIMIT_DZD:
        raise ValueError(f"limit must be between {MIN_LIMIT_DZD:.0f} and {MAX_LIMIT_DZD:.0f} DZD")
    limit = current_limit(state, now)
    if value <= limit:
        state["limit"], state["pending"] = value, None
        return "applied"
    state["pending"] = {"value": value, "from_ts": int(now) + RAISE_DELAY_HOURS * 3600}
    return "pending"


def spent_today(state, now):
    """Total of the payer's confirmed payments in the last 24 hours."""
    return sum(amount for ts, amount in state["spent"] if now - ts < DAY)


def check(state, amount, now):
    """{"ok", "limit", "spent", "left"} for a payment of `amount` at `now`."""
    limit = current_limit(state, now)
    spent = spent_today(state, now)
    left = max(0.0, limit - spent)
    return {"ok": float(amount) <= left, "limit": limit, "spent": spent, "left": left}


def record(state, amount, now):
    """Count a confirmed payment. Payments older than a day are dropped."""
    state["spent"] = [(ts, a) for ts, a in state["spent"] if now - ts < DAY] + [(int(now), float(amount))]
