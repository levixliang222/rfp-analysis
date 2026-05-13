"""
pipeline.py — Synchronous pipeline runner (no Redis / Celery required).

Stores job state in an in-memory dict.  The API runs each job in a
background thread via ThreadPoolExecutor so requests return immediately.

For production, swap this module for celery_tasks.py (requires Redis).
"""

from __future__ import annotations

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import anthropic

from services import dashboard, price_comparator, sku_matcher
from services.excel_parser import SchemaResult, extract_rows, infer_schema
from services.models import (
    JobStatus, SKUMatch, ScenarioCard, SKURow,
    SupplierQuote, SupplierRow, SupplierSummary, ComparisonResult,
)

OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", str(Path.home() / "rfp_outputs")))

_executor = ThreadPoolExecutor(max_workers=4)
_jobs: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


# ---------------------------------------------------------------------------
# State helpers
# ---------------------------------------------------------------------------

def _set(job_id: str, **kw: Any) -> None:
    with _lock:
        _jobs.setdefault(job_id, {}). update(kw)


def get_job_status(job_id: str) -> dict:
    with _lock:
        job = dict(_jobs.get(job_id, {}))
    return {
        "job_id": job_id,
        "status": job.get("status", JobStatus.PENDING.value),
        "detail": job.get("detail", ""),
        "result": job.get("result"),
        "review_items": job.get("review_items"),
    }


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------

def _quote_to_dict(q: SupplierQuote) -> dict:
    return {
        "supplier_id": q.supplier_id, "supplier_name": q.supplier_name,
        "file_path": q.file_path, "currency": q.currency,
        "price_includes_tax": q.price_includes_tax,
        "rows": [{"sku": r.sku, "description": r.description,
                  "unit_price": r.unit_price, "qty": r.qty} for r in q.rows],
    }


def _dict_to_quote(d: dict) -> SupplierQuote:
    return SupplierQuote(
        supplier_id=d["supplier_id"], supplier_name=d["supplier_name"],
        file_path=d["file_path"], currency=d["currency"],
        price_includes_tax=d.get("price_includes_tax"),
        rows=[SupplierRow(sku=r["sku"], description=r.get("description"),
                         unit_price=r["unit_price"], qty=r.get("qty"))
              for r in d.get("rows", [])],
    )


def _schema_from_dict(d: dict) -> SchemaResult:
    return SchemaResult(
        sku_col=d.get("sku_col"), description_col=d.get("description_col"),
        unit_price_col=d.get("unit_price_col"), qty_col=d.get("qty_col"),
        currency=d.get("currency"), price_includes_tax=d.get("price_includes_tax"),
        header_row=d.get("header_row"), data_start_row=d.get("data_start_row"),
        confidence=1.0, flags=[],
    )


# ---------------------------------------------------------------------------
# Pipeline steps (run in a background thread)
# ---------------------------------------------------------------------------

def _run_pipeline(
    job_id: str,
    user_id: str,
    file_configs: list[dict],
    baseline_supplier_id: str,
) -> None:
    client = anthropic.Anthropic()
    try:
        # ── Step 1: parse ─────────────────────────────────────────────────
        _set(job_id, status=JobStatus.PARSING.value, detail="Reading Excel files…")
        quotes: list[dict] = []
        review_items: list[dict] = []

        for cfg in file_configs:
            sup_id, sup_name, file_path = cfg["supplier_id"], cfg["supplier_name"], cfg["file_path"]
            schema = infer_schema(file_path, api_client=client)

            if schema.needs_review:
                review_items.append({
                    "supplier_id": sup_id, "supplier_name": sup_name,
                    "file_path": file_path, "confidence": schema.confidence,
                    "flags": schema.flags,
                    "schema": {
                        "sku_col": schema.sku_col, "description_col": schema.description_col,
                        "unit_price_col": schema.unit_price_col, "qty_col": schema.qty_col,
                        "currency": schema.currency, "price_includes_tax": schema.price_includes_tax,
                        "header_row": schema.header_row, "data_start_row": schema.data_start_row,
                    },
                })
                continue

            raw_rows = extract_rows(file_path, schema)
            quotes.append(_quote_to_dict(SupplierQuote(
                supplier_id=sup_id, supplier_name=sup_name, file_path=file_path,
                currency=schema.currency or "USD", price_includes_tax=schema.price_includes_tax,
                rows=[SupplierRow(sku=r["sku"], description=r.get("description"),
                                  unit_price=r["unit_price"], qty=r.get("qty"))
                      for r in raw_rows],
            )))

        if review_items:
            _set(job_id,
                 status=JobStatus.NEEDS_REVIEW.value,
                 detail=f"{len(review_items)} file(s) need schema confirmation",
                 review_items=review_items,
                 pending_quotes=quotes,
                 baseline_supplier_id=baseline_supplier_id,
                 user_id=user_id)
            return   # wait for resume_from_review()

        _continue_pipeline(job_id, user_id, quotes, baseline_supplier_id, client)

    except Exception as exc:
        _set(job_id, status=JobStatus.FAILED.value, detail=str(exc))
        raise


