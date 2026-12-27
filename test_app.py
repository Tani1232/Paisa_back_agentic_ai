"""Tests for the screen (app.py), run headless with Streamlit's AppTest.

No AI is called: these tests never click "Run agent".
Run:  python -m pytest -q
"""

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import database as db
import followups
import importer
import tools

APP = str(Path(__file__).parent / "app.py")


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = str(tmp_path / "test.db")
    monkeypatch.setenv("DB_PATH", path)
    return path


def labels(elements):
    return [e.value if hasattr(e, "value") else e.label for e in elements]


def test_empty_state_then_import(db_path):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert "No invoices yet" in labels(at.subheader)

    at.button(key="import_first").click().run()
    assert not at.exception
    assert "Imported 6, skipped 0 already loaded." in labels(at.success)
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Outstanding"] == "Rs 7,40,900"


def test_approve_credit_note_and_pay_104(db_path):
    # Prepare invoice 104 as the agent would leave it (drafts pending).
    conn = db.connect(db_path)
    importer.import_csv(conn)
    db.add_message(conn, "104", "in", "10 boxes short")
    tools.run_tool(conn, "104", "2026-12-27", "draft_credit_note_for_shortage",
                   json.dumps({"reason": "slip confirms 10 short"}))
    followups.refresh_status(conn, "104")  # the agent does this at the end of a run

    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert "Invoice 104 · Rathi Retail" in labels(at.subheader)  # opens what needs you

    at.button(key="ok_1").click().run()
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Balance due"] == "Rs 2,37,600"

    at.text_input(key="pay_amount_104").input("1,00,000")
    at.button[[b.label for b in at.button].index("Record payment")].click().run()
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Balance due"] == "Rs 1,37,600"
