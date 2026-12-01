"""HTTP API for the interface. Read endpoints serve the stored run; every figure carries its source refs."""

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Literal

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from pydantic import BaseModel

from . import chat
from . import screen_lookup
from .closeout import router as close_router
from .definitions import router as definitions_router
from .run_control import router as runs_router
from .run_operations import Busy, acquire
from .coverage import stored_calculation
from .absence_rules import elapsed
from .clients import PayrollClient
from .config import Settings
from .payroll_writer import Audit, PayrollWriter, Submission, absence_key
from .store import Store, link_rate_inputs
from .scheduled_shifts import scheduled_shift_evidence
from .wage_variance import explain_wage_checks

settings = Settings()
store = Store(settings.database_url)
app = FastAPI(title="ModernEdge ops spine")
app.include_router(close_router)
app.include_router(definitions_router)
app.include_router(runs_router)
# the interface is served from the same origin (nginx); only the local dev server needs CORS
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])


ON_POST = ("present", "replacement", "overtime")


def q(sql: str, params=None) -> list[dict]:
    with psycopg.connect(settings.database_url, row_factory=dict_row) as c:
        rows = c.execute(sql, params or []).fetchall()
    return [{k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()} for r in rows]


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/run")
def run_info():
    runs = q("SELECT id, finished_at, period, summary FROM run ORDER BY id DESC LIMIT 1")
    if not runs:
        raise HTTPException(404, "no run stored yet")
    ties = [t["data"] for t in q("SELECT data FROM tie ORDER BY id")]
    return {**runs[0], "ties": explain_wage_checks(ties, runs[0]["period"], q)}


@app.get("/api/kpis")
def kpis():
    rows = q("""
        SELECT k.building, k.figures, k.refs, b.client, b.pricing, f.ids AS filled_ids
        FROM kpi k JOIN building b ON b.name = k.building
        LEFT JOIN (
            SELECT building, array_agg(posting_id) AS ids
            FROM coverage WHERE status = 'FILLED' GROUP BY building
        ) f ON f.building = k.building
        ORDER BY k.building
    """)
    for row in rows:
        # The stored fill-rate refs are precisely the postings counted by compute_kpis.
        link_rate_inputs(row["refs"])
        postings = row["refs"]["fill_rate"]
        filled_ids = set(row.pop("filled_ids") or [])
        filled = [posting for posting in postings if posting["ref"] in filled_ids]
        row["figures"].update(postings=len(postings), filled_postings=len(filled))
        row["refs"]["filled_postings"] = filled
    return {"buildings": rows, "ar_aging": q("SELECT bucket, open_amount, refs FROM ar_bucket ORDER BY position"),
            "clients": q("SELECT * FROM client ORDER BY name"), "departments": q("SELECT * FROM department ORDER BY code")}


@app.get("/api/kpis/scheduled-shifts")
def scheduled_shifts():
    return scheduled_shift_evidence(q)


@app.get("/api/buildings")
def buildings():
    return q("SELECT name, client, pricing, coverage_billable, backup_template, day_posts, night_posts FROM building "
             "ORDER BY name")


@app.get("/api/buildings/{name}/shift")
def building_shift(name: str, day: date, shift: str):
    rows = q("SELECT * FROM shift_roster WHERE building = %s AND date = %s AND shift = %s "
             "ORDER BY role, status, employee_name", [name, day, shift.upper()])
    if not rows:
        return {"building": name, "date": day, "shift": shift.upper(), "contracted": None, "rows": []}
    on_post = sum(1 for r in rows if r["status"] in ON_POST)
    return {"building": name, "date": day, "shift": shift.upper(), "contracted": rows[0]["contracted"],
            "on_post": on_post, "rows": rows}


