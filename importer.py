"""importer.py: loads invoices from a CSV file into the database.

Each row is checked before saving. A row with a problem is NOT saved;
it is reported so the owner can fix the CSV. We never guess a value.

Run it:  python importer.py
"""

import sqlite3
import csv
from datetime import date
from pathlib import Path

import database as db
from money import line_total, rupees_to_paise

DEFAULT_CSV = Path(__file__).parent / "data" / "invoices.csv"

TEXT_COLUMNS = ["invoice_no", "invoice_date", "due_date", "buyer_name",
                "buyer_gstin", "po_number", "buyer_po_number", "item"]


def row_to_invoice(row):
    """Turn one CSV row (all text) into a checked invoice dict."""
    missing = [c for c in TEXT_COLUMNS + ["quantity", "unit_price_rupees",
               "amount_rupees"] if not (row.get(c) or "").strip()]
    if missing:
        raise ValueError(f"missing value(s): {', '.join(missing)}")

    inv = {c: row[c].strip() for c in TEXT_COLUMNS}
    inv["buyer_gstin"] = inv["buyer_gstin"].upper()
    for col in ("invoice_date", "due_date"):
        date.fromisoformat(inv[col])  # raises ValueError if not YYYY-MM-DD

    quantity = int(row["quantity"].strip())
    if quantity <= 0:
        raise ValueError("quantity must be more than 0")
    price = rupees_to_paise(row["unit_price_rupees"])
    amount = rupees_to_paise(row["amount_rupees"])

    # Cross-check: the CSV total must equal quantity x price, to the paisa.
    if line_total(quantity, price) != amount:
        raise ValueError(f"amount {row['amount_rupees']} does not equal "
                         f"{quantity} x {row['unit_price_rupees']}")

    slip = (row.get("delivery_slip_qty") or "").strip()
    inv.update(quantity=quantity, unit_price_paise=price, amount_paise=amount,
               delivery_slip_qty=int(slip) if slip else None)  # blank = no slip
    return inv


def import_csv(conn, path=DEFAULT_CSV):
    """Load every good row. Returns what happened, for the screen."""
    result = {"imported": [], "skipped": [], "problems": []}
    with open(path, newline="", encoding="utf-8-sig") as f:
        # start=2 because line 1 of the file is the header
        for line_no, row in enumerate(csv.DictReader(f), start=2):
            try:
                inv = row_to_invoice(row)
            except (ValueError, TypeError) as e:
                result["problems"].append(f"line {line_no}: {e}")
                continue
            no = inv["invoice_no"]
            if db.get_invoice(conn, no):
                result["skipped"].append(no)  # already loaded: keep its history
                continue
            try:
                db.save_invoice(conn, inv)
            except sqlite3.IntegrityError as e:
                result["problems"].append(f"line {line_no}: {e}")
                continue
            db.log_action(conn, "system", "import", f"loaded from {Path(path).name}",
                          invoice_no=no)
            result["imported"].append(no)
    return result


if __name__ == "__main__":
    print(import_csv(db.connect()))
