"""Analyst review workflow and audit history (pure Python, no UI).

Rules enforced here:
  * A model decision (APPROVE / VERIFY / REVIEW / BLOCK) is never a confirmed fraud case.
  * Only an analyst action can set a case to CONFIRMED_FRAUD, LEGITIMATE or ESCALATED.
  * Case status changes follow the explicit TRANSITIONS table below. Final outcomes are terminal.
  * Every accepted change appends exactly one audit event. Rejected changes append nothing.
  * The audit history stores no amounts, balances or account data: only a reference,
    timestamps, model version, score, decision, short explanation, status change and an
    optional analyst reason (with a guard against long digit runs, which look like account numbers).

Status model
  OPEN             Assessed by the model (VERIFY, REVIEW or BLOCK decision), awaiting initial analyst review.
  ESCALATED        Sent for second review. Still in the queue; distinct label from OPEN.
  CONFIRMED_FRAUD  Final. Set only by an analyst.
  LEGITIMATE       Final. Set only by an analyst.
  AGENT_APPROVED   The decision agent released the payment (agent-in-control mode). An analyst can override.
  AGENT_BLOCKED    The decision agent held the payment (agent-in-control mode). An analyst can override.
                   An agent BLOCK is a hold, not a confirmed fraud: only an analyst confirms fraud.
  AWAITING_CUSTOMER  A REVIEW case sent to the customer for confirmation ("was this you?") instead of an analyst.
  CUSTOMER_CONFIRMED The customer confirmed the payment, so it is released. An analyst can still override.
                   "Not me" or no answer sends the case back to OPEN for an analyst ("not me" goes first).
  AGENT_HELD       No analyst was available, so the agent paused the payment for at most HOLD_HOURS. It is
                   never a final block and never a fraud finding. An analyst releases or confirms it.
  HOLD_EXPIRED     A hold ran out with no analyst decision: the payment was cancelled and the money never
                   left the payer's account. An analyst can still record the outcome.

Analyst-away mode (record_away_decision): when no analyst is on duty, or a case has waited longer than
WAIT_LIMIT_MINUTES, the agent acts, within limits that can only make it more careful than an analyst:
  * APPROVE only up to AWAY_APPROVE_MAX_DZD; a larger payment is held instead.
  * BLOCK becomes a temporary hold (AGENT_HELD), never a final block.
  * REVIEW goes to the customer ("was this you?") when the model said REVIEW, otherwise it is held.
Every away decision is marked for re-check: an analyst agrees with it or overrides it on the next shift.

Persistence: the Streamlit app keeps these objects in st.session_state. That state lasts only
while the browser session runs. It is NOT permanent storage; the UI says so.
"""
import re
import uuid
from datetime import datetime, timedelta, timezone

OPEN = "OPEN"
ESCALATED = "ESCALATED"
CONFIRMED_FRAUD = "CONFIRMED_FRAUD"
LEGITIMATE = "LEGITIMATE"
AGENT_APPROVED = "AGENT_APPROVED"
AGENT_BLOCKED = "AGENT_BLOCKED"
AWAITING_CUSTOMER = "AWAITING_CUSTOMER"
CUSTOMER_CONFIRMED = "CUSTOMER_CONFIRMED"
AGENT_HELD = "AGENT_HELD"
HOLD_EXPIRED = "HOLD_EXPIRED"

STATUS_LABELS = {
    OPEN: "Awaiting Initial Review",
    ESCALATED: "Escalated (Second Review)",
    CONFIRMED_FRAUD: "Confirmed Fraud",
    LEGITIMATE: "Legitimate",
    AGENT_APPROVED: "Approved by agent",
    AGENT_BLOCKED: "Blocked by agent (hold)",
    AWAITING_CUSTOMER: "Waiting for the customer",
    CUSTOMER_CONFIRMED: "Released: customer confirmed",
    AGENT_HELD: "Held by agent (no analyst available)",
    HOLD_EXPIRED: "Cancelled: hold expired",
}
# Analyst Dispositions are the only way to leave OPEN or ESCALATED.
ANALYST_ACTIONS = (CONFIRMED_FRAUD, LEGITIMATE, ESCALATED)
FINAL_STATUSES = frozenset({CONFIRMED_FRAUD, LEGITIMATE})
QUEUE_STATUSES = frozenset({OPEN, ESCALATED})
AGENT_STATUSES = frozenset({AGENT_APPROVED, AGENT_BLOCKED, AGENT_HELD, HOLD_EXPIRED})
AGENT_MODES = ("human", "agent")  # human: agent recommends only; agent: agent's APPROVE/BLOCK is applied
AGENT_DECISIONS = ("APPROVE", "REVIEW", "BLOCK")
CUSTOMER_STATUSES = frozenset({AWAITING_CUSTOMER, CUSTOMER_CONFIRMED})
CUSTOMER_ANSWERS = ("confirmed", "denied", "no_answer")
REVIEW_MODES = ("analyst", "customer")  # who handles a REVIEW case first

