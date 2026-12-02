"""When does Home Assistant actually need a fresh portal read (and so, maybe, a login)?

Bills change rarely: once a month a new invoice appears, and an unpaid invoice changes when
it is paid. Between those moments cached data is enough, so a dead portal session is only
worth a "please log in" when one of these reads is due:
  * the expected issue day of the next invoice (median issue day of the last invoices) + 1 day
  * the day after the due date of an unpaid invoice (to see the payment)
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import median

GRACE_DAYS = 1


def _month_day(year: int, month: int, day: int) -> date:
    from calendar import monthrange

    return date(year, month, min(day, monthrange(year, month)[1]))


def next_read_due(issued: list[date], unpaid_due: list[date], last_read: date | None,
                  today: date) -> date:
    """First date >= after the last successful read on which a fresh read is useful."""
    after = last_read or date.min
    candidates: list[date] = []
    if issued:
        recent = sorted(issued)[-6:]
        day = int(median(d.day for d in recent))
        y, m = today.year, today.month
        for _ in range(3):  # this month, next, the one after
            expected = _month_day(y, m, day) + timedelta(days=GRACE_DAYS)
            if expected > after and expected > max(recent):
                candidates.append(expected)
                break
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    for due in unpaid_due:
        check = due + timedelta(days=GRACE_DAYS)
        if check > after:
            candidates.append(check)
    if not candidates:  # no history: once a month is enough
        candidates.append((last_read or today) + timedelta(days=30))
    return min(candidates)
