"""Tamper-evident decision log: every line carries a keyed hash that chains it to the line before.

    chain_n = HMAC-SHA256(key, chain_{n-1} + "|" + canonical JSON of line n without its chain fields)

Changing, deleting, inserting or reordering any line breaks the chain from that point, and `verify` names the
first broken line. Someone who also knows the key could rebuild the chain, so the key (QTRUST_AUDIT_KEY) must be
a secret held apart from the log file. Lines written before chaining existed are reported as "legacy" and are
not counted as broken; the chain starts after them.
"""
import hashlib
import hmac
import json
import os
import threading

from qtrust import config

AUDIT_KEY_ENV = "QTRUST_AUDIT_KEY"
DEFAULT_AUDIT_KEY = "qtrust-demo-audit-key"  # demonstration only; a deployment sets a secret key
GENESIS = "GENESIS"
CHAIN_FIELDS = ("chain_prev", "chain")
_lock = threading.Lock()


def using_demo_key():
    return not os.environ.get(AUDIT_KEY_ENV)


def _key():
    return (os.environ.get(AUDIT_KEY_ENV) or DEFAULT_AUDIT_KEY).encode("utf-8")


def _body(entry):
    return json.dumps({k: v for k, v in entry.items() if k not in CHAIN_FIELDS}, ensure_ascii=False, sort_keys=True)


def link(prev, entry):
    """The chain value of `entry` after `prev`."""
    return hmac.new(_key(), (prev + "|" + _body(entry)).encode("utf-8"), hashlib.sha256).hexdigest()


def _last_chain(path):
    """Chain value of the last line, GENESIS for an empty file or one whose last line has no chain."""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return GENESIS
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        pos, tail = f.tell(), b""
        while pos > 0 and tail.count(b"\n") < 2:  # read backwards until the last full line is in `tail`
            step = min(4096, pos)
            pos -= step
            f.seek(pos)
            tail = f.read(step) + tail
    lines = [x for x in tail.split(b"\n") if x.strip()]
    if not lines:
        return GENESIS
    try:
        return json.loads(lines[-1].decode("utf-8")).get("chain") or GENESIS
    except ValueError:
        return GENESIS


def append(entry, path=None):
    """Append `entry` to the log with its chain fields. Returns the written line as a dict."""
    path = path or config.DECISION_LOG_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with _lock:
        prev = _last_chain(path)
        line = {k: v for k, v in entry.items() if k not in CHAIN_FIELDS}
        line["chain_prev"] = prev
        line["chain"] = link(prev, line)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
    return line


def verify(path=None):
    """Check the whole log. Returns {"ok", "lines", "chained", "legacy", "first_bad", "reason"}.

    first_bad is the 1-based line number of the first line that breaks the chain (None when ok)."""
    path = path or config.DECISION_LOG_PATH
    out = {"ok": True, "lines": 0, "chained": 0, "legacy": 0, "first_bad": None, "reason": ""}
    if not os.path.exists(path):
        return out
    prev = GENESIS
    started = False
    with open(path, "r", encoding="utf-8") as f:
        for n, raw in enumerate(f, start=1):
            if not raw.strip():
                continue
            out["lines"] += 1
            try:
                entry = json.loads(raw)
            except ValueError:
                return {**out, "ok": False, "first_bad": n, "reason": "not_json"}
            if "chain" not in entry:
                if started:  # an unchained line after the chain began: inserted by hand
                    return {**out, "ok": False, "first_bad": n, "reason": "unchained"}
                out["legacy"] += 1
                continue
            started = True
            if entry.get("chain_prev") != prev:
                return {**out, "ok": False, "first_bad": n, "reason": "broken_link"}
            if not hmac.compare_digest(entry["chain"], link(prev, entry)):
                return {**out, "ok": False, "first_bad": n, "reason": "altered"}
            prev = entry["chain"]
            out["chained"] += 1
    return out
