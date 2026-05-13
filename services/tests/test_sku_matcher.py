"""Tests for sku_matcher.match_skus."""

from __future__ import annotations

from unittest.mock import MagicMock

from services.models import SupplierQuote, SupplierRow
from services.sku_matcher import _normalize, _pick_canonical, match_skus


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _row(sku: str, price: float, desc: str | None = None, qty: float | None = None) -> SupplierRow:
    return SupplierRow(sku=sku, description=desc, unit_price=price, qty=qty)


def _quote(sup_id: str, rows: list[SupplierRow], name: str = "") -> SupplierQuote:
    return SupplierQuote(
        supplier_id=sup_id,
        supplier_name=name or sup_id,
        file_path="dummy.xlsx",
        currency="USD",
        price_includes_tax=False,
        rows=rows,
    )


def _mock_claude_no_merge() -> MagicMock:
    """Mock client that tells Claude to keep all pairs separate."""
    def _create(**kwargs):
        tool_block = MagicMock()
        tool_block.type = "tool_use"
        tool_block.input = {"groups": []}
        response = MagicMock()
        response.content = [tool_block]
        return response

    client = MagicMock()
    client.messages.create.side_effect = _create
    return client


# ---------------------------------------------------------------------------
# _normalize
# ---------------------------------------------------------------------------


def test_normalize_uppercase():
    assert _normalize("abc-001") == "ABC-001"


def test_normalize_strips_spaces():
    assert _normalize("  ABC 001  ") == "ABC001"


def test_normalize_removes_special_chars():
    assert _normalize("ABC/001.XY") == "ABC001XY"


def test_normalize_collapses_hyphens():
    assert _normalize("ABC--001") == "ABC-001"


# ---------------------------------------------------------------------------
# _pick_canonical
# ---------------------------------------------------------------------------


def test_pick_canonical_shortest():
    assert _pick_canonical(["ABC-001", "ABC001", "abc-001-extra"]) == "ABC001"


# ---------------------------------------------------------------------------
# match_skus — exact match
# ---------------------------------------------------------------------------


def test_exact_match_same_sku():
    quotes = [
        _quote("SUP_A", [_row("ABC-001", 10.0)]),
        _quote("SUP_B", [_row("ABC-001", 9.0)]),
    ]
    result = match_skus(quotes, api_client=_mock_claude_no_merge())
    assert len(result) == 1
    assert result[0].canonical_sku == "ABC-001"
    assert result[0].prices == {"SUP_A": 10.0, "SUP_B": 9.0}


def test_exact_match_case_insensitive():
    quotes = [
        _quote("SUP_A", [_row("abc-001", 10.0)]),
        _quote("SUP_B", [_row("ABC-001", 9.0)]),
    ]
    result = match_skus(quotes, api_client=_mock_claude_no_merge())
    assert len(result) == 1
    assert "SUP_A" in result[0].prices
    assert "SUP_B" in result[0].prices


def test_different_skus_stay_separate():
    quotes = [
        _quote("SUP_A", [_row("ABC-001", 10.0), _row("XYZ-999", 5.0)]),
        _quote("SUP_B", [_row("ABC-001", 9.0)]),
    ]
    result = match_skus(quotes, api_client=_mock_claude_no_merge())
    canonical_skus = {m.canonical_sku for m in result}
    assert len(result) == 2
    assert "XYZ-999" in canonical_skus


def test_sku_only_in_one_supplier():
    quotes = [
        _quote("SUP_A", [_row("ONLY-A", 20.0)]),
        _quote("SUP_B", [_row("ONLY-B", 15.0)]),
    ]
    result = match_skus(quotes, api_client=_mock_claude_no_merge())
    assert len(result) == 2
    for m in result:
        assert len(m.prices) == 1


def test_description_and_qty_propagated():
    quotes = [
        _quote("SUP_A", [_row("P-01", 5.0, desc="Widget", qty=100.0)]),
        _quote("SUP_B", [_row("P-01", 4.5)]),
    ]
    result = match_skus(quotes, api_client=_mock_claude_no_merge())
    assert len(result) == 1
    assert result[0].description == "Widget"
    assert result[0].qty == 100.0


def test_empty_quotes_returns_empty():
    result = match_skus([], api_client=_mock_claude_no_merge())
    assert result == []


def test_fuzzy_auto_merge():
    """SKUs that differ only by a hyphen should auto-merge (score >= 90)."""
    quotes = [
        _quote("SUP_A", [_row("WIDGET001", 10.0)]),
        _quote("SUP_B", [_row("WIDGET-001", 9.0)]),
    ]
    result = match_skus(quotes, api_client=_mock_claude_no_merge())
    assert len(result) == 1
    assert result[0].match_confidence < 1.0  # flagged as fuzzy
