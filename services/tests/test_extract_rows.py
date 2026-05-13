"""Tests for excel_parser.extract_rows."""

from __future__ import annotations

import io

import openpyxl
import pytest

from services.excel_parser import SchemaResult, extract_rows


def _schema(**overrides) -> SchemaResult:
    base = dict(
        sku_col="A",
        description_col="B",
        unit_price_col="C",
        qty_col="D",
        currency="USD",
        price_includes_tax=False,
        header_row=1,
        data_start_row=2,
        confidence=0.95,
        flags=[],
    )
    base.update(overrides)
    return SchemaResult(**base)


def _make_xlsx(rows: list) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_extract_rows_basic():
    xlsx = _make_xlsx([
        ["SKU", "Desc", "Price", "Qty"],
        ["P-001", "Widget", 9.99, 10],
        ["P-002", "Gadget", 4.50, 5],
    ])
    rows = extract_rows(xlsx, _schema())
    assert len(rows) == 2
    assert rows[0]["sku"] == "P-001"
    assert abs(rows[0]["unit_price"] - 9.99) < 1e-9
    assert rows[0]["qty"] == 10.0


def test_extract_rows_skips_blank_sku():
    xlsx = _make_xlsx([
        ["SKU", "Desc", "Price"],
        ["P-001", "Widget", 10.0],
        [None, "Blank SKU", 5.0],
        ["P-003", "Real", 3.0],
    ])
    rows = extract_rows(xlsx, _schema(qty_col=None))
    assert len(rows) == 2


def test_extract_rows_skips_non_numeric_price():
    xlsx = _make_xlsx([
        ["SKU", "Desc", "Price"],
        ["P-001", "Widget", "TBD"],
        ["P-002", "Gadget", 5.0],
    ])
    rows = extract_rows(xlsx, _schema(qty_col=None))
    assert len(rows) == 1
    assert rows[0]["sku"] == "P-002"


def test_extract_rows_raises_when_needs_review():
    schema = _schema(confidence=0.5)
    xlsx = _make_xlsx([["SKU", "Price"], ["A", 1.0]])
    with pytest.raises(ValueError, match="Schema confidence"):
        extract_rows(xlsx, schema)


def test_extract_rows_raises_missing_required_cols():
    schema = _schema(sku_col=None)
    xlsx = _make_xlsx([["SKU", "Price"], ["A", 1.0]])
    with pytest.raises(ValueError):
        extract_rows(xlsx, schema)


def test_extract_rows_optional_cols_none():
    xlsx = _make_xlsx([
        ["SKU", "Price"],
        ["P-001", 10.0],
    ])
    # Two-column sheet: SKU=A, Price=B — no description or qty columns
    schema = _schema(unit_price_col="B", description_col=None, qty_col=None)
    rows = extract_rows(xlsx, schema)
    assert len(rows) == 1
    assert rows[0]["description"] is None
    assert rows[0]["qty"] is None