# Transition policy: current status -> statuses an analyst may move it to.
# Final statuses have no outgoing transitions. Repeating the current status is not a transition.
TRANSITIONS = {
    OPEN: frozenset({CONFIRMED_FRAUD, LEGITIMATE, ESCALATED}),
    ESCALATED: frozenset({CONFIRMED_FRAUD, LEGITIMATE}),
    CONFIRMED_FRAUD: frozenset(),
    LEGITIMATE: frozenset(),
    # An analyst can always override an agent decision.
    AGENT_APPROVED: frozenset({CONFIRMED_FRAUD, LEGITIMATE, ESCALATED}),
    AGENT_BLOCKED: frozenset({CONFIRMED_FRAUD, LEGITIMATE, ESCALATED}),
    # An analyst can act at any time, also while the customer has not answered or after a confirmation.
    AWAITING_CUSTOMER: frozenset({CONFIRMED_FRAUD, LEGITIMATE, ESCALATED}),
    CUSTOMER_CONFIRMED: frozenset({CONFIRMED_FRAUD, LEGITIMATE, ESCALATED}),
    AGENT_HELD: frozenset({CONFIRMED_FRAUD, LEGITIMATE, ESCALATED}),
    HOLD_EXPIRED: frozenset({CONFIRMED_FRAUD, LEGITIMATE, ESCALATED}),
}
# What the agent itself may do in agent-in-control mode: only act on a case no human has touched yet.
AGENT_TRANSITIONS = {OPEN: {"APPROVE": AGENT_APPROVED, "BLOCK": AGENT_BLOCKED}}

# Analyst-away limits. ASSUMPTION: illustrative values for the prototype; a bank sets its own.
AWAY_APPROVE_MAX_DZD = 50_000   # the agent alone releases a payment up to this amount
HOLD_HOURS = 4                  # a hold lasts at most this long; then the payment is cancelled, not sent
WAIT_LIMIT_MINUTES = 10         # a case unanswered this long counts as "no analyst available"
AWAY_ACTIONS = ("approved", "held", "held_over_limit", "asked_customer", "left_for_analyst")
RECHECK_STATES = ("pending", "agreed", "overridden")

REF_PATTERN = re.compile(r"^TX-[0-9A-F]{10}$")
MAX_REASON_CHARS = 500
_LONG_DIGITS = re.compile(r"\d{9,}")  # account, card or national-ID-like digit runs
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class WorkflowError(ValueError):
    """Base class. Messages are short and safe to show to an analyst."""


class UnknownCase(WorkflowError):
    pass


class InvalidAction(WorkflowError):
    pass


class InvalidTransition(WorkflowError):
    pass


class InvalidReason(WorkflowError):
    pass


def utc_now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def status_label(status):
    return STATUS_LABELS.get(status, status)


def can_transition(status, target):
    """True when the analyst policy allows moving a case from `status` to `target`."""
    return target in TRANSITIONS.get(status, frozenset())


def validate_reference(ref):
    if not isinstance(ref, str) or not REF_PATTERN.match(ref):
        raise UnknownCase("Invalid case reference.")
    return ref


