"""approvals.py: the owner's decisions. The ONLY place a draft can be sent.

"Sending" is simulated in v1: an approved draft is copied into the
inbox as an outgoing message. Real email/WhatsApp comes later.
"""

import json

import database as db
import followups
import money


def approve(conn, draft_id):
    """Owner approves a pending draft: re-check it, apply it, 'send' it."""
    draft = db.get_draft(conn, draft_id)
    if draft is None:
        raise ValueError(f"no draft {draft_id}")
    if draft["status"] != "pending":
        raise ValueError(f"draft {draft_id} is already {draft['status']}")
    no = draft["invoice_no"]
    inv = db.get_invoice(conn, no)

    if draft["kind"] == "credit_note":
        # Re-check with fresh data: the numbers may have changed since drafting.
        slip = inv["delivery_slip_qty"]
        expected = (money.shortage_credit(inv["quantity"], slip, inv["unit_price_paise"])
                    if slip is not None and slip < inv["quantity"] else None)
        if draft["amount_paise"] != expected:
            raise ValueError("credit note no longer matches the delivery slip")
        if draft["amount_paise"] > followups.invoice_balance(conn, no)["balance_paise"]:
            raise ValueError("credit note is more than the balance due")
    elif draft["kind"] == "corrected_invoice":
        change = json.loads(draft["payload"])
        db.update_invoice_field(conn, no, change["field"], change["new_value"])

    db.set_draft_status(conn, draft_id, "approved", sent=True)
    db.add_message(conn, no, "out", draft["body"])  # simulated send
    db.log_action(conn, "owner", "approve", f"approved {draft['kind']} #{draft_id}", no)
    return followups.refresh_status(conn, no)


def reject(conn, draft_id, why="rejected by owner"):
    draft = db.get_draft(conn, draft_id)
    if draft is None or draft["status"] != "pending":
        raise ValueError(f"draft {draft_id} is not pending")
    db.set_draft_status(conn, draft_id, "rejected")
    db.log_action(conn, "owner", "reject", why, draft["invoice_no"],
                  details=f"{draft['kind']} #{draft_id}")
    return followups.refresh_status(conn, draft["invoice_no"])


def add_owner_note(conn, invoice_no, text):
    """Owner answers the agent's question or adds context for the next run."""
    if not text.strip():
        raise ValueError("note is empty")
    db.log_action(conn, "owner", "owner_note", text.strip(), invoice_no)
    return followups.refresh_status(conn, invoice_no)
