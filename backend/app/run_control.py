"""Same-origin controls and read-only evidence for configured pipeline executions."""
import logging
import re
from dataclasses import replace

import psycopg
from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict

from .run_operations import Attempt, Busy, reap

router = APIRouter()
log = logging.getLogger(__name__)


def connection():
    from .api import settings
    return psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row)


def recorded_run(run_id):
    with connection() as conn:
        rows = _rows(conn, run_id)
    return rows[0] if rows else None


def _rows(conn, run_id=None):
    prefix, number = None, None
    if run_id is not None:
        match = re.fullmatch(r"(exec|snapshot)-([1-9]\d{0,17})", run_id)
        if not match:
            raise HTTPException(404, "Run not found")
        prefix, number = match[1], int(match[2])
    rows = []
    if prefix != "snapshot":
        base = """SELECT id,trigger,status,period,payroll_mode,started_at,finished_at,snapshot_id,detail,
                         archive IS NOT NULL AS archived FROM pipeline_execution"""
        for row in conn.execute(base + (" WHERE id=%s" if number else ""), [number] if number else []):
            identifier = "exec-" + str(row["id"])
            details = row.pop("detail")
            archived = row.pop("archived")
            rows.append({**row, **details, "id": identifier,
                         "audit_url": "/api/runs/" + identifier + "/audit.zip" if archived else None})
    if prefix != "exec":
        legacy = """SELECT r.* FROM run r WHERE NOT EXISTS (
                    SELECT 1 FROM pipeline_execution e WHERE e.snapshot_id=r.id)"""
        for row in conn.execute(legacy + (" AND r.id=%s" if number else ""), [number] if number else []):
            rows.append({"id": "snapshot-" + str(row["id"]), "snapshot_id": row["id"], "trigger": "legacy",
                         "status": "succeeded", "period": row["period"], "payroll_mode": row["summary"].get("payroll_mode"),
                         "started_at": None, "finished_at": row["finished_at"], "summary": row["summary"], "stage": None,
                         "stages": [], "inputs": [], "counters": {}, "payroll": {}, "diff": [], "error": None,
                         "audit_url": None})
    return sorted(rows, key=lambda r: r["started_at"] or r["finished_at"], reverse=True)


@router.get("/api/runs")
def history():
    from .api import settings
    with connection() as conn:
        reap(conn)
        rows = _rows(conn)
    return {"runs": rows, "active_id": next((r["id"] for r in rows if r["status"]=="running"), None),
            "payroll_mode": settings.payroll_mode}


@router.get("/api/runs/{run_id}")
def detail(run_id: str):
    with connection() as conn:
        reap(conn)
        rows = _rows(conn, run_id)
    if not rows:
        raise HTTPException(404, "Run not found")
    return rows[0]


@router.get("/api/ingest")
def latest_ingest():
    rows = history()["runs"]
    latest = rows[0] if rows else None
    return {"run": latest, "available": bool(latest and latest["trigger"] != "legacy"),
            "inputs": latest["inputs"] if latest else []}


@router.get("/api/runs/{run_id}/audit.zip")
def audit_package(run_id: str):
    if not (m := re.fullmatch(r"exec-([1-9]\d{0,17})", run_id)):
        raise HTTPException(404, "No archived package for this run")
    with connection() as conn:
        record = conn.execute("SELECT archive FROM pipeline_execution WHERE id=%s AND status='succeeded'",
                              [int(m[1])]).fetchone()
    if not record or not record["archive"]:
        raise HTTPException(404, "No archived package for this run")
    return Response(bytes(record["archive"]), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="operations-{run_id}.zip"', "Cache-Control":"no-store"})


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/api/runs", status_code=202)
def start(body: RunRequest, background: BackgroundTasks):
    from .api import settings, store
    from .pipeline import _run
    try:
        attempt = Attempt(replace(settings), "ui")
    except Busy as error:
        raise HTTPException(409, str(error)) from error

    def execute():
        try:
            attempt.execute(_run, store)
        except Exception as exc:
            log.error("Pipeline attempt %s failed: %s", attempt.id, type(exc).__name__)

    background.add_task(execute)
    return {"id": f"exec-{attempt.id}", "status": "running"}