@app.get("/api/buildings/{name}/days")
def building_days(name: str):
    return q("SELECT date, shift, contracted, count(*) FILTER (WHERE status = ANY(%s)) "
             "AS on_post, count(*) FILTER (WHERE status = 'absent') AS absent, "
             "count(*) FILTER (WHERE role = 'open post') AS open_posts, "
             "count(*) FILTER (WHERE status = 'no punch') AS no_punch "
             "FROM shift_roster WHERE building = %s GROUP BY date, shift, contracted ORDER BY date, shift",
             [list(ON_POST), name])


@app.get("/api/sources/{source}/{ref:path}")
def source_record(source: str, ref: str):
    if source == "pipeline_run":
        item = screen_lookup.run_record(ref)
        if item:
            return item
        raise HTTPException(404, "No such execution")
    rows = stored_sources([(source, ref)])
    if not rows:
        raise HTTPException(404, f"no {source} record {ref}")
    return rows[0]


class RefList(BaseModel):
    refs: list[dict]


def stored_sources(pairs):
    # Keep the original document unchanged. Its independently stored balance can
    # differ from the face amount after a payment has been applied.
    rows = q("""
        SELECT s.source, s.ref, s.data, a.open_amount::text AS open_amount
        FROM source_record s
        LEFT JOIN ar_item a ON s.source='ar_document'
          AND a.entity=s.data->>'entity' AND a.doc_no=s.data->>'doc_no'
        WHERE (s.source, s.ref) IN (SELECT * FROM unnest(%s::text[], %s::text[]))
        """, [[p[0] for p in pairs], [p[1] for p in pairs]])
    for row in rows:
        balance = row.pop("open_amount")
        if row["source"] == "ar_document":
            row["open_amount"] = balance
    return rows


@app.post("/api/sources/batch")
def source_batch(body: RefList):
    pairs = [(r.get("source", ""), r.get("ref", "")) for r in body.refs][:500]
    if not pairs:
        return []
    rows = stored_sources(pairs)
    for key in dict.fromkeys(ref for source, ref in pairs if source == "pipeline_run"):
        if item := screen_lookup.run_record(key):
            rows.append(item)
    return rows


@app.get("/api/absences")
def absences(decision: str | None = None):
    sql = ("SELECT a.*, (s.data->>'confidence')::numeric AS extraction_confidence FROM absence a "
           "LEFT JOIN source_record s ON s.source=a.source||'_extraction' AND s.ref=a.source_ref"
           + (" WHERE a.decision = %s" if decision else "") + " ORDER BY a.date, a.source, a.source_ref")
    return q(sql, [decision] if decision else [])


@app.get("/api/review")
def review_queue():
    return {
        "absences": q("SELECT a.*, (SELECT json_agg(r ORDER BY r.at) FROM review_action r WHERE r.source = a.source "
                      "AND r.source_ref = a.source_ref AND r.date IS NOT DISTINCT FROM a.date) AS actions "
                      "FROM absence a WHERE a.decision IN ('held_for_review', 'deciding') ORDER BY a.date"),
        "low_confidence_exceptions": q("SELECT * FROM exception WHERE confidence < %s ORDER BY confidence, source",
                                       [settings.review_threshold]),
    }


class ReviewDecision(BaseModel):
    action: str  # approve | reject
    code: str | None = None
    note: str = ""


def claim_for_review(absence_id: int) -> dict | None:
    """Move a held absence to 'deciding' in one statement, so two reviewers cannot both write it."""
    rows = q("UPDATE absence SET decision = 'deciding' WHERE id = %s AND decision = 'held_for_review' RETURNING *",
             [absence_id])
    return rows[0] if rows else None


def release_claim(absence_id: int) -> None:
    q("UPDATE absence SET decision = 'held_for_review' WHERE id = %s AND decision = 'deciding' RETURNING id", [absence_id])


@app.post("/api/review/{absence_id}")
def review(absence_id: int, body: ReviewDecision):
    try:
        lock = acquire(settings.database_url, shared=True)
    except Busy as exc:
        raise HTTPException(409, str(exc)) from exc
    with lock:
        return _review_while_locked(absence_id, body)