def validate_reason(reason):
    """Return the stripped reason ('' when none). Raises InvalidReason."""
    if reason is None:
        return ""
    if not isinstance(reason, str):
        raise InvalidReason("The reason must be text.")
    text = reason.strip()
    if len(text) > MAX_REASON_CHARS:
        raise InvalidReason(f"The reason must be at most {MAX_REASON_CHARS} characters.")
    if _CONTROL_CHARS.search(text):
        raise InvalidReason("The reason contains control characters.")
    if _LONG_DIGITS.search(text):
        raise InvalidReason("Do not enter account, card or ID numbers in the reason.")
    return text


def get_case(store, ref):
    ref = validate_reference(ref)
    try:
        return store["cases"][ref]
    except KeyError:
        raise UnknownCase(f"No case with reference {ref}.") from None


def new_reference(store):
    while True:
        ref = "TX-" + uuid.uuid4().hex[:10].upper()
        if ref not in store["cases"]:
            return ref


def record_assessment(store, result):
    """Create a review case from a service result and append one ASSESSED audit entry.

    `store` is a dict with keys "cases" (ref -> case) and "audit" (list). Returns the case.
    A case is created for every decision, so the analyst can inspect APPROVE cases too;
    the queue view filters them out by default.
    """
    ref = new_reference(store)
    ts = utc_now_iso()
    case = {
        "ref": ref,
        "created_utc": ts,
        "decision": result["decision"],
        "risk_score": result["risk_score"],
        "model_version": result["model"]["version"],
        "explanation": result["explanation"]["text"],
        "transaction": dict(result["transaction"]),  # kept in memory for the demo only
        "status": OPEN,
        "status_utc": None,
        "reason": "",
        "latency_ms": result.get("latency_ms"),
        "engine": result["model"].get("engine", "qrsim"),
        "language": result["explanation"].get("language", "en"),
        # The reasons and signals are stored with the case, so the analyst sees what the model saw at decision time.
        "reasons": list(result.get("reasons", [])),
        "signals": [dict(s) for s in result.get("signals", [])],
        # The model's inputs at decision time, for the analyst assistant (kept in memory, never in the audit log).
        "features": dict(result.get("features", {})),
        "thresholds": result.get("thresholds"),
    }
    store["cases"][ref] = case
    store["audit"].append(audit_entry(case, event="ASSESSED", ts=ts, from_status="", to_status=OPEN))
    return case


def audit_entry(case, event, ts=None, from_status="", to_status=None, reason=""):
    """Audit line without amounts, balances or account identifiers."""
    return {
        "ref": case["ref"],
        "timestamp_utc": ts or utc_now_iso(),
        "event": event,
        "model_version": case["model_version"],
        "risk_score": round(case["risk_score"], 8),
        "decision": case["decision"],
        "explanation": case["explanation"],
        "from_status": from_status,
        "to_status": to_status if to_status is not None else case["status"],
        "reason": reason,
    }


def apply_disposition(store, ref, action, reason=""):
    """Apply an analyst action to a case.

    Raises UnknownCase, InvalidAction, InvalidReason or InvalidTransition (all WorkflowError).
    On error nothing is changed and no audit event is written.
    """
    case = get_case(store, ref)
    if action not in ANALYST_ACTIONS:
        raise InvalidAction(f"Unknown analyst action: {action!r}.")
    reason = validate_reason(reason)
    current = case["status"]
    if action == current:
        raise InvalidTransition(f"Case {case['ref']} is already '{status_label(current)}'.")
    if not can_transition(current, action):
        if current in FINAL_STATUSES:
            raise InvalidTransition(
                f"Case {case['ref']} is final ('{status_label(current)}') and cannot be changed.")
        raise InvalidTransition(
            f"Case {case['ref']} cannot move from '{status_label(current)}' to '{status_label(action)}'.")
    ts = utc_now_iso()
    case["status"] = action
    case["status_utc"] = ts
    case["reason"] = reason
    away = case.get("away")
    if away and away["recheck"] == "pending":
        away["recheck"] = recheck_result(away["action"], action)
    event = "ESCALATED" if action == ESCALATED else "DISPOSITION"
    store["audit"].append(audit_entry(case, event=event, ts=ts, from_status=current,
                                      to_status=action, reason=reason))
    return case


