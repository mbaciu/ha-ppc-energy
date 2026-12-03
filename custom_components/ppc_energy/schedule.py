"""When does Home Assistant actually need a fresh portal read (and so, maybe, a login)?

Bills change rarely: once a month a new invoice appears, and an unpaid invoice changes when
it is paid. Between those moments cached data is enough, so a dead portal session is only
worth a "please log in" when one of these reads is due:
  * the expected issue day of the next invoice (latest + typical gap) + 1 day, then every 3 days
    for up to ~12 days while it is late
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
    expected = next_invoice_expected(issued)
    if expected:
        check = expected + timedelta(days=GRACE_DAYS)
        if check > after:
            candidates.append(check)
        elif after < expected + timedelta(days=12):
            # read after the expected day but the invoice is late: look again in 3 days
            candidates.append(after + timedelta(days=3))
    for due in unpaid_due:
        check = due + timedelta(days=GRACE_DAYS)
        if check > after:
            candidates.append(check)
    if not candidates:  # no history: once a month is enough
        candidates.append((last_read or today) + timedelta(days=30))
    return min(candidates)


def next_invoice_expected(issued: list[date]) -> date | None:
    """Expected issue date of the NEXT invoice: latest invoice + the typical gap between the last
    invoices (median of monthly-ish gaps, 20-45 days; 30 if unknown). Robust when the provider
    moves its issue day (e.g. month-end -> the 3rd). Unlike next_read_due this never turns into
    an unpaid invoice's due date."""
    if not issued:
        return None
    recent = sorted(set(issued))[-7:]
    gaps = [(b - a).days for a, b in zip(recent, recent[1:]) if 20 <= (b - a).days <= 45]
    return recent[-1] + timedelta(days=int(median(gaps)) if gaps else 30)
