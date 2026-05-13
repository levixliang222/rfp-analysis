"""
Unit tests for excel_parser.infer_schema.

Uses a mock Anthropic client so no real API calls are made.
"""

from __future__ import annotations

import io
from typing import Any
from unittest.mock import MagicMock, patch

import openpyxl
import pytest

from services.excel_parser import (
    CONFIDENCE_THRESHOLD,
    SchemaResult,
    _cell_text,
    _extract_preview,
    infer_schema,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_xlsx(rows: list[list[Any]]) -> bytes:
    """Create an in-memory .xlsx with the given rows."""
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_mock_client(args: dict[str, Any]) -> MagicMock:
    """Return a mock Anthropic client whose messages.create returns a tool_use block."""
    tool_block = MagicMock()
    tool_block.type = "tool_use"
    tool_block.input = args

    response = MagicMock()
    response.content = [tool_block]

    client = MagicMock()
    client.messages.create.return_value = response
    return client


# ---------------------------------------------------------------------------
# _cell_text
# ---------------------------------------------------------------------------


def test_cell_text_none():
    assert _cell_text(None) == ""


def test_cell_text_strips_control_chars():
    assert "\t" not in _cell_text("hello\tworld")
    assert "\n" not in _cell_text("line1\nline2")


# ---------------------------------------------------------------------------
# _extract_preview
# ---------------------------------------------------------------------------


def test_extract_preview_basic():
    xlsx = _make_xlsx([
        ["SKU", "Description", "Unit Price"],
        ["ABC-001", "Widget A", 9.99],
        ["ABC-002", "Widget B", 14.50],
    ])
    wb = openpyxl.load_workbook(io.BytesIO(xlsx), data_only=True)
    preview = _extract_preview(wb.active)

    assert "ROW" in preview
    assert "SKU" in preview
    assert "ABC-001" in preview
    assert "9.99" in preview


def test_extract_preview_merged_cells():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "Merged Header"
    ws.merge_cells("A1:C1")
    ws.append(["SKU", "Desc", "Price"])
    ws.append(["X1", "Thing", 5.0])

    preview = _extract_preview(ws)
    # The merged value should appear for columns A, B, and C in row 1
    lines = preview.splitlines()
    row1 = lines[1]  # index 0 is the column header line
    assert row1.count("Merged Header") >= 1


def test_extract_preview_empty_sheet():
    wb = openpyxl.Workbook()
    ws = wb.active
    assert "(empty sheet)" in _extract_preview(ws)


def test_extract_preview_caps_at_25_rows():
    rows = [["val"] * 3 for _ in range(40)]
    xlsx = _make_xlsx(rows)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx), data_only=True)
    preview = _extract_preview(wb.active)
    # The preview should have 1 header line + 25 data lines = 26 lines
    assert len(preview.splitlines()) == 26


# ---------------------------------------------------------------------------
# infer_schema
# ---------------------------------------------------------------------------


GOOD_ARGS: dict[str, Any] = {
    "sku_col": "A",
    "description_col": "B",
    "unit_price_col": "C",
    "qty_col": "D",
    "currency": "USD",
    "price_includes_tax": False,
    "header_row": 1,
    "data_start_row": 2,
    "confidence": 0.95,
    "flags": [],
}

LOW_CONFIDENCE_ARGS: dict[str, Any] = {
    **GOOD_ARGS,
    "confidence": 0.70,
    "flags": ["Multiple price columns found", "Currency ambiguous"],
}


def test_infer_schema_returns_schema_result():
    xlsx = _make_xlsx([["SKU", "Desc", "Price", "Qty"], ["A1", "Thing", 10.0, 2]])
    result = infer_schema(xlsx, api_client=_make_mock_client(GOOD_ARGS))
    assert isinstance(result, SchemaResult)
    assert result.sku_col == "A"
    assert result.unit_price_col == "C"
    assert result.currency == "USD"
    assert result.confidence == 0.95
    assert result.needs_review is False


def test_infer_schema_needs_review_when_low_confidence():
    xlsx = _make_xlsx([["SKU", "Desc", "Price", "Qty"], ["A1", "Thing", 10.0, 2]])
    result = infer_schema(xlsx, api_client=_make_mock_client(LOW_CONFIDENCE_ARGS))
    assert result.needs_review is True
    assert result.confidence < CONFIDENCE_THRESHOLD
    assert len(result.flags) == 2


def test_infer_schema_from_path(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["SKU", "Desc", "Price"])
    ws.append(["X1", "Thing", 5.0])
    p = tmp_path / "quote.xlsx"
    wb.save(str(p))

    result = infer_schema(p, api_client=_make_mock_client(GOOD_ARGS))
    assert result.sku_col == "A"


def test_infer_schema_null_columns_allowed():
    args = {**GOOD_ARGS, "qty_col": None, "price_includes_tax": None, "confidence": 0.88}
    xlsx = _make_xlsx([["SKU", "Desc", "Price"], ["A1", "Thing", 5.0]])
    result = infer_schema(xlsx, api_client=_make_mock_client(args))
    assert result.qty_col is None
    assert result.price_includes_tax is None


def test_infer_schema_raises_on_missing_tool_block():
    response = MagicMock()
    response.content = []  # no tool_use block
    client = MagicMock()
    client.messages.create.return_value = response

    xlsx = _make_xlsx([["SKU", "Price"], ["A1", 5.0]])
    with pytest.raises(ValueError, match="tool_use block"):
        infer_schema(xlsx, api_client=client)


def test_confidence_threshold_boundary():
    # Exactly at the threshold should NOT require review
    args = {**GOOD_ARGS, "confidence": CONFIDENCE_THRESHOLD}
    xlsx = _make_xlsx([["SKU"], ["A1"]])
    result = infer_schema(xlsx, api_client=_make_mock_client(args))
    assert result.needs_review is False