def record_agent_decision(store, ref, decision, rationale, source, mode):
    """Record the decision agent's output on a case and append one audit event.

    mode "human": the decision is a recommendation; the case status does not change (event AGENT_RECOMMENDATION).
    mode "agent": an APPROVE or BLOCK on an OPEN case is applied as AGENT_APPROVED / AGENT_BLOCKED
                  (event AGENT_DECISION). REVIEW, or a case a human already handled, leaves the status unchanged.
    The full rationale stays on the case (in memory). The audit line keeps only a short summary, so it holds
    no amounts or identifiers.
    """
    case = get_case(store, ref)
    if decision not in AGENT_DECISIONS:
        raise InvalidAction(f"Unknown agent decision: {decision!r}.")
    if mode not in AGENT_MODES:
        raise InvalidAction(f"Unknown control mode: {mode!r}.")
    ts = utc_now_iso()
    current = case["status"]
    target = AGENT_TRANSITIONS.get(current, {}).get(decision) if mode == "agent" else None
    if (case.get("customer") or {}).get("answer") == "denied":
        target = None  # the customer said "not me": only an analyst decides this case
    applied = target is not None
    case["agent"] = {"decision": decision, "rationale": list(rationale), "source": source, "mode": mode,
                     "applied": applied, "timestamp_utc": ts}
    if applied:
        case["status"] = target
        case["status_utc"] = ts
    event = "AGENT_DECISION" if applied else "AGENT_RECOMMENDATION"
    summary_line = f"agent {decision} ({source}, {mode} in control)"
    store["audit"].append(audit_entry(case, event=event, ts=ts, from_status=current,
                                      to_status=case["status"], reason=summary_line))
    return case


def ask_customer(store, ref):
    """Send a REVIEW case to the customer for confirmation instead of the analyst queue.

    Only an OPEN case with model decision REVIEW that was never sent before can be sent. BLOCK cases always
    go to an analyst. Raises InvalidTransition otherwise; nothing changes and nothing is logged.
    """
    case = get_case(store, ref)
    if case["status"] != OPEN or case["decision"] != "REVIEW" or case.get("customer"):
        raise InvalidTransition(f"Case {case['ref']} cannot be sent to the customer.")
    ts = utc_now_iso()
    case["customer"] = {"answer": None, "asked_utc": ts, "answered_utc": None}
    case["status"], case["status_utc"] = AWAITING_CUSTOMER, ts
    store["audit"].append(audit_entry(case, event="CUSTOMER_ASKED", ts=ts, from_status=OPEN,
                                      to_status=AWAITING_CUSTOMER, reason="customer asked to confirm"))
    return case


def record_customer_answer(store, ref, answer):
    """Record the customer's answer to a confirmation request.

    confirmed  -> CUSTOMER_CONFIRMED (payment released; an analyst can still override).
    denied     -> OPEN, first in the analyst queue ("not me" is a strong fraud signal, not a finding).
    no_answer  -> OPEN, back to the analyst queue.
    """
    case = get_case(store, ref)
    if answer not in CUSTOMER_ANSWERS:
        raise InvalidAction(f"Unknown customer answer: {answer!r}.")
    if case["status"] != AWAITING_CUSTOMER:
        raise InvalidTransition(f"Case {case['ref']} is not waiting for the customer.")
    ts = utc_now_iso()
    target = CUSTOMER_CONFIRMED if answer == "confirmed" else OPEN
    case["customer"].update(answer=answer, answered_utc=ts)
    case["status"], case["status_utc"] = target, ts
    event = {"confirmed": "CUSTOMER_CONFIRMED", "denied": "CUSTOMER_DENIED", "no_answer": "CUSTOMER_NO_ANSWER"}[answer]
    store["audit"].append(audit_entry(case, event=event, ts=ts, from_status=AWAITING_CUSTOMER,
                                      to_status=target, reason=f"customer answer: {answer}"))
    return case


def customer_cases(store):
    """Cases with the customer (waiting or confirmed) that no analyst has overridden, newest first."""
    items = [c for c in store["cases"].values() if c["status"] in CUSTOMER_STATUSES]
    return sorted(items, key=lambda c: c["status_utc"] or "", reverse=True)


