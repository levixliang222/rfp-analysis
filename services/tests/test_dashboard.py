"""Tests for dashboard.render_html and dashboard.render_excel."""

from __future__ import annotations

import io

import openpyxl

from services.dashboard import render_excel, render_html
from services.models import (
    ComparisonResult,
    ScenarioCard,
    SKURow,
    SupplierSummary,
)


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------


def _make_result() -> ComparisonResult:
    scenarios = [
        ScenarioCard(
            name="Current Baseline",
            description="Baseline supplier",
            total_spend=90.0,
            total_saving=0.0,
            saving_pct=0.0,
            supplier_id="A",
        ),
        ScenarioCard(
            name="Best Single Supplier",
            description="Switch to B",
            total_spend=78.0,
            total_saving=12.0,
            saving_pct=-13.33,
            supplier_id="B",
        ),
        ScenarioCard(
            name="Best of Breed",
            description="Mix",
            total_spend=75.0,
            total_saving=15.0,
            saving_pct=-16.67,
            supplier_id=None,
        ),
    ]
    sku_rows = [
        SKURow(
            canonical_sku="P-001",
            description="Widget A",
            baseline_price=10.0,
            qty=5.0,
            prices={"A": 10.0, "B": 8.0},
            saving_pcts={"B": -20.0},
            saving_dollars={"B": 10.0},
            lowest_supplier="B",
            highest_supplier="B",
        ),
        SKURow(
            canonical_sku="P-002",
            description="Widget B",
            baseline_price=20.0,
            qty=2.0,
            prices={"A": 20.0, "B": None},
            saving_pcts={"B": None},
            saving_dollars={"B": None},
            lowest_supplier=None,
            highest_supplier=None,
        ),
    ]
    summaries = {
        "B": SupplierSummary(
            supplier_id="B",
            supplier_name="Supplier B",
            total_spend=78.0,
            total_saving=10.0,
            saving_pct=-11.11,
            skus_quoted=1,
            skus_missing=1,
        )
    }
    return ComparisonResult(
        user_id="user1",
        job_id="job123",
        baseline_supplier_id="A",
        suppliers=["B"],
        supplier_names={"A": "Supplier A", "B": "Supplier B"},
        scenarios=scenarios,
        sku_rows=sku_rows,
        supplier_summaries=summaries,
        currency="USD",
    )


# ---------------------------------------------------------------------------
# HTML tests
# ---------------------------------------------------------------------------


def test_render_html_returns_string():
    html = render_html(_make_result())
    assert isinstance(html, str)


def test_render_html_contains_scenario_names():
    html = render_html(_make_result())
    assert "Current Baseline" in html
    assert "Best Single Supplier" in html
    assert "Best of Breed" in html


def test_render_html_contains_sku_codes():
    html = render_html(_make_result())
    assert "P-001" in html
    assert "P-002" in html


def test_render_html_contains_supplier_names():
    html = render_html(_make_result())
    assert "Supplier A" in html
    assert "Supplier B" in html


def test_render_html_no_quote_shown():
    html = render_html(_make_result())
    assert "No quote" in html


def test_render_html_has_download_link():
    html = render_html(_make_result())
    assert "comparison_job123.xlsx" in html


def test_render_html_well_formed():
    html = render_html(_make_result())
    assert html.startswith("<!DOCTYPE html>")
    assert "</html>" in html


# ---------------------------------------------------------------------------
# Excel tests
# ---------------------------------------------------------------------------


def test_render_excel_returns_bytes():
    xlsx_bytes = render_excel(_make_result())
    assert isinstance(xlsx_bytes, bytes)
    assert len(xlsx_bytes) > 0


def test_render_excel_valid_workbook():
    xlsx_bytes = render_excel(_make_result())
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    assert "Comparison" in wb.sheetnames


def test_render_excel_contains_sku_data():
    xlsx_bytes = render_excel(_make_result())
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb["Comparison"]
    all_values = [ws.cell(r, c).value for r in range(1, ws.max_row + 1) for c in range(1, ws.max_column + 1)]
    assert "P-001" in all_values
    assert "P-002" in all_values


def test_render_excel_scenario_block_present():
    xlsx_bytes = render_excel(_make_result())
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb["Comparison"]
    all_values = [ws.cell(r, c).value for r in range(1, ws.max_row + 1) for c in range(1, ws.max_column + 1)]
    assert "Current Baseline" in all_values
    assert "Best of Breed" in all_values


def test_render_convenience_wrapper():
    from services.dashboard import render
    html, xlsx = render(_make_result())
    assert isinstance(html, str)
    assert isinstance(xlsx, bytes)
