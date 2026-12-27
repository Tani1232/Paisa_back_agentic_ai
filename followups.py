"""followups.py: balances, payments, payment promises and missed dates.

All of this is plain code. No AI is needed to notice that a date passed.
"""

import json

import database as db
import money


def invoice_balance(conn, invoice_no):
    """Invoice value minus APPROVED credit notes minus payments received."""
    inv = db.get_invoice(conn, invoice_no)
    if inv is None:
        raise ValueError(f"no invoice {invoice_no}")
    credits = [d["amount_paise"] for d in db.list_drafts(conn, invoice_no, "approved")
               if d["kind"] == "credit_note"]
    paid = [p["amount_paise"] for p in db.list_payments(conn, invoice_no)]
    balance = money.balance_due(inv["amount_paise"], credits, paid)
    return {"total_paise": inv["amount_paise"],
            "credits_paise": sum(credits),
            "paid_paise": sum(paid),
            "balance_paise": balance,
            "state": money.payment_state(balance, sum(paid))}


def open_owner_question(conn, invoice_no):
    """The agent's latest question to the owner, if not answered yet."""
    question = None
    for entry in db.list_log(conn, invoice_no):
        if entry["action"] == "ask_owner":
            details = json.loads(entry["details"] or "{}")
            if "error" not in details:          # a failed call asked nothing
                question = details.get("question", "")
        elif entry["action"] == "owner_note":
            question = None  # the owner replied after the question
    return question


def refresh_status(conn, invoice_no):
    """Work out the invoice status from the facts. One rule set, one place."""
    if invoice_balance(conn, invoice_no)["balance_paise"] <= 0:
        status = "paid"
    elif (db.list_drafts(conn, invoice_no, "pending")
          or open_owner_question(conn, invoice_no) is not None):
        status = "needs_owner"
    elif db.list_promises(conn, invoice_no, "open"):
        status = "promised"
    elif db.list_messages(conn, invoice_no):
        status = "waiting_buyer"
    else:
        status = "open"
    db.set_invoice_status(conn, invoice_no, status)
    return status


def record_payment(conn, invoice_no, amount_rupees, paid_on, note=""):
    """Owner records money received. Partial payments are fine.

    Refuses more than the balance: an overpayment must be checked by a human.
    """
    amount = money.rupees_to_paise(amount_rupees)
    if amount <= 0:
        raise ValueError("payment must be more than Rs 0")
    before = invoice_balance(conn, invoice_no)["balance_paise"]
    if amount > before:
        raise ValueError(f"payment {money.format_rupees(amount)} is more than the "
                         f"balance {money.format_rupees(before)}; please check")

    db.add_payment(conn, invoice_no, amount, paid_on, note)
    after = before - amount
    for p in db.list_promises(conn, invoice_no, "open"):
        # Kept if fully paid, or if this payment covers the promised amount.
        if after == 0 or (p["amount_paise"] and amount >= p["amount_paise"]):
            db.set_promise_status(conn, p["id"], "kept")
    db.log_action(conn, "owner", "record_payment",
                  f"received {money.format_rupees(amount)} on {paid_on}",
                  invoice_no, details=f"balance now {money.format_rupees(after)}")
    refresh_status(conn, invoice_no)
    return after


def check_missed_promises(conn, today):
    """Mark promises whose date has passed as missed and draft a reminder.

    The reminder is written by code (exact amounts) and still waits for
    the owner's approval like every other draft.
    """
    missed = []
    for p in db.list_promises(conn, status="open"):
        if p["promised_date"] >= today:      # 'YYYY-MM-DD' text sorts by date
            continue
        no = p["invoice_no"]
        balance = invoice_balance(conn, no)["balance_paise"]
        if balance <= 0:
            db.set_promise_status(conn, p["id"], "kept")
            continue
        db.set_promise_status(conn, p["id"], "missed")
        inv = db.get_invoice(conn, no)
        text = (f"Dear {inv['buyer_name']}, as per your commitment, payment of "
                f"{money.format_rupees(balance)} against invoice {no} was due on "
                f"{p['promised_date']}. We have not received it yet. Please "
                f"arrange payment or let us know a new date.")
        db.add_draft(conn, no, "message", text,
                     reason=f"payment promised for {p['promised_date']} was missed")
        db.log_action(conn, "system", "promise_missed",
                      f"no full payment by {p['promised_date']}", no,
                      details="reminder drafted for owner approval")
        refresh_status(conn, no)
        missed.append(no)
    return missed