def agent_decided(store):
    """Cases the agent decided in agent-in-control mode and no analyst has overridden yet, newest first."""
    items = [c for c in store["cases"].values() if c["status"] in AGENT_STATUSES]
    return sorted(items, key=lambda c: c["status_utc"] or "", reverse=True)


def queue(store, include_approved=False):
    """Cases waiting for an analyst outcome (OPEN or ESCALATED), newest first. A case whose customer said
    "not me" comes before all others.

    APPROVE cases are excluded unless include_approved=True.
    """
    items = [c for c in store["cases"].values()
             if c["status"] in QUEUE_STATUSES and (include_approved or c["decision"] != "APPROVE")]
    items.sort(key=lambda c: c["created_utc"], reverse=True)
    return sorted(items, key=lambda c: (c.get("customer") or {}).get("answer") != "denied")


def summary(store):
    cases = list(store["cases"].values())
    decisions = {"APPROVE": 0, "VERIFY": 0, "REVIEW": 0, "BLOCK": 0}
    for c in cases:
        decisions[c["decision"]] = decisions.get(c["decision"], 0) + 1
    statuses = {s: 0 for s in STATUS_LABELS}
    for c in cases:
        statuses[c["status"]] = statuses.get(c["status"], 0) + 1
    latencies = [c["latency_ms"] for c in cases if c.get("latency_ms") is not None]
    final_total = statuses[LEGITIMATE] + statuses[CONFIRMED_FRAUD]
    return {
        "total": len(cases),
        "decisions": decisions,
        "statuses": statuses,
        "open": statuses[OPEN],
        "escalated": statuses[ESCALATED],
        "confirmed_fraud": statuses[CONFIRMED_FRAUD],
        "legitimate": statuses[LEGITIMATE],
        # Share of analyst-final cases judged legitimate. This is NOT a measured model false-positive
        # rate: it covers only the cases an analyst has reviewed in this session.
        "legitimate_share_of_final": (statuses[LEGITIMATE] / final_total) if final_total else None,
        "mean_latency_ms": (sum(latencies) / len(latencies)) if latencies else None,
    }


def new_store():
    return {"cases": {}, "audit": []}


def append_decision_log(entry, path=None):
    """Append one audit entry as a JSON line to the decision log (data/decision_log.jsonl by default).

    The entry has no amounts, balances or identifiers (see audit_entry). The log is append-only: this
    function never rewrites or deletes lines. Each line is chained to the one before (qtrust/audit.py), so an
    edit or a deletion is detected by audit.verify().
    """
    from qtrust import audit

    audit.append(entry, path)


def read_decision_log(path=None, limit=500):
    """Most recent `limit` log lines (newest last). Missing file -> empty list."""
    import json
    import os
    from qtrust import config

    path = path or config.DECISION_LOG_PATH
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        lines = f.readlines()
    return [json.loads(line) for line in lines[-limit:] if line.strip()]


# ---------------------------------------------------------------- analyst-away mode

def _parse_iso(ts):
    return datetime.fromisoformat(ts) if ts else None


def recheck_result(away_action, analyst_action):
    """Did the analyst's later outcome agree with what the agent did while no analyst was available?

    The agent released the payment: agreed only if the analyst finds it legitimate.
    The agent held it or asked the customer: agreed if the analyst confirms fraud or escalates (caution was
    justified), overridden if the analyst finds it legitimate (the hold was a false alarm).
    """
    if away_action == "approved":
        return "agreed" if analyst_action == LEGITIMATE else "overridden"
    return "overridden" if analyst_action == LEGITIMATE else "agreed"


def is_unattended(case, on_duty, now=None, wait_limit_minutes=WAIT_LIMIT_MINUTES):
    """True when no analyst can be counted on for this case: nobody is on duty, or it has waited too long."""
    if not on_duty:
        return True
    now = now or datetime.now(timezone.utc)
    created = _parse_iso(case["created_utc"])
    return (now - created).total_seconds() > wait_limit_minutes * 60


