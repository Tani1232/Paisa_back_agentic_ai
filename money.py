"""money.py: every calculation in PaisaBack, done by plain Python.

The AI never does maths. It asks a tool, the tool calls these functions.
All money is whole paise (int). Rs 240.00 -> 24000.
v1 rule: prices are GST-inclusive, so no tax is added or split here.
"""

import re
from datetime import date

# "240", "240.5", "240.00", "2,40,000.00" (commas allowed, max 2 decimals)
_RUPEES = re.compile(r"^\d{1,3}(,\d{2,3})*(\.\d{1,2})?$|^\d+(\.\d{1,2})?$")


def rupees_to_paise(text):
    """Turn rupee text like "240.00" into paise (24000), exactly.

    We read the digits as text instead of using float, because floats
    are slightly inexact (0.1 + 0.2 is 0.30000000000000004).
    """
    if isinstance(text, float):
        raise TypeError("pass rupees as text, not float, to avoid rounding errors")
    s = str(text).strip()
    if not _RUPEES.match(s):
        raise ValueError(f"not a valid rupee amount: {text!r}")
    s = s.replace(",", "")
    whole, _, fraction = s.partition(".")
    return int(whole) * 100 + int(fraction.ljust(2, "0") or 0)


def format_rupees(paise):
    """24000000 -> "Rs 2,40,000"; 9575 -> "Rs 95.75" (Indian grouping)."""
    sign = "-" if paise < 0 else ""
    rupees, p = divmod(abs(paise), 100)
    digits = str(rupees)
    if len(digits) > 3:  # last 3 digits, then groups of 2
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        digits = ",".join([head] + groups + [tail])
    return f"{sign}Rs {digits}" + (f".{p:02d}" if p else "")


def line_total(quantity, unit_price_paise):
    """1000 boxes x 24000 paise = 24000000 paise."""
    _check_whole(quantity, unit_price_paise)
    return quantity * unit_price_paise


def shortage_credit(billed_qty, received_qty, unit_price_paise):
    """Credit for goods billed but not received.

    Invoice 104: (1000 - 990) x 24000 = 240000 paise = Rs 2,400.
    """
    _check_whole(billed_qty, received_qty, unit_price_paise)
    if received_qty < 0 or received_qty > billed_qty:
        raise ValueError("received quantity must be between 0 and billed quantity")
    return (billed_qty - received_qty) * unit_price_paise


def balance_due(amount_paise, credit_notes_paise=(), payments_paise=()):
    """What the buyer still owes = invoice - approved credits - payments.

    Can go below 0 if the buyer overpaid; callers must handle that.
    """
    _check_whole(amount_paise, *credit_notes_paise, *payments_paise)
    return amount_paise - sum(credit_notes_paise) - sum(payments_paise)


def payment_state(balance_paise, paid_paise):
    """Label for the screen: unpaid, partly_paid, paid or overpaid."""
    if balance_paise < 0:
        return "overpaid"
    if balance_paise == 0:
        return "paid"
    return "partly_paid" if paid_paise > 0 else "unpaid"


def days_overdue(due_date, today):
    """Whole days past due (0 if not yet due). Dates as 'YYYY-MM-DD'.

    `today` is passed in (not read from the clock) so tests always agree.
    """
    late = (date.fromisoformat(today) - date.fromisoformat(due_date)).days
    return max(late, 0)


# ---- GSTIN check (a calculation, so it lives here too) ----
_GST_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_SHAPE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def gstin_is_valid(gstin):
    """Check a GSTIN's shape and its last (check) character.

    "27AAKFR9876D1ZL" -> True. One wrong character usually -> False.
    """
    g = str(gstin).strip().upper()
    if not _GSTIN_SHAPE.match(g):
        return False
    total = 0
    for i, ch in enumerate(g[:14]):
        value = _GST_CHARS.index(ch) * (2 if i % 2 else 1)
        total += value // 36 + value % 36
    return g[14] == _GST_CHARS[(36 - total % 36) % 36]


def _check_whole(*values):
    """Refuse anything that is not a whole number (e.g. 240.5 paise)."""
    for v in values:
        if not isinstance(v, int) or isinstance(v, bool):
            raise TypeError(f"expected whole number, got {v!r}")
