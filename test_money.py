"""Tests for money.py.  Run:  python -m pytest -q"""

import pytest

import money


def test_rupees_to_paise_exact():
    assert money.rupees_to_paise("240.00") == 24000
    assert money.rupees_to_paise("240") == 24000
    assert money.rupees_to_paise("95.75") == 9575
    assert money.rupees_to_paise("0.5") == 50
    assert money.rupees_to_paise("2,40,000") == 24000000


@pytest.mark.parametrize("bad", ["12.345", "-5", "abc", "", "1,0,0"])
def test_rupees_to_paise_rejects_bad_text(bad):
    with pytest.raises(ValueError):
        money.rupees_to_paise(bad)


def test_rupees_to_paise_refuses_float():
    with pytest.raises(TypeError):
        money.rupees_to_paise(240.5)


def test_invoice_104_numbers():
    price = money.rupees_to_paise("240.00")
    total = money.line_total(1000, price)
    credit = money.shortage_credit(1000, 990, price)
    assert total == 24000000                       # Rs 2,40,000
    assert credit == 240000                        # Rs 2,400
    assert money.balance_due(total, [credit]) == 23760000   # Rs 2,37,600


def test_shortage_rules():
    assert money.shortage_credit(1000, 1000, 24000) == 0
    with pytest.raises(ValueError):
        money.shortage_credit(1000, 1005, 24000)   # more received than billed
    with pytest.raises(TypeError):
        money.shortage_credit(1000, 990.0, 24000)  # floats not allowed


def test_partial_payments_and_state():
    after_credit = 23760000
    assert money.payment_state(after_credit, 0) == "unpaid"
    left = money.balance_due(24000000, [240000], [10000000])
    assert left == 13760000                        # Rs 1,37,600 still due
    assert money.payment_state(left, 10000000) == "partly_paid"
    assert money.balance_due(24000000, [240000], [10000000, 13760000]) == 0
    assert money.payment_state(0, 23760000) == "paid"
    assert money.payment_state(-100, 100) == "overpaid"


def test_format_rupees_indian_style():
    assert money.format_rupees(24000000) == "Rs 2,40,000"
    assert money.format_rupees(23760000) == "Rs 2,37,600"
    assert money.format_rupees(240000) == "Rs 2,400"
    assert money.format_rupees(9575) == "Rs 95.75"
    assert money.format_rupees(1234567890) == "Rs 1,23,45,678.90"
    assert money.format_rupees(0) == "Rs 0"


def test_days_overdue():
    assert money.days_overdue("2026-11-17", "2026-12-27") == 40   # invoice 104
    assert money.days_overdue("2027-01-10", "2026-12-27") == 0    # not yet due


def test_gstin_check():
    assert money.gstin_is_valid("27AAKFR9876D1ZL")       # invoice 104
    assert not money.gstin_is_valid("07AAGCP2468E1ZK")   # invoice 105 typo
    assert money.gstin_is_valid("07AAGCP2468E1ZF")       # 105 corrected
    assert not money.gstin_is_valid("27AAKFR9876D1Z")    # too short
