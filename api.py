"""
api.py — FastAPI application for the Procurement Quote Comparison service.

Endpoints:
  POST   /api/jobs                     Upload files, start pipeline
  GET    /api/jobs/{job_id}            Poll job status
  POST   /api/jobs/{job_id}/review     Submit confirmed schemas, resume pipeline
  GET    /api/jobs/{job_id}/excel      Download Excel report
  GET    /api/jobs/{job_id}/comparison Return comparison JSON for the React dashboard

Run:
  uvicorn api:app --reload --port 8000
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from db.session import init_db
from pipeline import get_job_status, resume_from_review, submit_job

UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", "/tmp/rfp_uploads"))
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", "/tmp/quotes"))

app = FastAPI(title="RFP Quote Comparison API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # tighten to your frontend origin in production
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup() -> None:
    init_db()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# POST /api/jobs  — create job and start pipeline
# ---------------------------------------------------------------------------


@app.post("/api/jobs", status_code=202)
async def create_job(
    files: list[UploadFile] = File(...),
    supplier_configs: str = Form(...),
    baseline_supplier_id: str = Form(...),
    user_id: str = Form(...),
) -> dict:
    """
    Upload supplier Excel files and start the comparison pipeline.

    Form fields:
      files[]             — one .xlsx per supplier
      supplier_configs    — JSON array: [{supplier_id, supplier_name}, ...]
                            must be in the same order as files[]
      baseline_supplier_id — supplier_id to treat as current-spend baseline
      user_id             — caller identity (simple string, no auth)
    """
    configs: list[dict] = json.loads(supplier_configs)
    if len(files) != len(configs):
        raise HTTPException(400, "files[] and supplier_configs must have the same length")

    job_id = str(uuid.uuid4())
    job_dir = UPLOAD_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    file_configs: list[dict] = []
    for upload, cfg in zip(files, configs):
        dest = job_dir / (upload.filename or f"{cfg['supplier_id']}.xlsx")
        with dest.open("wb") as f:
            shutil.copyfileobj(upload.file, f)
        file_configs.append({
            "supplier_id": cfg["supplier_id"],
            "supplier_name": cfg["supplier_name"],
            "file_path": str(dest),
        })

    submit_job(job_id, user_id, file_configs, baseline_supplier_id)
    return {"job_id": job_id, "status": "pending"}


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}  — poll status
# ---------------------------------------------------------------------------


@app.get("/api/jobs/{job_id}")
def poll_job(job_id: str) -> dict:
    """
    Return current job status.

    When status == "needs_review", the response includes review_items:
      [{supplier_id, supplier_name, confidence, flags, schema: {sku_col, ...}}]

    When status == "complete", result.comparison contains the full dashboard data.
    """
    return get_job_status(job_id)


# ---------------------------------------------------------------------------
# POST /api/jobs/{job_id}/review  — confirm schemas and resume
# ---------------------------------------------------------------------------


@app.post("/api/jobs/{job_id}/review", status_code=202)
def submit_review(job_id: str, body: dict) -> dict:
    """
    Submit user-confirmed schemas for low-confidence files and resume the pipeline.

    Body JSON:
      {
        "confirmed_schemas": [
          {
            "supplier_id": "SUP_A",
            "currency": "USD",
            "schema": {
              "sku_col": "A",
              "description_col": "B",
              "unit_price_col": "C",
              "qty_col": "D",
              "price_includes_tax": false,
              "header_row": 1,
              "data_start_row": 2
            }
          }
        ]
      }
    """
    confirmed = body.get("confirmed_schemas")
    if not confirmed:
        raise HTTPException(400, "confirmed_schemas is required")
    import threading
    threading.Thread(target=resume_from_review, args=(job_id, confirmed), daemon=True).start()
    return {"job_id": job_id, "status": "matching"}


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}/comparison  — fetch comparison JSON
# ---------------------------------------------------------------------------


@app.get("/api/jobs/{job_id}/comparison")
def get_comparison(job_id: str) -> dict:
    """Return the full comparison data as JSON (for the React dashboard)."""
    job = get_job_status(job_id)
    if job["status"] != "complete":
        raise HTTPException(400, f"Job is not complete (status: {job['status']})")
    result = job.get("result") or {}
    comparison = result.get("comparison")
    if not comparison:
        raise HTTPException(500, "Comparison data not found in job result")
    return comparison


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}/excel  — download Excel report
# ---------------------------------------------------------------------------


@app.get("/api/jobs/{job_id}/excel")
def download_excel(job_id: str) -> FileResponse:
    """Download the Excel comparison report."""
    job = get_job_status(job_id)
    if job["status"] != "complete":
        raise HTTPException(400, "Job is not complete yet")
    path = Path((job.get("result") or {}).get("excel_path", ""))
    if not path.exists():
        raise HTTPException(404, "Excel file not found")
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"comparison_{job_id}.xlsx",
    )
