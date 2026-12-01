"""Month-end follow-up. A local completion records operator work, not a change to a client ledger."""

import hashlib
import html
import os
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from .config import Settings

router = APIRouter()


def connect():
    return psycopg.connect(Settings().database_url, row_factory=dict_row)


@router.get("/api/workspace")
def workspace():
    with connect() as db:
        entities = db.execute("SELECT data->>'name' AS name FROM source_record WHERE source='finance_entity' ORDER BY ref").fetchall()
    names = list(dict.fromkeys(row["name"] for row in entities if row["name"]))
    return {"name": os.environ.get("WORKSPACE_NAME") or (names[0] if len(names) == 1 else "Operations"), "entities": names}


def close_items(db):
    run = db.execute("SELECT id, period FROM run ORDER BY id DESC LIMIT 1").fetchone()
    if not run:
        return {"period": None, "run_id": None, "items": []}
    items = []

    def add(kind, ref, title, detail, route, refs, **extra):
        key = hashlib.sha256((kind + "\0" + ref).encode()).hexdigest()
        items.append(dict(key=key, kind=kind, title=title, detail=detail, route=route, refs=refs,
                          state="open", note="", **extra))

    for row in db.execute("SELECT id, source, source_ref, employee_id, employee_name, date, reason FROM absence "
                          "WHERE decision IN ('held_for_review','deciding') ORDER BY date, id"):
        add("Payroll review", f"{row['source']}|{row['source_ref']}|{row['employee_id']}|{row['date']}",
            row["employee_name"] or "Unidentified employee", row["reason"], "#/review/" + str(row["id"]),
            [{"source": row["source"], "ref": row["source_ref"]}])
    for row in db.execute("SELECT c.posting_id,c.building,c.date,c.billable,c.backup_note IS NOT NULL AS has_note "
                          "FROM coverage c LEFT JOIN building b ON b.name=c.building "
                          "WHERE c.status='FILLED' AND c.invoice_ref IS NULL "
                          "AND (b.coverage_billable OR c.billable IS NOT NULL OR c.backup_note IS NOT NULL) "
                          "ORDER BY c.billable DESC NULLS LAST,c.posting_id"):
        posting = row["posting_id"]
        add("Coverage billing", posting, row["building"], f"{posting} · {row['date']}", "#/billing/" + quote(row["building"], safe=""),
            [{"source": "dispatch_posting", "ref": posting}], amount=row["billable"],
            document="/api/coverage/" + quote(posting, safe="") + "/note" if row["has_note"] else None)
    for row in db.execute("SELECT source, record_ref, issue, action_taken FROM exception "
                          "WHERE source='payroll/employees' OR (lower(issue) LIKE '%approved transfer%' "
                          "AND lower(issue) LIKE '%roster%') ORDER BY source, record_ref"):
        kind = "Payroll setup" if row["source"] == "payroll/employees" else "Roster correction"
        add(kind, row["record_ref"] + "|" + row["issue"], row["issue"], row["action_taken"], "#/quality",
            [{"source": "exception", "ref": f"{row['source']}|{row['record_ref']}|{row['issue']}"[:400]}])
    states = {r["task_key"]: r for r in db.execute("SELECT task_key, state, note FROM close_action WHERE period=%s",
                                                   [run["period"]])}
    for item in items:
        if item["key"] in states and item["kind"] != "Payroll review":
            record = states[item["key"]]
            item.update(state=record["state"], note=record["note"])
    return {"period": run["period"], "run_id": run["id"], "items": items}


@router.get("/api/close")
def month_close():
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        return close_items(db)


class Followup(BaseModel):
    run_id: int
    complete: bool
    note: str = Field(max_length=500)


@router.put("/api/close/{task_key}")
def follow_up(task_key: str, body: Followup):
    note = body.note.strip()
    if body.complete and not note:
        raise HTTPException(422, "Record what you did before completing the follow-up.")
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        current = close_items(db)
        if current["run_id"] != body.run_id:
            raise HTTPException(409, "The reporting snapshot changed. Refresh the close list.")
        task = next((item for item in current["items"] if item["key"] == task_key), None)
        if not task:
            raise HTTPException(404, "This follow-up is no longer open in the source data.")
        if task["kind"] == "Payroll review":
            raise HTTPException(409, "Record payroll decisions in the review queue.")
        state = "complete" if body.complete else "open"
        db.execute("INSERT INTO close_action(period,task_key,state,note) VALUES(%s,%s,%s,%s) "
                   "ON CONFLICT(period,task_key) DO UPDATE SET state=excluded.state,note=excluded.note,updated_at=now()",
                   [current["period"], task_key, state, note])
    return {"state": state, "note": note}


@router.get("/api/coverage/{posting}/note", response_class=HTMLResponse)
def coverage_note(posting: str, download: bool = False):
    with connect() as db:
        row = db.execute("SELECT backup_note FROM coverage WHERE posting_id=%s", [posting]).fetchone()
    if not row or not row["backup_note"]:
        raise HTTPException(404, "No client backup note for this posting")
    note = row["backup_note"]
    if download:
        return PlainTextResponse(note, headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(posting + ".txt", safe="")})
    return HTMLResponse(f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Coverage note · {html.escape(posting)}</title>
<style>body{{color:#202027;font:16px/1.6 system-ui;margin:3rem auto;padding:0 2rem;max-width:50rem}}
nav{{display:flex;gap:1.5rem;align-items:center;border-bottom:1px solid #ddd;padding-bottom:1rem}}
button,a{{font:inherit}}pre{{white-space:pre-wrap;font:inherit}}@media print{{nav{{display:none}}body{{margin:0}}}}</style>
<nav aria-label="Document actions"><button onclick="window.print()">Print / Save PDF</button>
<a href="?download=true">Download text</a></nav><main><pre>{html.escape(note)}</pre></main></html>""")
