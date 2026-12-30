"""Unit tests for receipt parsing (no AWS or database needed)."""
from datetime import date
from decimal import Decimal

import pytest

from app import ocr

TODAY = date(2026, 12, 30)


def parse(text):
    return ocr.parse_receipt(text, today=TODAY)


def test_sample_receipt_end_to_end(sample_receipt):
    parsed, text, ms = ocr.process_receipt(sample_receipt)
    assert parsed["amount"] == Decimal("58.30")
    assert parsed["date"] == date(2026, 12, 14)
    assert "MAJU JAYA" in parsed["merchant"]
    assert parsed["category"] == "Groceries"
    assert ms > 0


def test_total_ignores_subtotal_cash_and_change():
    text = "99 SPEEDMART\nSUBTOTAL 20.00\nTOTAL 21.20\nCASH 50.00\nCHANGE 28.80\n"
    assert parse(text)["amount"] == Decimal("21.20")


def test_grand_total_wins_over_plain_total():
    text = "TOTAL ITEMS 3\nTotal 40.00\nService Charge 4.00\nGRAND TOTAL RM 44.00\n"
    assert parse(text)["amount"] == Decimal("44.00")


def test_amount_on_next_line_and_thousands_separator():
    text = "SENHENG ELECTRIC\nNET TOTAL\nRM 1,299.00\n"
    assert parse(text)["amount"] == Decimal("1299.00")


def test_malay_jumlah():
    text = "KEDAI MAKAN ALI\nJumlah RM12.50\nTunai 20.00\nBaki 7.50\n"
    assert parse(text)["amount"] == Decimal("12.50")


def test_fallback_largest_amount_without_total_word():
    text = "MAMAK CORNER\nRoti canai 2.00\nTeh tarik 2.50\n4.50\nCash 10.00\n"
    assert parse(text)["amount"] == Decimal("4.50")


def test_no_amount():
    assert parse("blurry photo\nnothing here")["amount"] is None


@pytest.mark.parametrize("text, expected", [
    ("Date: 14/12/2026", date(2026, 12, 14)),
    ("14-12-26 18:42", date(2026, 12, 14)),
    ("2026-12-03", date(2026, 12, 3)),
    ("05 Dec 2026", date(2026, 12, 5)),
    ("12/25/2025", date(2025, 12, 25)),       # month-first fallback when the first number > 12 is impossible
    ("31/12/2027", None),                     # future dates are rejected
])
def test_dates(text, expected):
    assert ocr.find_date(text, today=TODAY) == expected


def test_merchant_skips_headers_and_numbers():
    lines = ["TAX INVOICE", "Tel: 03-1234 5678", "TEALIVE (SS15) SDN BHD (123456-A)", "Item 1"]
    assert ocr.find_merchant(lines) == "TEALIVE SDN BHD"


def test_category_hints():
    assert ocr.suggest_category("PETRONAS SS15") == "Transport"
    assert ocr.suggest_category("GUARDIAN HEALTH & BEAUTY") == "Health"
    assert ocr.suggest_category("Unknown Shop") is None


def test_rejects_non_images():
    with pytest.raises(ocr.InvalidImage):
        ocr.inspect_image(b"not an image at all")
