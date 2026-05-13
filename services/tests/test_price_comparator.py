"""Tests for price_comparator.compare."""

from __future__ import annotations

from services.models import SKUMatch, SupplierQuote, SupplierRow
from services.price_comparator import _safe_pct, compare


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _match(sku: str, prices: dict, qty: float = 1.0) -> SKUMatch:
    return SKUMatch(
        canonical_sku=sku,
        description=f"Desc {sku}",
        prices=prices,
        qty=qty,
        matched_skus={s: sku for s in prices},
        match_confidence=1.0,
    )


def _quote(sup_id: str, rows: list) -> SupplierQuote:
    return SupplierQuote(
        supplier_id=sup_id,
        supplier_name=f"Supplier {sup_id}",
        file_path="dummy.xlsx",
        currency="USD",
        price_includes_tax=False,
        rows=rows,
    )


def _row(sku: str, price: float, qty: float = 1.0) -> SupplierRow:
    return SupplierRow(sku=sku, description=None, unit_price=price, qty=qty)


# Two-supplier fixture: baseline A, alternative B
QUOTES = [
    _quote("A", [_row("P1", 10.0, 5), _row("P2", 20.0, 2)]),
    _quote("B", [_row("P1", 8.0, 5), _row("P2", 25.0, 2)]),
]
MATCHES = [
    _match("P1", {"A": 10.0, "B": 8.0}, qty=5.0),
    _match("P2", {"A": 20.0, "B": 25.0}, qty=2.0),
]


# ---------------------------------------------------------------------------
# _safe_pct
# ---------------------------------------------------------------------------


def test_safe_pct_normal():
    assert abs(_safe_pct(10, 100) - 10.0) < 1e-9


def test_safe_pct_zero_baseline():
    assert _safe_pct(5, 0) is None


# ---------------------------------------------------------------------------
# Basic result structure
# ---------------------------------------------------------------------------


def test_compare_returns_correct_suppliers():
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    assert result.baseline_supplier_id == "A"
    assert result.suppliers == ["B"]


def test_compare_three_scenarios():
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    assert len(result.scenarios) == 3
    names = [s.name for s in result.scenarios]
    assert "Current Baseline" in names
    assert "Best Single Supplier" in names
    assert "Best of Breed" in names


def test_compare_sku_rows_count():
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    assert len(result.sku_rows) == 2


# ---------------------------------------------------------------------------
# Baseline scenario
# ---------------------------------------------------------------------------


def test_baseline_total_correct():
    # P1: 10 * 5 = 50, P2: 20 * 2 = 40 → total 90
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    baseline = next(s for s in result.scenarios if s.name == "Current Baseline")
    assert abs(baseline.total_spend - 90.0) < 1e-6
    assert baseline.total_saving == 0.0


# ---------------------------------------------------------------------------
# Saving % sign convention
# ---------------------------------------------------------------------------


def test_cheaper_supplier_negative_saving_pct():
    # P1: B is cheaper (8 vs 10) → saving % should be negative (means cheaper)
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    p1_row = next(r for r in result.sku_rows if r.canonical_sku == "P1")
    pct = p1_row.saving_pcts.get("B")
    assert pct is not None and pct < 0, f"Expected negative saving %, got {pct}"


def test_expensive_supplier_positive_saving_pct():
    # P2: B is more expensive (25 vs 20) → saving % should be positive
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    p2_row = next(r for r in result.sku_rows if r.canonical_sku == "P2")
    pct = p2_row.saving_pcts.get("B")
    assert pct is not None and pct > 0, f"Expected positive saving %, got {pct}"


# ---------------------------------------------------------------------------
# Best of Breed
# ---------------------------------------------------------------------------


def test_best_of_breed_takes_minimum_per_sku():
    # P1 best = 8 (B), P2 best = 20 (A)
    # BoB total = 8*5 + 20*2 = 40 + 40 = 80
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    bob = next(s for s in result.scenarios if s.name == "Best of Breed")
    assert abs(bob.total_spend - 80.0) < 1e-6
    assert bob.total_saving > 0


# ---------------------------------------------------------------------------
# Color hints (lowest / highest supplier)
# ---------------------------------------------------------------------------


def test_lowest_supplier_set_on_sku_row():
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    p1_row = next(r for r in result.sku_rows if r.canonical_sku == "P1")
    assert p1_row.lowest_supplier == "B"
    assert p1_row.highest_supplier == "B"   # only one non-baseline supplier


# ---------------------------------------------------------------------------
# Missing quote (no-quote SKU uses baseline in totals)
# ---------------------------------------------------------------------------


def test_missing_quote_flagged_as_none():
    matches = [
        _match("P1", {"A": 10.0, "B": 8.0}, qty=1.0),
        _match("P2", {"A": 20.0}, qty=1.0),          # B did not quote P2
    ]
    result = compare(QUOTES, matches, baseline_supplier_id="A")
    p2_row = next(r for r in result.sku_rows if r.canonical_sku == "P2")
    assert p2_row.prices.get("B") is None
    assert p2_row.saving_pcts.get("B") is None


# ---------------------------------------------------------------------------
# Supplier summary footer
# ---------------------------------------------------------------------------


def test_supplier_summary_keys():
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    assert "B" in result.supplier_summaries
    summ = result.supplier_summaries["B"]
    assert summ.skus_quoted == 2
    assert summ.skus_missing == 0


def test_supplier_summary_spend():
    # B: P1=8*5=40, P2=25*2=50 → total 90
    result = compare(QUOTES, MATCHES, baseline_supplier_id="A")
    assert abs(result.supplier_summaries["B"].total_spend - 90.0) < 1e-6
