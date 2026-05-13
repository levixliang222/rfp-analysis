"""
celery_tasks.py — Async pipeline orchestration for the quote comparison workflow.

Pipeline:
  1. parse_quote_files   — schema inference + row extraction per file
  2. match_sku_groups    — cross-supplier SKU matching
  3. run_price_compare   — 3-scenario comparison + savings
  4. generate_outputs    — HTML + Excel written to OUTPUT_DIR

If any file has schema confidence < 0.85 the pipeline pauses at step 1,
stores state in Redis, and sets status = NEEDS_REVIEW.
The API then calls resume_from_review() once the user confirms schemas.

Redis keys (TTL 24 h):
  job:<id>:status        JobStatus value
  job:<id>:detail        Human-readable status message
  job:<id>:result        JSON {html_path, excel_path, comparison}
  job:<id>:pending       JSON parse_result awaiting review
  job:<id>:baseline      baseline_supplier_id string
  job:<id>:review_items  JSON list of review items for the API to serve
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import anthropic
import redis as _redis
from celery import Celery, chain
from celery.exceptions import Ignore
from celery.utils.log import get_task_logger

from services import dashboard, price_comparator, sku_matcher
from services.excel_parser import SchemaResult, extract_rows, infer_schema
from services.models import JobStatus, SupplierQuote, SupplierRow

logger = get_task_logger(__name__)

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", "/tmp/quotes"))

app = Celery("quote_comparison", broker=REDIS_URL, backend=REDIS_URL)
app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
)

_r = _redis.from_url(REDIS_URL, decode_responses=True)
_JOB_TTL = 3600 * 24  # 24 hours


# ---------------------------------------------------------------------------
# Redis helpers
# ---------------------------------------------------------------------------


def _set_status(job_id: str, status: JobStatus, detail: str = "") -> None:
    _r.set(f"job:{job_id}:status", status.value, ex=_JOB_TTL)
    if detail:
        _r.set(f"job:{job_id}:detail", detail, ex=_JOB_TTL)
    logger.info("job=%s status=%s %s", job_id, status.value, detail)


def _set_result(job_id: str, data: dict) -> None:
    _r.set(f"job:{job_id}:result", json.dumps(data), ex=_JOB_TTL)


def get_job_status(job_id: str) -> dict:
    """Public helper polled by the API."""
    status = _r.get(f"job:{job_id}:status") or JobStatus.PENDING.value
    detail = _r.get(f"job:{job_id}:detail") or ""
    raw_result = _r.get(f"job:{job_id}:result")
    raw_review = _r.get(f"job:{job_id}:review_items")
    return {
        "job_id": job_id,
        "status": status,
        "detail": detail,
        "result": json.loads(raw_result) if raw_result else None,
        "review_items": json.loads(raw_review) if raw_review else None,
    }


# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------


def _quote_to_dict(q: SupplierQuote) -> dict:
    return {
        "supplier_id": q.supplier_id,
        "supplier_name": q.supplier_name,
        "file_path": q.file_path,
        "currency": q.currency,
        "price_includes_tax": q.price_includes_tax,
        "rows": [
            {"sku": r.sku, "description": r.description,
             "unit_price": r.unit_price, "qty": r.qty}
            for r in q.rows
        ],
    }


def _dict_to_quote(d: dict) -> SupplierQuote:
    return SupplierQuote(
        supplier_id=d["supplier_id"],
        supplier_name=d["supplier_name"],
        file_path=d["file_path"],
        currency=d["currency"],
        price_includes_tax=d.get("price_includes_tax"),
        rows=[
            SupplierRow(
                sku=r["sku"], description=r.get("description"),
                unit_price=r["unit_price"], qty=r.get("qty"),
            )
            for r in d.get("rows", [])
        ],
    )


def _schema_from_dict(d: dict) -> SchemaResult:
    return SchemaResult(
        sku_col=d.get("sku_col"),
        description_col=d.get("description_col"),
        unit_price_col=d.get("unit_price_col"),
        qty_col=d.get("qty_col"),
        currency=d.get("currency"),
        price_includes_tax=d.get("price_includes_tax"),
        header_row=d.get("header_row"),
        data_start_row=d.get("data_start_row"),
        confidence=1.0,   # user-confirmed → treat as high confidence
        flags=[],
    )


# ---------------------------------------------------------------------------
# Task 1 — parse_quote_files
# ---------------------------------------------------------------------------


@app.task(bind=True, max_retries=2, default_retry_delay=10)
def parse_quote_files(self, job_id: str, user_id: str, file_configs: list[dict]) -> dict:
    """Infer schema and extract rows for each supplier file."""
    _set_status(job_id, JobStatus.PARSING)
    client = anthropic.Anthropic()
    quotes: list[dict] = []
    review_items: list[dict] = []

    try:
        for cfg in file_configs:
            sup_id, sup_name, file_path = cfg["supplier_id"], cfg["supplier_name"], cfg["file_path"]
            logger.info("job=%s parsing %s", job_id, sup_id)
            schema = infer_schema(file_path, api_client=client)

            if schema.needs_review:
                review_items.append({
                    "supplier_id": sup_id,
                    "supplier_name": sup_name,
                    "file_path": file_path,
                    "confidence": schema.confidence,
                    "flags": schema.flags,
                    "schema": {
                        "sku_col": schema.sku_col,
                        "description_col": schema.description_col,
                        "unit_price_col": schema.unit_price_col,
                        "qty_col": schema.qty_col,
                        "currency": schema.currency,
                        "price_includes_tax": schema.price_includes_tax,
                        "header_row": schema.header_row,
                        "data_start_row": schema.data_start_row,
                    },
                })
                continue

            raw_rows = extract_rows(file_path, schema)
            quotes.append(_quote_to_dict(SupplierQuote(
                supplier_id=sup_id, supplier_name=sup_name, file_path=file_path,
                currency=schema.currency or "USD",
                price_includes_tax=schema.price_includes_tax,
                rows=[SupplierRow(sku=r["sku"], description=r.get("description"),
                                  unit_price=r["unit_price"], qty=r.get("qty"))
                      for r in raw_rows],
            )))

        if review_items:
            # Pause pipeline — store state for resume_from_review
            pending = {"job_id": job_id, "user_id": user_id, "quotes": quotes}
            _r.set(f"job:{job_id}:pending", json.dumps(pending), ex=_JOB_TTL)
            _r.set(f"job:{job_id}:review_items", json.dumps(review_items), ex=_JOB_TTL)
            _set_status(job_id, JobStatus.NEEDS_REVIEW,
                        f"{len(review_items)} file(s) need schema confirmation")
            raise Ignore()   # stop the Celery chain here

        return {"job_id": job_id, "user_id": user_id, "quotes": quotes,
                "needs_review": False, "review_items": []}

    except Ignore:
        raise
    except Exception as exc:
        _set_status(job_id, JobStatus.FAILED, str(exc))
        logger.exception("job=%s parse_quote_files failed", job_id)
        raise self.retry(exc=exc)


# ---------------------------------------------------------------------------
# Task 2 — match_sku_groups
# ---------------------------------------------------------------------------


@app.task(bind=True, max_retries=2, default_retry_delay=10)
def match_sku_groups(self, parse_result: dict) -> dict:
    """Normalise and match SKUs across all parsed quotes."""
    job_id = parse_result["job_id"]
    _set_status(job_id, JobStatus.MATCHING)
    client = anthropic.Anthropic()

    try:
        quotes = [_dict_to_quote(q) for q in parse_result["quotes"]]
        matches = sku_matcher.match_skus(quotes, api_client=client)
        return {
            **parse_result,
            "matched_skus": [
                {"canonical_sku": m.canonical_sku, "description": m.description,
                 "prices": m.prices, "qty": m.qty, "matched_skus": m.matched_skus,
                 "match_confidence": m.match_confidence, "flags": m.flags}
                for m in matches
            ],
        }
    except Exception as exc:
        _set_status(job_id, JobStatus.FAILED, str(exc))
        raise self.retry(exc=exc)


# ---------------------------------------------------------------------------
# Task 3 — run_price_compare
# ---------------------------------------------------------------------------


@app.task(bind=True, max_retries=1)
def run_price_compare(self, match_result: dict, baseline_supplier_id: str) -> dict:
    """Build the three-scenario price comparison."""
    job_id = match_result["job_id"]
    _set_status(job_id, JobStatus.COMPARING)

    try:
        from services.models import SKUMatch

        quotes = [_dict_to_quote(q) for q in match_result["quotes"]]
        matched = [
            SKUMatch(canonical_sku=m["canonical_sku"], description=m.get("description"),
                     prices=m["prices"], qty=m.get("qty"), matched_skus=m["matched_skus"],
                     match_confidence=m["match_confidence"], flags=m.get("flags", []))
            for m in match_result["matched_skus"]
        ]
        result = price_comparator.compare(
            quotes=quotes, matched_skus=matched,
            baseline_supplier_id=baseline_supplier_id,
            job_id=job_id, user_id=match_result["user_id"],
        )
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
        return {**match_result, "comparison": comparison}

    except Exception as exc:
        _set_status(job_id, JobStatus.FAILED, str(exc))
        raise self.retry(exc=exc)


# ---------------------------------------------------------------------------
# Task 4 — generate_outputs
# ---------------------------------------------------------------------------


@app.task(bind=True, max_retries=1)
def generate_outputs(self, compare_result: dict) -> dict:
    """Render HTML + Excel and write to OUTPUT_DIR."""
    job_id = compare_result["job_id"]
    _set_status(job_id, JobStatus.GENERATING)

    try:
        from services.models import ComparisonResult, ScenarioCard, SKURow, SupplierSummary
        cmp = compare_result["comparison"]
        result = ComparisonResult(
            user_id=cmp["user_id"], job_id=cmp["job_id"],
            baseline_supplier_id=cmp["baseline_supplier_id"],
            suppliers=cmp["suppliers"], supplier_names=cmp["supplier_names"],
            currency=cmp["currency"],
            scenarios=[ScenarioCard(**s) for s in cmp["scenarios"]],
            sku_rows=[SKURow(**r) for r in cmp["sku_rows"]],
            supplier_summaries={sid: SupplierSummary(**s)
                                for sid, s in cmp["supplier_summaries"].items()},
        )
        html_str, excel_bytes = dashboard.render(result)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        html_path = OUTPUT_DIR / f"comparison_{job_id}.html"
        excel_path = OUTPUT_DIR / f"comparison_{job_id}.xlsx"
        html_path.write_text(html_str, encoding="utf-8")
        excel_path.write_bytes(excel_bytes)

        # Store both file paths AND comparison JSON so the API can serve either
        _set_result(job_id, {
            "html_path": str(html_path),
            "excel_path": str(excel_path),
            "comparison": cmp,
        })
        _set_status(job_id, JobStatus.COMPLETE)
        logger.info("job=%s complete", job_id)
        return {**compare_result, "output": {"html_path": str(html_path),
                                             "excel_path": str(excel_path)}}

    except Exception as exc:
        _set_status(job_id, JobStatus.FAILED, str(exc))
        raise self.retry(exc=exc)


# ---------------------------------------------------------------------------
# Resume after schema review
# ---------------------------------------------------------------------------


@app.task(bind=True, max_retries=1)
def resume_from_review(self, job_id: str, confirmed_schemas: list[dict]) -> None:
    """
    Resume the pipeline after a user has confirmed schemas for low-confidence files.

    Args:
        job_id:             The paused job.
        confirmed_schemas:  List of {supplier_id, schema: {sku_col, ...}, currency}.
    """
    try:
        raw = _r.get(f"job:{job_id}:pending")
        if not raw:
            raise ValueError(f"No pending parse result found for job {job_id}")
        pending = json.loads(raw)
        baseline_supplier_id = _r.get(f"job:{job_id}:baseline") or ""

        # Build a lookup: supplier_id -> confirmed schema dict
        confirmed_map = {c["supplier_id"]: c for c in confirmed_schemas}

        # Extract rows for the confirmed files and add them to already-parsed quotes
        quotes = list(pending["quotes"])
        for item in json.loads(_r.get(f"job:{job_id}:review_items") or "[]"):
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

        parse_result = {**pending, "quotes": quotes,
                        "needs_review": False, "review_items": []}

        chain(
            match_sku_groups.s(parse_result),
            run_price_compare.s(baseline_supplier_id),
            generate_outputs.s(),
        ).apply_async()

    except Exception as exc:
        _set_status(job_id, JobStatus.FAILED, str(exc))
        logger.exception("job=%s resume_from_review failed", job_id)
        raise self.retry(exc=exc)


# ---------------------------------------------------------------------------
# Pipeline entry point
# ---------------------------------------------------------------------------


def submit_job(
    job_id: str,
    user_id: str,
    file_configs: list[dict],
    baseline_supplier_id: str,
) -> None:
    """Enqueue the full pipeline. Poll get_job_status(job_id) for progress."""
    _set_status(job_id, JobStatus.PENDING)
    _r.set(f"job:{job_id}:baseline", baseline_supplier_id, ex=_JOB_TTL)
    chain(
        parse_quote_files.s(job_id, user_id, file_configs),
        match_sku_groups.s(),
        run_price_compare.s(baseline_supplier_id),
        generate_outputs.s(),
    ).apply_async()
