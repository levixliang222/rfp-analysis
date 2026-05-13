"""
price_comparator.py — SKU-level price comparison and scenario analysis.

Produces a ComparisonResult containing:
  - 3 ScenarioCards: Current Baseline / Best Single Supplier / Best of Breed
  - Per-SKU rows: unit price, saving % and $ vs baseline, colour hint
  - Per-supplier footer summaries: total spend, saving $, saving %

Saving convention (matches brief):
  negative saving % = supplier is CHEAPER than baseline  (good)
  positive saving % = supplier is MORE EXPENSIVE         (bad)
"""

from __future__ import annotations

from services.models import (
    ComparisonResult,
    ScenarioCard,
    SKUMatch,
    SKURow,
    SupplierQuote,
    SupplierSummary,
)


def _safe_pct(saving: float, baseline: float) -> float | None:
    if baseline == 0:
        return None
    return (saving / baseline) * 100.0


def _rank_suppliers(
    prices: dict[str, float | None],
    supplier_ids: list[str],
) -> tuple[str | None, str | None]:
    """Return (lowest_supplier_id, highest_supplier_id) among quoted suppliers."""
    quoted = {s: p for s, p in prices.items() if p is not None and s in supplier_ids}
    if not quoted:
        return None, None
    lowest = min(quoted, key=lambda s: quoted[s])  # type: ignore[arg-type]
    highest = max(quoted, key=lambda s: quoted[s])  # type: ignore[arg-type]
    # If all prices are equal, lowest == highest; return same for both
    return lowest, highest


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def compare(
    quotes: list[SupplierQuote],
    matched_skus: list[SKUMatch],
    baseline_supplier_id: str,
    *,
    job_id: str = "",
    user_id: str = "",
) -> ComparisonResult:
    """
    Build the full comparison result from matched SKUs and supplier quotes.

    Args:
        quotes:                Parsed supplier quote objects (one per file).
        matched_skus:          Output of sku_matcher.match_skus().
        baseline_supplier_id:  The supplier whose prices are treated as "current spend".
        job_id / user_id:      Passed through for tracking; can be empty in tests.

    Returns:
        ComparisonResult ready to be fed into dashboard.render().
    """
    supplier_map = {q.supplier_id: q for q in quotes}
    all_supplier_ids = [q.supplier_id for q in quotes]
    non_baseline_ids = [s for s in all_supplier_ids if s != baseline_supplier_id]
    supplier_names = {q.supplier_id: q.supplier_name for q in quotes}

    # Infer currency from baseline (fall back to first quote)
    baseline_quote = supplier_map.get(baseline_supplier_id)
    currency = (baseline_quote.currency if baseline_quote else quotes[0].currency) if quotes else "USD"

    # ── Build SKURows ─────────────────────────────────────────────────────
    sku_rows: list[SKURow] = []

    # Accumulators for scenario and supplier summaries
    baseline_total = 0.0
    # supplier_id -> (total_spend_with_this_supplier, total_saving_vs_baseline)
    supplier_spend: dict[str, float] = {s: 0.0 for s in all_supplier_ids}
    supplier_saving: dict[str, float] = {s: 0.0 for s in all_supplier_ids}
    supplier_quoted: dict[str, int] = {s: 0 for s in all_supplier_ids}
    supplier_missing: dict[str, int] = {s: 0 for s in all_supplier_ids}

    # Best-of-breed accumulator: per SKU, pick the cheapest quoted price
    best_of_breed_total = 0.0

    for match in matched_skus:
        baseline_price = match.prices.get(baseline_supplier_id)
        qty = match.qty or 1.0  # default to 1 unit when qty is unknown

        # Per-supplier prices (None = no quote)
        prices: dict[str, float | None] = {
            s: match.prices.get(s) for s in all_supplier_ids
        }

        # Saving % and $ for each non-baseline supplier vs baseline
        saving_pcts: dict[str, float | None] = {}
        saving_dollars: dict[str, float | None] = {}

        for sup_id in non_baseline_ids:
            sup_price = prices.get(sup_id)
            if sup_price is None or baseline_price is None:
                saving_pcts[sup_id] = None
                saving_dollars[sup_id] = None
                supplier_missing[sup_id] += 1
            else:
                dollar_save = (baseline_price - sup_price) * qty
                # Brief convention: negative % = cheaper than baseline, positive = more expensive
                saving_pcts[sup_id] = _safe_pct(sup_price - baseline_price, baseline_price)
                saving_dollars[sup_id] = dollar_save

        # Update baseline total
        if baseline_price is not None:
            baseline_total += baseline_price * qty

        # Update per-supplier spend/saving (use baseline price when not quoted)
        for sup_id in non_baseline_ids:
            sup_price = prices.get(sup_id)
            effective_price = sup_price if sup_price is not None else baseline_price
            if effective_price is not None:
                supplier_spend[sup_id] += effective_price * qty
            if sup_price is not None:
                supplier_quoted[sup_id] += 1
            if sup_price is None and baseline_price is not None:
                # Falls back to baseline price in totals
                supplier_spend[sup_id] = supplier_spend.get(sup_id, 0.0)  # already set above

            if baseline_price is not None and sup_price is not None:
                supplier_saving[sup_id] += (baseline_price - sup_price) * qty

        # Best-of-breed: cheapest quoted price for this SKU (or baseline if none)
        quoted_prices = [p for p in prices.values() if p is not None]
        if quoted_prices:
            best_of_breed_total += min(quoted_prices) * qty
        elif baseline_price is not None:
            best_of_breed_total += baseline_price * qty

        lowest_sup, highest_sup = _rank_suppliers(
            {s: prices[s] for s in non_baseline_ids},
            non_baseline_ids,
        )

        sku_rows.append(
            SKURow(
                canonical_sku=match.canonical_sku,
                description=match.description,
                baseline_price=baseline_price,
                qty=match.qty,
                prices=prices,
                saving_pcts=saving_pcts,
                saving_dollars=saving_dollars,
                lowest_supplier=lowest_sup,
                highest_supplier=highest_sup,
            )
        )

    # ── Best Single Supplier scenario ─────────────────────────────────────
    # Supplier whose total spend (with baseline fallback) is lowest
    best_single_id: str | None = None
    best_single_spend = float("inf")
    for sup_id in non_baseline_ids:
        spend = supplier_spend.get(sup_id, float("inf"))
        if spend < best_single_spend:
            best_single_spend = spend
            best_single_id = sup_id

    best_single_saving = baseline_total - best_single_spend if best_single_id else 0.0

    # ── Scenario cards ────────────────────────────────────────────────────
    scenarios: list[ScenarioCard] = [
        ScenarioCard(
            name="Current Baseline",
            description=f"Current spend with {supplier_names.get(baseline_supplier_id, baseline_supplier_id)}",
            total_spend=baseline_total,
            total_saving=0.0,
            saving_pct=0.0,
            supplier_id=baseline_supplier_id,
        ),
        ScenarioCard(
            name="Best Single Supplier",
            description=(
                f"Switch entirely to {supplier_names.get(best_single_id or '', best_single_id or 'N/A')}"
                if best_single_id
                else "No alternative suppliers quoted"
            ),
            total_spend=best_single_spend if best_single_id else baseline_total,
            total_saving=best_single_saving,
            saving_pct=_safe_pct(best_single_saving, baseline_total) or 0.0,
            supplier_id=best_single_id,
        ),
        ScenarioCard(
            name="Best of Breed",
            description="Lowest quoted price per SKU, regardless of supplier",
            total_spend=best_of_breed_total,
            total_saving=baseline_total - best_of_breed_total,
            saving_pct=_safe_pct(baseline_total - best_of_breed_total, baseline_total) or 0.0,
            supplier_id=None,
        ),
    ]

    # ── Supplier summaries (footer rows) ──────────────────────────────────
    summaries: dict[str, SupplierSummary] = {}
    for sup_id in non_baseline_ids:
        spend = supplier_spend.get(sup_id, 0.0)
        saving = supplier_saving.get(sup_id, 0.0)
        summaries[sup_id] = SupplierSummary(
            supplier_id=sup_id,
            supplier_name=supplier_names.get(sup_id, sup_id),
            total_spend=spend,
            total_saving=saving,
            # Negative = cheaper than baseline (matches per-SKU convention)
            saving_pct=_safe_pct(spend - baseline_total, baseline_total) or 0.0,
            skus_quoted=supplier_quoted.get(sup_id, 0),
            skus_missing=supplier_missing.get(sup_id, 0),
        )

    return ComparisonResult(
        user_id=user_id,
        job_id=job_id,
        baseline_supplier_id=baseline_supplier_id,
        suppliers=non_baseline_ids,
        supplier_names=supplier_names,
        scenarios=scenarios,
        sku_rows=sku_rows,
        supplier_summaries=summaries,
        currency=currency,
    )