def record_away_decision(store, ref, decision, rationale, source, now=None,
                         approve_max=AWAY_APPROVE_MAX_DZD, hold_hours=HOLD_HOURS):
    """Apply the agent's decision on an OPEN case while no analyst is available, within the away limits.

    Returns the case. Its "away" record says what was done and when a hold ends; "recheck" starts as
    "pending" so an analyst looks at it on the next shift. A case whose customer said "not me" is left for an
    analyst. Raises InvalidAction for an unknown decision and InvalidTransition when the case is not OPEN.
    """
    case = get_case(store, ref)
    if decision not in AGENT_DECISIONS:
        raise InvalidAction(f"Unknown agent decision: {decision!r}.")
    if case["status"] != OPEN:
        raise InvalidTransition(f"Case {case['ref']} is not waiting for a first decision.")
    now = now or datetime.now(timezone.utc)
    ts = now.replace(microsecond=0).isoformat()
    amount = float(case["transaction"].get("amount", 0.0))
    denied = (case.get("customer") or {}).get("answer") == "denied"
    hold_until = None
    if denied:
        action, target = "left_for_analyst", OPEN
    elif decision == "APPROVE" and case["decision"] != "BLOCK" and amount <= approve_max:
        action, target = "approved", AGENT_APPROVED
    elif decision == "REVIEW" and case["decision"] == "REVIEW" and not case.get("customer"):
        action, target = "asked_customer", OPEN  # ask_customer below moves it to AWAITING_CUSTOMER
    else:
        action = "held_over_limit" if decision == "APPROVE" else "held"
        target = AGENT_HELD
        hold_until = (now + timedelta(hours=hold_hours)).replace(microsecond=0).isoformat()
    current = case["status"]
    case["agent"] = {"decision": decision, "rationale": list(rationale), "source": source, "mode": "away",
                     "applied": target != OPEN, "timestamp_utc": ts}
    case["away"] = {"action": action, "decided_utc": ts, "hold_until_utc": hold_until,
                    "recheck": "pending" if action != "left_for_analyst" else "agreed"}
    if target != current:
        case["status"], case["status_utc"] = target, ts
    store["audit"].append(audit_entry(case, event="AGENT_AWAY_DECISION", ts=ts, from_status=current,
                                      to_status=case["status"],
                                      reason=f"agent {decision} ({source}, no analyst available): {action}"))
    if action == "asked_customer":
        ask_customer(store, ref)
    return case


def expire_holds(store, now=None):
    """Cancel every hold that ran out with no analyst decision. Returns the cases that expired."""
    now = now or datetime.now(timezone.utc)
    expired = []
    for case in store["cases"].values():
        away = case.get("away") or {}
        if case["status"] == AGENT_HELD and away.get("hold_until_utc") and _parse_iso(away["hold_until_utc"]) <= now:
            ts = now.replace(microsecond=0).isoformat()
            case["status"], case["status_utc"] = HOLD_EXPIRED, ts
            store["audit"].append(audit_entry(case, event="HOLD_EXPIRED", ts=ts, from_status=AGENT_HELD,
                                              to_status=HOLD_EXPIRED, reason="hold ended: payment cancelled"))
            expired.append(case)
    return expired


def recheck_pending(store):
    """Cases the agent handled while no analyst was available that no analyst has looked at yet, oldest first."""
    items = [c for c in store["cases"].values() if (c.get("away") or {}).get("recheck") == "pending"]
    return sorted(items, key=lambda c: c["away"]["decided_utc"])


def agree_with_agent(store, ref, reason=""):
    """An analyst confirms the agent's away decision was right. The case status does not change."""
    case = get_case(store, ref)
    reason = validate_reason(reason)
    away = case.get("away")
    if not away or away["recheck"] != "pending":
        raise InvalidTransition(f"Case {case['ref']} has no agent decision to re-check.")
    away["recheck"] = "agreed"
    store["audit"].append(audit_entry(case, event="AWAY_RECHECK_AGREED", from_status=case["status"],
                                      to_status=case["status"], reason=reason or "analyst agreed with the agent"))
    return case


def away_stats(store):
    """How the agent's away decisions fared at re-check: counts of pending, agreed and overridden."""
    counts = {state: 0 for state in RECHECK_STATES}
    for c in store["cases"].values():
        away = c.get("away")
        if away and away["action"] != "left_for_analyst":
            counts[away["recheck"]] += 1
    counts["total"] = sum(counts[s] for s in RECHECK_STATES)
    return counts
