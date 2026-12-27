"""database.py: where PaisaBack keeps everything (SQLite).

Every other file reads and writes through these small functions,
so the SQL lives in one place.

Money rule: every *_paise column is a whole number (INTEGER).
Rs 2,40,000 is stored as 24000000 paise. No decimals, ever.
"""

import os
import sqlite3
from datetime import datetime

from dotenv import load_dotenv

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
    invoice_no        TEXT PRIMARY KEY,
    invoice_date      TEXT NOT NULL,          -- 'YYYY-MM-DD'
    due_date          TEXT NOT NULL,
    buyer_name        TEXT NOT NULL,
    buyer_gstin       TEXT NOT NULL,
    po_number         TEXT NOT NULL,          -- PO printed on our invoice
    buyer_po_number   TEXT NOT NULL,          -- PO on the buyer's order
    item              TEXT NOT NULL,
    quantity          INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_paise  INTEGER NOT NULL CHECK (unit_price_paise > 0),
    amount_paise      INTEGER NOT NULL CHECK (amount_paise > 0),
    delivery_slip_qty INTEGER,                -- NULL means: no slip on file
    status            TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'needs_owner', 'waiting_buyer',
                          'promised', 'paid'))
);

-- The simulated inbox: buyer replies (in) and approved messages (out).
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no TEXT NOT NULL REFERENCES invoices(invoice_no),
    direction  TEXT NOT NULL CHECK (direction IN ('in', 'out')),
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Anything the agent writes is a DRAFT until the owner decides.
CREATE TABLE IF NOT EXISTS drafts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no   TEXT NOT NULL REFERENCES invoices(invoice_no),
    kind         TEXT NOT NULL
        CHECK (kind IN ('message', 'credit_note', 'corrected_invoice')),
    body         TEXT NOT NULL,
    payload      TEXT NOT NULL DEFAULT '{}',   -- extra details as JSON
    amount_paise INTEGER CHECK (amount_paise IS NULL OR amount_paise > 0),
    reason       TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at   TEXT NOT NULL,
    decided_at   TEXT,
    sent_at      TEXT,
    -- Safety lock: the database itself refuses a "sent" draft
    -- that the owner has not approved.
    CHECK (sent_at IS NULL OR status = 'approved')
);

-- Money received. Several rows per invoice = partial payments.
CREATE TABLE IF NOT EXISTS payments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no   TEXT NOT NULL REFERENCES invoices(invoice_no),
    amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
    paid_on      TEXT NOT NULL,
    note         TEXT NOT NULL DEFAULT ''
);

-- "We will pay on 5 Jan": a promise we can check later.
CREATE TABLE IF NOT EXISTS promises (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no    TEXT NOT NULL REFERENCES invoices(invoice_no),
    promised_date TEXT NOT NULL,
    amount_paise  INTEGER CHECK (amount_paise IS NULL OR amount_paise > 0),
    status        TEXT NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'kept', 'missed')),
    created_at    TEXT NOT NULL
);

-- Every agent action, with the reason it gave.
CREATE TABLE IF NOT EXISTS action_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_no TEXT,
    actor      TEXT NOT NULL,      -- 'agent', 'owner' or 'system'
    action     TEXT NOT NULL,
    reason     TEXT NOT NULL,
    details    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def _now():
    return datetime.now().isoformat(timespec="seconds")


def connect(db_path=None):
    """Open the database (creating tables if needed).

    Pass ":memory:" in tests for a throwaway database.
    """
    if db_path is None:
        load_dotenv()
        db_path = os.getenv("DB_PATH", "data/paisaback.db")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row            # rows behave like dicts
    conn.execute("PRAGMA foreign_keys = ON")  # enforce REFERENCES
    conn.executescript(SCHEMA)
    return conn


def _rows(cursor):
    return [dict(r) for r in cursor.fetchall()]


# ---------- invoices ----------

def save_invoice(conn, inv):
    """Insert one new invoice. `inv` is a dict of column values.

    Fails if the invoice number already exists (we never overwrite work).
    """
    cols = ", ".join(inv)
    marks = ", ".join("?" for _ in inv)
    conn.execute(f"INSERT INTO invoices ({cols}) VALUES ({marks})",
                 list(inv.values()))
    conn.commit()


# Only these invoice fields may be changed after import (by approved fixes).
EDITABLE_FIELDS = {"po_number", "buyer_gstin"}


