"""Speed limit on QR checks, against "testing": a fraudster checks many codes or amounts to learn what passes.

A sliding window: at most MAX_CHECKS checks in WINDOW_SECONDS (ASSUMPTION: 20 in 10 minutes, far above what
a real payer needs). Over the limit the check is refused with the time to wait. Nothing is learned or stored
beyond the times of the recent checks.
"""
MAX_CHECKS = 20          # ASSUMPTION
WINDOW_SECONDS = 600     # ASSUMPTION: 10 minutes


def allow(times, now, max_checks=MAX_CHECKS, window=WINDOW_SECONDS):
    """(allowed, wait_seconds). `times` is a list of earlier check times; an allowed check is appended to it."""
    times[:] = [t for t in times if now - t < window]
    if len(times) >= max_checks:
        return False, int(times[0] + window - now) + 1
    times.append(now)
    return True, 0
