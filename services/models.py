"""
models.py — Shared dataclasses for the procurement quote comparison pipeline.

Data flows:  SupplierQuote -> SKUMatch -> ComparisonResult -> dashboard output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class JobStatus(str, Enum):
    PENDING = "pending"
    PARSING = "parsing"
    MATCHING = "matching"
    COMPARING = "comparing"
    GENERATING = "generating"
    NEEDS_REVIEW = "needs_review"
    COMPLETE = "complete"
    FAILED = "failed"


@dataclass
class SupplierRow:
    """One line item extracted from a supplier Excel file."""
    sku: str
    description: str | None
    unit_price: float
    qty: float | None
    raw: dict = field(default_factory=dict)


@dataclass
class SupplierQuote:
    """All data extracted from a single supplier's quote file."""
    supplier_id: str
    supplier_name: str
    file_path: str
    currency: str
    price_includes_tax: bool | None
    rows: list[SupplierRow] = field(default_factory=list)


@dataclass
class SKUMatch:
    """One canonical SKU, with prices from every supplier that quoted it."""
    canonical_sku: str
    description: str | None
    prices: dict[str, float]       # supplier_id -> unit_price
    qty: float | None              # canonical quantity (from any available source)
    matched_skus: dict[str, str]   # supplier_id -> original sku string
    match_confidence: float
    flags: list[str] = field(default_factory=list)


@dataclass
class ScenarioCard:
    """One of the three top-level scenario summaries."""
    name: str           # "Current Baseline" / "Best Single Supplier" / "Best of Breed"
    description: str
    total_spend: float
    total_saving: float
    saving_pct: float
    supplier_id: str | None   # None for Best of Breed


@dataclass
class SKURow:
    """Per-SKU comparison row for the dashboard table."""
    canonical_sku: str
    description: str | None
    baseline_price: float | None
    qty: float | None
    prices: dict[str, float | None]         # supplier_id -> unit_price (None = no quote)
    saving_pcts: dict[str, float | None]    # supplier_id -> saving % vs baseline
    saving_dollars: dict[str, float | None] # supplier_id -> $ saving × qty
    lowest_supplier: str | None
    highest_supplier: str | None


@dataclass
class SupplierSummary:
    """Footer-row data for one supplier column."""
    supplier_id: str
    supplier_name: str
    total_spend: float
    total_saving: float
    saving_pct: float
    skus_quoted: int
    skus_missing: int


@dataclass
class ComparisonResult:
    """Full output of the price comparison pipeline, ready for dashboard rendering."""
    user_id: str
    job_id: str
    baseline_supplier_id: str
    suppliers: list[str]                         # ordered list of non-baseline supplier IDs
    supplier_names: dict[str, str]               # supplier_id -> display name
    scenarios: list[ScenarioCard]
    sku_rows: list[SKURow]
    supplier_summaries: dict[str, SupplierSummary]
    currency: str
    unmatched_flags: list[str] = field(default_factory=list)