def update_invoice_field(conn, invoice_no, field, value):
    if field not in EDITABLE_FIELDS:
        raise ValueError(f"field {field!r} cannot be changed")
    conn.execute(f"UPDATE invoices SET {field} = ? WHERE invoice_no = ?",
                 (value, invoice_no))
    conn.commit()


def get_invoice(conn, invoice_no):
    row = conn.execute("SELECT * FROM invoices WHERE invoice_no = ?",
                       (invoice_no,)).fetchone()
    return dict(row) if row else None


def list_invoices(conn):
    return _rows(conn.execute("SELECT * FROM invoices ORDER BY invoice_no"))


def set_invoice_status(conn, invoice_no, status):
    conn.execute("UPDATE invoices SET status = ? WHERE invoice_no = ?",
                 (status, invoice_no))
    conn.commit()


# ---------- messages (simulated inbox) ----------

def add_message(conn, invoice_no, direction, body):
    conn.execute("INSERT INTO messages (invoice_no, direction, body, created_at)"
                 " VALUES (?, ?, ?, ?)", (invoice_no, direction, body, _now()))
    conn.commit()


def list_messages(conn, invoice_no):
    return _rows(conn.execute(
        "SELECT * FROM messages WHERE invoice_no = ? ORDER BY id", (invoice_no,)))


# ---------- drafts ----------

def add_draft(conn, invoice_no, kind, body, reason, amount_paise=None,
              payload="{}"):
    """Save a draft as 'pending'. Returns the new draft id."""
    cur = conn.execute(
        "INSERT INTO drafts (invoice_no, kind, body, payload, amount_paise,"
        " reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (invoice_no, kind, body, payload, amount_paise, reason, _now()))
    conn.commit()
    return cur.lastrowid


def get_draft(conn, draft_id):
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    return dict(row) if row else None


def list_drafts(conn, invoice_no=None, status=None):
    sql, args = "SELECT * FROM drafts WHERE 1=1", []
    if invoice_no is not None:
        sql, args = sql + " AND invoice_no = ?", args + [invoice_no]
    if status is not None:
        sql, args = sql + " AND status = ?", args + [status]
    return _rows(conn.execute(sql + " ORDER BY id", args))


def set_draft_status(conn, draft_id, status, sent=False):
    """Record the owner's decision. Only approvals.py should call this."""
    conn.execute("UPDATE drafts SET status = ?, decided_at = ?, sent_at = ?"
                 " WHERE id = ?",
                 (status, _now(), _now() if sent else None, draft_id))
    conn.commit()


# ---------- payments ----------

def add_payment(conn, invoice_no, amount_paise, paid_on, note=""):
    conn.execute("INSERT INTO payments (invoice_no, amount_paise, paid_on, note)"
                 " VALUES (?, ?, ?, ?)", (invoice_no, amount_paise, paid_on, note))
    conn.commit()


def list_payments(conn, invoice_no):
    return _rows(conn.execute(
        "SELECT * FROM payments WHERE invoice_no = ? ORDER BY id", (invoice_no,)))


# ---------- promises ----------

def add_promise(conn, invoice_no, promised_date, amount_paise=None):
    cur = conn.execute(
        "INSERT INTO promises (invoice_no, promised_date, amount_paise, created_at)"
        " VALUES (?, ?, ?, ?)", (invoice_no, promised_date, amount_paise, _now()))
    conn.commit()
    return cur.lastrowid


def list_promises(conn, invoice_no=None, status=None):
    sql, args = "SELECT * FROM promises WHERE 1=1", []
    if invoice_no is not None:
        sql, args = sql + " AND invoice_no = ?", args + [invoice_no]
    if status is not None:
        sql, args = sql + " AND status = ?", args + [status]
    return _rows(conn.execute(sql + " ORDER BY id", args))


def set_promise_status(conn, promise_id, status):
    conn.execute("UPDATE promises SET status = ? WHERE id = ?", (status, promise_id))
    conn.commit()


# ---------- action log ----------

def log_action(conn, actor, action, reason, invoice_no=None, details=""):
    conn.execute("INSERT INTO action_log (invoice_no, actor, action, reason,"
                 " details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                 (invoice_no, actor, action, reason, details, _now()))
    conn.commit()


def list_log(conn, invoice_no=None):
    if invoice_no is None:
        return _rows(conn.execute("SELECT * FROM action_log ORDER BY id"))
    return _rows(conn.execute(
        "SELECT * FROM action_log WHERE invoice_no = ? ORDER BY id", (invoice_no,)))
