"""
dashboard.py — Renders a ComparisonResult as an interactive HTML page
               and a downloadable Excel workbook.

Color convention (matches brief):
  green  (#16a34a) — lowest price for this SKU among all quoted suppliers
  amber  (#d97706) — mid price
  red    (#dc2626) — highest price
  gray   (#9ca3af) — no quote
"""

from __future__ import annotations

import io
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from services.models import ComparisonResult, SKURow


# ---------------------------------------------------------------------------
# Color constants
# ---------------------------------------------------------------------------

_GREEN = "#16a34a"
_AMBER = "#d97706"
_RED = "#dc2626"
_GRAY = "#9ca3af"
_LIGHT_GREEN = "#dcfce7"
_LIGHT_AMBER = "#fef9c3"
_LIGHT_RED = "#fee2e2"
_LIGHT_GRAY = "#f3f4f6"

# openpyxl fill colours (ARGB hex, no leading #)
_XL_GREEN = PatternFill("solid", fgColor="DCFCE7")
_XL_AMBER = PatternFill("solid", fgColor="FEF9C3")
_XL_RED = PatternFill("solid", fgColor="FEE2E2")
_XL_GRAY = PatternFill("solid", fgColor="F3F4F6")
_XL_HEADER = PatternFill("solid", fgColor="1E3A5F")
_XL_SCENARIO_BG = PatternFill("solid", fgColor="EFF6FF")


def _row_color(row: SKURow, sup_id: str) -> tuple[str, str]:
    """Return (bg_hex, text_hex) for a supplier cell in a SKU row."""
    if row.prices.get(sup_id) is None:
        return _LIGHT_GRAY, _GRAY

    if row.lowest_supplier == row.highest_supplier:
        # Only one supplier quoted — no ranking possible
        return _LIGHT_GREEN, _GREEN

    if sup_id == row.lowest_supplier:
        return _LIGHT_GREEN, _GREEN
    if sup_id == row.highest_supplier:
        return _LIGHT_RED, _RED
    return _LIGHT_AMBER, _AMBER


def _xl_fill(row: SKURow, sup_id: str) -> PatternFill:
    """Return the openpyxl PatternFill for a supplier cell."""
    if row.prices.get(sup_id) is None:
        return _XL_GRAY
    if row.lowest_supplier == row.highest_supplier:
        return _XL_GREEN
    if sup_id == row.lowest_supplier:
        return _XL_GREEN
    if sup_id == row.highest_supplier:
        return _XL_RED
    return _XL_AMBER


def _fmt_money(value: float | None, currency: str) -> str:
    if value is None:
        return "—"
    return f"{currency} {value:,.2f}"


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "—"
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.1f}%"


# ---------------------------------------------------------------------------
# HTML renderer
# ---------------------------------------------------------------------------

