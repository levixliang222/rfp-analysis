"""
excel_parser.py — Schema inference for supplier quote Excel files.

Reads raw cells via openpyxl (merged-cell-safe), sends a preview to Claude
via tool_use, and returns a structured SchemaResult.  Callers must check
`needs_review` before proceeding to downstream processing.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anthropic
import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter


PREVIEW_ROWS = 25
CONFIDENCE_THRESHOLD = 0.85


@dataclass
class SchemaResult:
    """Inferred column layout of one Excel sheet."""

    sku_col: str | None
    description_col: str | None
    unit_price_col: str | None
    qty_col: str | None
    currency: str | None
    price_includes_tax: bool | None
    header_row: int | None
    data_start_row: int | None
    confidence: float
    flags: list[str]
    needs_review: bool = field(init=False)

    def __post_init__(self) -> None:
        self.needs_review = self.confidence < CONFIDENCE_THRESHOLD


# ---------------------------------------------------------------------------
# Tool definition sent to Claude
# ---------------------------------------------------------------------------

_SCHEMA_TOOL: dict[str, Any] = {
    "name": "report_excel_schema",
    "description": (
        "Report the inferred schema of a supplier quote Excel sheet. "
        "Return null for any column that cannot be identified with confidence."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "sku_col": {
                "type": ["string", "null"],
                "description": "Column letter (e.g. 'A') containing SKU / part number.",
            },
            "description_col": {
                "type": ["string", "null"],
                "description": "Column letter for item description / product name.",
            },
            "unit_price_col": {
                "type": ["string", "null"],
                "description": "Column letter for unit price.",
            },
            "qty_col": {
                "type": ["string", "null"],
                "description": "Column letter for quantity.",
            },
            "currency": {
                "type": ["string", "null"],
                "description": "ISO 4217 currency code inferred from cell content or headers (e.g. 'USD').",
            },
            "price_includes_tax": {
                "type": ["boolean", "null"],
                "description": "True if prices include tax/VAT, False if ex-tax, null if unknown.",
            },
            "header_row": {
                "type": ["integer", "null"],
                "description": "1-indexed row number of the column header row.",
            },
            "data_start_row": {
                "type": ["integer", "null"],
                "description": "1-indexed row number where line-item data begins.",
            },
            "confidence": {
                "type": "number",
                "description": "Overall confidence in this schema inference, 0.0–1.0.",
            },
            "flags": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Human-readable issues or ambiguities (empty list if none). "
                    "Examples: 'multiple price columns found', 'merged header spans A1:C1'."
                ),
            },
        },
        "required": [
            "sku_col",
            "description_col",
            "unit_price_col",
            "qty_col",
            "currency",
            "price_includes_tax",
            "header_row",
            "data_start_row",
            "confidence",
            "flags",
        ],
    },
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _build_merged_value_map(ws: openpyxl.worksheet.worksheet.Worksheet) -> dict[tuple[int, int], Any]:
    """
    Return a dict mapping (row, col) → value for every cell that belongs to a
    merged range.  All cells in a range inherit the top-left cell's value so
    the preview stays readable.
    """
    merged: dict[tuple[int, int], Any] = {}
    for rng in ws.merged_cells.ranges:
        anchor_value = ws.cell(rng.min_row, rng.min_col).value
        for row in range(rng.min_row, rng.max_row + 1):
            for col in range(rng.min_col, rng.max_col + 1):
                merged[(row, col)] = anchor_value
    return merged


def _cell_text(value: Any) -> str:
    """Stringify a cell value, collapsing whitespace that would break TSV."""
    if value is None:
        return ""
    return str(value).replace("\t", " ").replace("\n", " ").replace("\r", "")


def _extract_preview(ws: openpyxl.worksheet.worksheet.Worksheet) -> str:
    """
    Return a tab-separated text preview of the first PREVIEW_ROWS rows.

    The first line is a header: ``ROW   A   B   C …``
    Each subsequent line starts with the 1-indexed row number.
    Merged cells are filled with the anchor cell's value.
    """
    max_col = ws.max_column or 0
    row_limit = min(ws.max_row or 0, PREVIEW_ROWS)

    # openpyxl reports max_column=1, max_row=1 even for a brand-new empty sheet;
    # scan for any real content before building the preview.
    has_data = any(
        cell.value is not None
        for row in ws.iter_rows(max_row=row_limit)
        for cell in row
    )
    if not has_data:
        return "(empty sheet)"

    merged = _build_merged_value_map(ws)
    col_letters = [get_column_letter(c) for c in range(1, max_col + 1)]

    lines: list[str] = ["ROW\t" + "\t".join(col_letters)]

    for row_idx in range(1, row_limit + 1):
        cells = []
        for col_idx in range(1, max_col + 1):
            val = merged.get((row_idx, col_idx), ws.cell(row_idx, col_idx).value)
            cells.append(_cell_text(val))
        lines.append(f"{row_idx}\t" + "\t".join(cells))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def infer_schema(
    source: str | Path | bytes,
    *,
    sheet_index: int = 0,
    api_client: anthropic.Anthropic | None = None,
) -> SchemaResult:
    """
    Infer the column schema of a supplier quote Excel file.

    Args:
        source:       File path (str/Path) or raw .xlsx bytes.
        sheet_index:  Which sheet to analyse (0-indexed). Defaults to first sheet.
        api_client:   Optional pre-constructed Anthropic client for DI / testing.

    Returns:
        SchemaResult with inferred column mapping and confidence score.
        ``result.needs_review`` is True when confidence < CONFIDENCE_THRESHOLD;
        callers must not auto-proceed in that case.

    Raises:
        IndexError:  If sheet_index is out of range.
        ValueError:  If the Claude response does not contain a tool_use block.
    """
    # Load workbook — data_only=True returns cached formula values, not formulas
    if isinstance(source, (str, Path)):
        wb = openpyxl.load_workbook(str(source), data_only=True)
    else:
        wb = openpyxl.load_workbook(io.BytesIO(source), data_only=True)

    ws = wb.worksheets[sheet_index]
    preview_text = _extract_preview(ws)

    client = api_client or anthropic.Anthropic()

    prompt = (
        "You are analysing a raw Excel sheet exported from a supplier price quote. "
        "Below is a tab-separated preview; the ROW column is the 1-indexed row number "
        "and subsequent columns are labelled by their Excel letter (A, B, C …).\n\n"
        f"```\n{preview_text}\n```\n\n"
        "Call `report_excel_schema` with the schema you infer from this layout. "
        "Lower confidence when:\n"
        "- The SKU column is ambiguous or missing\n"
        "- Multiple plausible unit-price columns exist\n"
        "- Merged cells obscure the header structure\n"
        "- The sheet appears to be a summary or cover page rather than a line-item list\n"
        "- Currency cannot be determined\n"
        "Populate `flags` with concise descriptions of each issue found."
    )

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1024,
        tools=[_SCHEMA_TOOL],
        # Force the model to call exactly this tool — no prose fallback
        tool_choice={"type": "tool", "name": "report_excel_schema"},
        messages=[{"role": "user", "content": prompt}],
    )

    tool_block = next(
        (b for b in response.content if b.type == "tool_use"),
        None,
    )
    if tool_block is None:
        raise ValueError("Claude response did not contain a tool_use block; check API response.")

    args: dict[str, Any] = tool_block.input

    return SchemaResult(
        sku_col=args.get("sku_col"),
        description_col=args.get("description_col"),
        unit_price_col=args.get("unit_price_col"),
        qty_col=args.get("qty_col"),
        currency=args.get("currency"),
        price_includes_tax=args.get("price_includes_tax"),
        header_row=args.get("header_row"),
        data_start_row=args.get("data_start_row"),
        confidence=float(args.get("confidence", 0.0)),
        flags=list(args.get("flags", [])),
    )


def extract_rows(
    source: str | Path | bytes,
    schema: SchemaResult,
    *,
    sheet_index: int = 0,
) -> list[dict]:
    """
    Extract line-item rows from an Excel file using an already-inferred SchemaResult.

    Args:
        source:       File path (str/Path) or raw .xlsx bytes.
        schema:       Confirmed SchemaResult (needs_review must be False).
        sheet_index:  Which sheet to read (0-indexed).

    Returns:
        List of dicts with keys: sku, description, unit_price, qty, raw.
        Rows with blank SKU or non-numeric unit price are silently skipped.

    Raises:
        ValueError: If schema.needs_review is True or required columns are absent.
    """
    if schema.needs_review:
        raise ValueError(
            "Schema confidence is below threshold — confirm schema before extracting rows."
        )
    if schema.data_start_row is None or schema.sku_col is None or schema.unit_price_col is None:
        raise ValueError(
            "Schema is missing required columns (sku_col, unit_price_col, data_start_row)."
        )

    if isinstance(source, (str, Path)):
        wb = openpyxl.load_workbook(str(source), data_only=True)
    else:
        wb = openpyxl.load_workbook(io.BytesIO(source), data_only=True)

    ws = wb.worksheets[sheet_index]

    # Build column-letter → column-index map for only the columns we care about
    col_map: dict[str, int] = {}
    for letter in [
        schema.sku_col,
        schema.description_col,
        schema.unit_price_col,
        schema.qty_col,
    ]:
        if letter:
            col_map[letter] = column_index_from_string(letter)

    rows: list[dict] = []
    for row_idx in range(schema.data_start_row, (ws.max_row or 0) + 1):
        sku_val = ws.cell(row_idx, col_map[schema.sku_col]).value
        if sku_val is None or str(sku_val).strip() == "":
            continue

        price_val = ws.cell(row_idx, col_map[schema.unit_price_col]).value
        try:
            unit_price = float(price_val)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue

        description: str | None = None
        if schema.description_col:
            raw_desc = ws.cell(row_idx, col_map[schema.description_col]).value
            description = str(raw_desc).strip() if raw_desc is not None else None

        qty: float | None = None
        if schema.qty_col:
            try:
                qty = float(ws.cell(row_idx, col_map[schema.qty_col]).value)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                pass

        raw = {letter: ws.cell(row_idx, idx).value for letter, idx in col_map.items()}

        rows.append(
            {
                "sku": str(sku_val).strip(),
                "description": description,
                "unit_price": unit_price,
                "qty": qty,
                "raw": raw,
            }
        )

    return rows