def _review_while_locked(absence_id: int, body: ReviewDecision):
    if body.action not in ("approve", "reject") or (body.action == "approve" and not body.code):
        raise HTTPException(422, "action must be reject, or approve with a code")
    a = claim_for_review(absence_id)
    if a is None:
        current = q("SELECT decision FROM absence WHERE id = %s", [absence_id])
        raise HTTPException(404 if not current else 409,
                            "no such absence" if not current else f"absence is already {current[0]['decision']}")
    try:
        return _decide(absence_id, a, body)
    except HTTPException:
        release_claim(absence_id)
        raise
    except Exception as e:  # payroll down or refused: nothing half-done stays claimed
        release_claim(absence_id)
        raise HTTPException(502, f"payroll could not be reached: {e}") from e


def _decide(absence_id: int, a: dict, body: ReviewDecision):
    if body.action == "reject":
        _record(a, "reject", None, body.note, None, "not written")
        _set(absence_id, "rejected", None, None, f"rejected in review: {body.note}")
        return {"result": "rejected"}
    if not (a["payroll_id"] and a["date"]):
        raise HTTPException(422, "absence has no payroll employee or date; it cannot be written")
    if body.code != a["code"] and not body.note.strip():
        raise HTTPException(422, f"the rules propose {a['code']}; a different code needs a note saying why")
    payroll = PayrollClient(settings)
    valid = {str(c["code"]).strip().upper() for c in payroll.codes()}
    if body.code.upper() not in valid:
        raise HTTPException(422, f"payroll does not accept code {body.code}")
    ev = SimpleNamespace(
        employee=SimpleNamespace(payroll_id=a["payroll_id"]), date=a["date"],
        coded=SimpleNamespace(code=body.code, rule=f"approved in review: {body.note}"[:120]),
        received_at=a["received_at"] or datetime.combine(a["date"], datetime.min.time()),
        message=SimpleNamespace(source=a["source"], ref=a["source_ref"]))
    sub = Submission(ev, absence_key(a["source"], a["source_ref"], a["date"].isoformat(), a["payroll_id"]), "written")
    writer = PayrollWriter(payroll, Audit(settings.output_dir / "payroll_audit.jsonl", store),
                           dry_run=settings.payroll_mode == "dry-run", settle_timeout=30)
    writer.write(sub)
    if sub.decision == "written":
        writer.settle([sub])
        _set(absence_id, "written", sub.submission_id, sub.final_status, f"approved in review: {body.note}", body.code)
    else:
        release_claim(absence_id)
    _record(a, "approve", body.code, body.note, sub.submission_id, sub.decision + (f" ({sub.reason})" if sub.reason else ""))
    return {"result": sub.decision, "submission_id": sub.submission_id, "final_status": sub.final_status,
            "reason": sub.reason}


def _record(a, action, code, note, submission_id, result):
    with psycopg.connect(settings.database_url) as c:
        c.execute("INSERT INTO review_action (source, source_ref, date, employee_id, action, code, note, submission_id, "
                  "result) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                  [a["source"], a["source_ref"], a["date"], a["employee_id"] or "", action, code, note, submission_id,
                   result])


def _set(absence_id, decision, submission_id, final_status, reason, code=None):
    with psycopg.connect(settings.database_url) as c:
        c.execute("UPDATE absence SET decision = %s, submission_id = %s, final_status = %s, reason = %s, "
                  "code = COALESCE(%s, code) WHERE id = %s",
                  [decision, submission_id, final_status, reason, code, absence_id])


@app.get("/api/exceptions")
def exceptions():
    return q("SELECT e.*, (SELECT json_agg(json_build_object('source', s.source, 'ref', s.ref)) FROM source_record s "
             "WHERE s.ref = e.record_ref OR s.ref = split_part(e.record_ref, ' ', 1)) AS refs "
             "FROM exception e ORDER BY e.confidence, e.source")