def _continue_pipeline(
    job_id: str,
    user_id: str,
    quotes: list[dict],
    baseline_supplier_id: str,
    client: anthropic.Anthropic,
) -> None:
    # ── Step 2: match ──────────────────────────────────────────────────────
    _set(job_id, status=JobStatus.MATCHING.value, detail="Matching SKUs across suppliers…")
    quote_objs = [_dict_to_quote(q) for q in quotes]
    matches = sku_matcher.match_skus(quote_objs, api_client=client)

    # ── Step 3: compare ────────────────────────────────────────────────────
    _set(job_id, status=JobStatus.COMPARING.value, detail="Calculating savings…")
    result = price_comparator.compare(
        quotes=quote_objs, matched_skus=matches,
        baseline_supplier_id=baseline_supplier_id,
        job_id=job_id, user_id=user_id,
    )

    # ── Step 4: render ─────────────────────────────────────────────────────
    _set(job_id, status=JobStatus.GENERATING.value, detail="Generating reports…")
    html_str, excel_bytes = dashboard.render(result)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    html_path = OUTPUT_DIR / f"comparison_{job_id}.html"
    excel_path = OUTPUT_DIR / f"comparison_{job_id}.xlsx"
    html_path.write_text(html_str, encoding="utf-8")
    excel_path.write_bytes(excel_bytes)

    # Serialise comparison for the API
    comparison = {
        "user_id": result.user_id, "job_id": result.job_id,
        "baseline_supplier_id": result.baseline_supplier_id,
        "suppliers": result.suppliers, "supplier_names": result.supplier_names,
        "currency": result.currency,
        "scenarios": [
            {"name": s.name, "description": s.description,
             "total_spend": s.total_spend, "total_saving": s.total_saving,
             "saving_pct": s.saving_pct, "supplier_id": s.supplier_id}
            for s in result.scenarios
        ],
        "sku_rows": [
            {"canonical_sku": r.canonical_sku, "description": r.description,
             "baseline_price": r.baseline_price, "qty": r.qty,
             "prices": r.prices, "saving_pcts": r.saving_pcts,
             "saving_dollars": r.saving_dollars,
             "lowest_supplier": r.lowest_supplier, "highest_supplier": r.highest_supplier}
            for r in result.sku_rows
        ],
        "supplier_summaries": {
            sid: {"supplier_id": s.supplier_id, "supplier_name": s.supplier_name,
                  "total_spend": s.total_spend, "total_saving": s.total_saving,
                  "saving_pct": s.saving_pct, "skus_quoted": s.skus_quoted,
                  "skus_missing": s.skus_missing}
            for sid, s in result.supplier_summaries.items()
        },
    }
    _set(job_id,
         status=JobStatus.COMPLETE.value,
         detail="",
         result={"html_path": str(html_path), "excel_path": str(excel_path),
                 "comparison": comparison})


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def submit_job(
    job_id: str,
    user_id: str,
    file_configs: list[dict],
    baseline_supplier_id: str,
) -> None:
    """Enqueue the pipeline in a background thread."""
    _set(job_id, status=JobStatus.PENDING.value, detail="Queued")
    _executor.submit(_run_pipeline, job_id, user_id, file_configs, baseline_supplier_id)


def resume_from_review(job_id: str, confirmed_schemas: list[dict]) -> None:
    """Resume the pipeline after user-confirmed schema review."""
    with _lock:
        job = dict(_jobs.get(job_id, {}))

    confirmed_map = {c["supplier_id"]: c for c in confirmed_schemas}
    quotes = list(job.get("pending_quotes", []))
    user_id = job.get("user_id", "")
    baseline_supplier_id = job.get("baseline_supplier_id", "")
    client = anthropic.Anthropic()

    for item in (job.get("review_items") or []):
        sup_id = item["supplier_id"]
        if sup_id not in confirmed_map:
            continue
        confirmed = confirmed_map[sup_id]
        schema = _schema_from_dict(confirmed["schema"])
        currency = confirmed.get("currency") or item["schema"].get("currency") or "USD"
        raw_rows = extract_rows(item["file_path"], schema)
        quotes.append(_quote_to_dict(SupplierQuote(
            supplier_id=sup_id, supplier_name=item["supplier_name"],
            file_path=item["file_path"], currency=currency,
            price_includes_tax=item["schema"].get("price_includes_tax"),
            rows=[SupplierRow(sku=r["sku"], description=r.get("description"),
                              unit_price=r["unit_price"], qty=r.get("qty"))
                  for r in raw_rows],
        )))

    def _resume():
        try:
            _continue_pipeline(job_id, user_id, quotes, baseline_supplier_id, client)
        except Exception as exc:
            _set(job_id, status=JobStatus.FAILED.value, detail=str(exc))

    _executor.submit(_resume)