_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: system-ui, sans-serif; background: #f8fafc; color: #1e293b; }
.wrap { max-width: 1400px; margin: 0 auto; padding: 24px; }
h1 { font-size: 1.5rem; font-weight: 700; margin-bottom: 4px; }
.subtitle { color: #64748b; font-size: 0.875rem; margin-bottom: 24px; }

/* Scenario cards */
.cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 32px; }
.card { background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 20px; }
.card-name { font-size: 0.75rem; font-weight: 600; text-transform: uppercase;
             letter-spacing: .05em; color: #64748b; margin-bottom: 4px; }
.card-desc { font-size: 0.8rem; color: #94a3b8; margin-bottom: 12px; }
.card-spend { font-size: 1.75rem; font-weight: 700; }
.card-saving { font-size: 0.875rem; margin-top: 4px; }
.saving-good { color: #16a34a; }
.saving-neutral { color: #64748b; }

/* Table */
.tbl-wrap { overflow-x: auto; background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; }
table { width: 100%; border-collapse: collapse; font-size: 0.8rem; }
thead th { background: #1e3a5f; color: #fff; padding: 10px 12px;
           text-align: left; white-space: nowrap; }
thead th.num { text-align: right; }
tbody tr:nth-child(even) { background: #f8fafc; }
tbody td { padding: 8px 12px; border-bottom: 1px solid #f1f5f9; }
tbody td.num { text-align: right; }

.cell-green { background: #dcfce7; color: #16a34a; font-weight: 600; }
.cell-amber { background: #fef9c3; color: #d97706; font-weight: 600; }
.cell-red   { background: #fee2e2; color: #dc2626; font-weight: 600; }
.cell-gray  { background: #f3f4f6; color: #9ca3af; }

.pct { display: block; font-size: 0.7rem; }

/* Footer row */
tfoot td { background: #1e3a5f; color: #fff; font-weight: 700; padding: 10px 12px; }
tfoot td.num { text-align: right; }
tfoot .saving-line { display: block; font-size: 0.75rem; color: #93c5fd; }

.dl-btn { display: inline-block; margin-top: 20px; padding: 10px 20px;
          background: #1e3a5f; color: #fff; border-radius: 8px;
          text-decoration: none; font-size: 0.875rem; font-weight: 600; }
"""


def _scenario_card_html(card, currency: str) -> str:
    saving_cls = "saving-good" if card.total_saving > 0 else "saving-neutral"
    saving_txt = (
        f"-{_fmt_money(card.total_saving, currency)} ({_fmt_pct(-card.saving_pct)})"
        if card.total_saving > 0
        else "Current baseline"
    )
    return f"""
    <div class="card">
      <div class="card-name">{card.name}</div>
      <div class="card-desc">{card.description}</div>
      <div class="card-spend">{_fmt_money(card.total_spend, currency)}</div>
      <div class="card-saving {saving_cls}">{saving_txt}</div>
    </div>"""


def _sku_cell_html(row: SKURow, sup_id: str, currency: str) -> str:
    price = row.prices.get(sup_id)
    pct = row.saving_pcts.get(sup_id)
    bg, fg = _row_color(row, sup_id)

    if price is None:
        return f'<td class="num cell-gray">No quote</td>'

    pct_str = _fmt_pct(pct) if pct is not None else ""
    return (
        f'<td class="num" style="background:{bg};color:{fg}">'
        f'{_fmt_money(price, currency)}'
        f'<span class="pct">{pct_str}</span>'
        f"</td>"
    )


def render_html(result: ComparisonResult) -> str:
    """Return a self-contained HTML string for the comparison dashboard."""
    cur = result.currency
    non_bl = result.suppliers  # non-baseline supplier IDs in order
    names = result.supplier_names

    # Scenario cards
    cards_html = "".join(_scenario_card_html(c, cur) for c in result.scenarios)

    # Table header
    sup_headers = "".join(
        f'<th class="num">{names.get(s, s)}</th>' for s in non_bl
    )
    thead = (
        f"<thead><tr>"
        f"<th>SKU</th><th>Description</th>"
        f'<th class="num">Baseline ({names.get(result.baseline_supplier_id, result.baseline_supplier_id)})</th>'
        f'<th class="num">Qty</th>'
        f"{sup_headers}"
        f"</tr></thead>"
    )

    # Table body
    tbody_rows = []
    for row in result.sku_rows:
        sup_cells = "".join(_sku_cell_html(row, s, cur) for s in non_bl)
        tbody_rows.append(
            f"<tr>"
            f"<td><strong>{row.canonical_sku}</strong></td>"
            f"<td>{row.description or ''}</td>"
            f'<td class="num">{_fmt_money(row.baseline_price, cur)}</td>'
            f'<td class="num">{row.qty if row.qty is not None else "—"}</td>'
            f"{sup_cells}"
            f"</tr>"
        )
    tbody = "<tbody>" + "".join(tbody_rows) + "</tbody>"

    # Footer
    footer_cells = []
    for sup_id in non_bl:
        summ = result.supplier_summaries.get(sup_id)
        if summ:
            footer_cells.append(
                f'<td class="num">'
                f"{_fmt_money(summ.total_spend, cur)}"
                f'<span class="saving-line">Save {_fmt_money(summ.total_saving, cur)}'
                f" ({_fmt_pct(-summ.saving_pct)})</span>"
                f"</td>"
            )
        else:
            footer_cells.append('<td class="num">—</td>')

    tfoot = (
        "<tfoot><tr>"
        "<td colspan='2'>Total</td>"
        f'<td class="num">{_fmt_money(result.scenarios[0].total_spend, cur)}</td>'
        '<td class="num">—</td>'
        + "".join(footer_cells)
        + "</tr></tfoot>"
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Procurement Quote Comparison</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
  <h1>Procurement Quote Comparison</h1>
  <p class="subtitle">Job {result.job_id} &mdash; Currency: {cur}</p>
  <div class="cards">{cards_html}</div>
  <div class="tbl-wrap">
    <table>{thead}{tbody}{tfoot}</table>
  </div>
  <a class="dl-btn" href="comparison_{result.job_id}.xlsx" download>
    Download Excel Report
  </a>
</div>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Excel renderer
# ---------------------------------------------------------------------------


def _write_scenarios(ws: Any, result: ComparisonResult, start_row: int) -> int:
    """Write the three scenario cards as a compact block. Returns next free row."""
    cur = result.currency
    ws.cell(start_row, 1, "Scenario").font = Font(bold=True, color="FFFFFF")
    ws.cell(start_row, 1).fill = _XL_HEADER
    for col, label in enumerate(["Scenario", "Description", "Total Spend", "Saving $", "Saving %"], 1):
        c = ws.cell(start_row, col, label)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = _XL_HEADER

    for i, card in enumerate(result.scenarios, 1):
        r = start_row + i
        ws.cell(r, 1, card.name)
        ws.cell(r, 2, card.description)
        ws.cell(r, 3, card.total_spend).number_format = f'"{cur}" #,##0.00'
        ws.cell(r, 4, card.total_saving).number_format = f'"{cur}" #,##0.00'
        ws.cell(r, 5, card.saving_pct / 100 if card.saving_pct else 0).number_format = "0.0%"
        for col in range(1, 6):
            ws.cell(r, col).fill = _XL_SCENARIO_BG

    return start_row + len(result.scenarios) + 2  # blank spacer row


def render_excel(result: ComparisonResult) -> bytes:
    """Return the Excel workbook as raw bytes."""
    cur = result.currency
    non_bl = result.suppliers
    names = result.supplier_names

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Comparison"

    # ── Scenario cards ─────────────────────────────────────────────────────
    next_row = _write_scenarios(ws, result, start_row=1)

    # ── Column headers ─────────────────────────────────────────────────────
    hdr_row = next_row
    base_name = names.get(result.baseline_supplier_id, result.baseline_supplier_id)
    headers = ["SKU", "Description", f"Baseline ({base_name})", "Qty"]
    for sup_id in non_bl:
        sup_name = names.get(sup_id, sup_id)
        headers += [f"{sup_name} Price", f"{sup_name} Save %", f"{sup_name} Save $"]

    for col, h in enumerate(headers, 1):
        c = ws.cell(hdr_row, col, h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = _XL_HEADER
        c.alignment = Alignment(horizontal="center", wrap_text=True)

    ws.row_dimensions[hdr_row].height = 30

    # ── SKU data rows ──────────────────────────────────────────────────────
    for r_offset, row in enumerate(result.sku_rows, 1):
        r = hdr_row + r_offset
        ws.cell(r, 1, row.canonical_sku).font = Font(bold=True)
        ws.cell(r, 2, row.description or "")
        ws.cell(r, 3, row.baseline_price).number_format = f'"{cur}" #,##0.00'
        ws.cell(r, 4, row.qty)

        col = 5
        for sup_id in non_bl:
            fill = _xl_fill(row, sup_id)
            price = row.prices.get(sup_id)
            pct = row.saving_pcts.get(sup_id)
            save_d = row.saving_dollars.get(sup_id)

            price_cell = ws.cell(r, col, price)
            price_cell.number_format = f'"{cur}" #,##0.00'
            price_cell.fill = fill

            pct_cell = ws.cell(r, col + 1, (pct / 100) if pct is not None else None)
            pct_cell.number_format = "+0.0%;-0.0%;0.0%"
            pct_cell.fill = fill

            save_cell = ws.cell(r, col + 2, save_d)
            save_cell.number_format = f'"{cur}" #,##0.00'
            save_cell.fill = fill

            col += 3

    # ── Footer summary row ─────────────────────────────────────────────────
    footer_r = hdr_row + len(result.sku_rows) + 1
    ws.cell(footer_r, 1, "TOTAL").font = Font(bold=True, color="FFFFFF")
    ws.cell(footer_r, 1).fill = _XL_HEADER
    ws.cell(footer_r, 2).fill = _XL_HEADER
    baseline_total = result.scenarios[0].total_spend
    ws.cell(footer_r, 3, baseline_total).number_format = f'"{cur}" #,##0.00'
    ws.cell(footer_r, 3).font = Font(bold=True, color="FFFFFF")
    ws.cell(footer_r, 3).fill = _XL_HEADER
    ws.cell(footer_r, 4).fill = _XL_HEADER

    col = 5
    for sup_id in non_bl:
        summ = result.supplier_summaries.get(sup_id)
        for offset, (val, fmt) in enumerate(
            [
                (summ.total_spend if summ else None, f'"{cur}" #,##0.00'),
                ((summ.saving_pct / 100) if summ else None, "+0.0%;-0.0%;0.0%"),
                (summ.total_saving if summ else None, f'"{cur}" #,##0.00'),
            ]
        ):
            c = ws.cell(footer_r, col + offset, val)
            c.number_format = fmt
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = _XL_HEADER
        col += 3

    # ── Column widths ──────────────────────────────────────────────────────
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 18
    ws.column_dimensions["D"].width = 8
    for i in range(len(non_bl) * 3):
        ws.column_dimensions[get_column_letter(5 + i)].width = 16

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Convenience wrapper
# ---------------------------------------------------------------------------


def render(result: ComparisonResult) -> tuple[str, bytes]:
    """
    Render both outputs.

    Returns:
        (html_string, excel_bytes)
    """
    return render_html(result), render_excel(result)