def _coverage_rows(where, params, order):
    sql = """SELECT c.*, s.data AS stored_terms FROM coverage c
             LEFT JOIN source_record s ON s.source = 'contract' AND s.ref = c.building"""
    rows = q(sql + where + order, params)
    for row in rows:
        row["calculation"] = stored_calculation(row, row.pop("stored_terms"))
    return rows


@app.get("/api/coverage")
def coverage(building: str | None = None):
    return _coverage_rows(" WHERE c.building = %s" if building else "", [building] if building else [],
                          " ORDER BY c.date, c.posting_id")


class Question(BaseModel):
    question: str
    screen: chat.ScreenContext | None = None
    lookup: Literal["unbilled_postings", "payroll_receipts"] | None = None


@app.post("/api/chat")
def ask(body: Question):
    if body.lookup:
        if body.screen is None:
            raise HTTPException(422, "Choose a screen for this lookup.")
        if body.lookup == "unbilled_postings":
            return screen_lookup.unbilled_postings(body.screen,q)
        return screen_lookup.payroll_receipts(body.screen)
    return chat.ask(settings, body.question[:2000], body.screen)


SHIFT_START = {"DAY": "07:00", "NIGHT": "16:00"}


@app.get("/api/absences/{absence_id}/journey")
def journey(absence_id: int):
    """One absence end to end: message, reading, identity, union rule, payroll, coverage, money."""
    rows = q("SELECT * FROM absence WHERE id = %s", [absence_id])
    if not rows:
        raise HTTPException(404, "no such absence")
    a = rows[0]

    def record(source, ref):
        r = q("SELECT source, ref, data FROM source_record WHERE source = %s AND ref = %s", [source, ref])
        return r[0] if r else None

    notice_hours = None
    if a["received_at"] and a["date"] and a["shift"] in SHIFT_START:
        start = datetime.combine(a["date"], datetime.strptime(SHIFT_START[a["shift"]], "%H:%M").time())
        notice_hours = round(elapsed(a["received_at"], start).total_seconds() / 3600, 2)
    employee = q("SELECT * FROM employee WHERE id = %s", [a["employee_id"]]) if a["employee_id"] else []
    building = q("SELECT * FROM building WHERE name = %s", [a["building"]]) if a["building"] else []
    coverage = _coverage_rows(" WHERE (c.absent_employee_id = %s AND c.date = %s) OR c.posting_id = %s",
                              [a["employee_id"], a["date"], a["posting_id"]], " ORDER BY c.posting_id")
    invoices = [record("invoice_line", c["invoice_ref"]) for c in coverage if c["invoice_ref"]]
    key = absence_key(a["source"], a["source_ref"], a["date"].isoformat() if a["date"] else "", a["payroll_id"] or "")
    payroll_log = q("SELECT at, data FROM audit_log WHERE data->>'key' = %s OR data->'body'->>'note' LIKE %s "
                    "ORDER BY id DESC LIMIT 20", [key, key + "%"])
    reviews = q("SELECT * FROM review_action WHERE source = %s AND source_ref = %s AND date IS NOT DISTINCT FROM %s "
                "ORDER BY at", [a["source"], a["source_ref"], a["date"]])
    return {
        "absence": a,
        "message": record(a["source"], a["source_ref"]),
        "duplicates": [record(s, r) for s, r in (a["duplicates"] or [])],
        "extraction": record(f"{a['source']}_extraction", a["source_ref"]),
        "employee": employee[0] if employee else None,
        "building": building[0] if building else None,
        "notice": {"hours": notice_hours, "required": 4, "shift_start": SHIFT_START.get(a["shift"] or "")},
        "coverage": coverage,
        "invoices": [i for i in invoices if i],
        "payroll_log": payroll_log,
        "reviews": reviews,
    }
