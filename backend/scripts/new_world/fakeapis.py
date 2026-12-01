"""The three client systems, serving a generated world, built from their API.md (not from our client code).
python fakeapis.py WORLD_DIR   -> payroll :9081, dispatch :9082, finance :9083.
Adds the awkward parts the docs promise: expiring tokens, pagination, 429 and 503 once, async report jobs."""
import base64
import itertools
import json
import secrets
import sys
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse

W = Path(sys.argv[1])
SNAP = json.loads((W / "snap" / "api_snapshot.json").read_text(encoding="utf-8"))
PERIOD = SNAP["period"]
REPORTS = SNAP["reports"]

# ---------------------------------------------------------------- payroll
payroll = FastAPI()
subs: dict[str, dict] = {}
hits = itertools.count()


def need_key(k):
    return None if k == "assess-7f3c9a" else JSONResponse({"error": "UNAUTHORIZED"}, 401)


@payroll.get("/v1/health")
def health():
    return {"status": "ok"}


@payroll.get("/v1/codes")
def codes(x_api_key: str = Header(None)):
    return need_key(x_api_key) or {"codes": SNAP["payroll_codes"]}


@payroll.get("/v1/employees")
def employees(page: int = 1, page_size: int = 25, x_api_key: str = Header(None)):
    if (r := need_key(x_api_key)):
        return r
    rows = SNAP["payroll_employees"]
    return {"data": rows[(page - 1) * page_size: page * page_size], "page": page, "page_size": page_size, "total": len(rows)}


@payroll.post("/v1/absences")
async def post_absence(req: Request, x_api_key: str = Header(None)):
    if (r := need_key(x_api_key)):
        return r
    if next(hits) == 3:  # one processing window, as the docs warn
        return JSONResponse({"error": "UNAVAILABLE"}, 503)
    b = await req.json()
    if not str(b.get("date", "")).startswith(PERIOD):
        return JSONResponse({"error": "PERIOD_CLOSED"}, 422)
    if b.get("code") not in {c["code"] for c in SNAP["payroll_codes"]}:
        return JSONResponse({"error": "INVALID_CODE"}, 422)
    if not (0 < float(b.get("hours", 0)) <= 12):
        return JSONResponse({"error": "INVALID_HOURS"}, 422)
    sid = "SUB-" + secrets.token_hex(5).upper()
    subs[sid] = {**b, "submission_id": sid, "status": "RECEIVED"}
    return JSONResponse({"submission_id": sid, "status": "RECEIVED"}, 202)


@payroll.get("/v1/absences/{sid}")
def get_absence(sid: str, x_api_key: str = Header(None)):
    return need_key(x_api_key) or subs.get(sid) or JSONResponse({"error": "NOT_FOUND"}, 404)


@payroll.get("/v1/absences")
def list_absences(employee_id: int | None = None, date: str | None = None, status: str | None = None,
                  page: int = 1, page_size: int = 50, x_api_key: str = Header(None)):
    if (r := need_key(x_api_key)):
        return r
    rows = [s for s in subs.values() if (employee_id is None or s["employee_id"] == employee_id)
            and (date is None or s["date"] == date) and (status is None or s["status"] == status)]
    return {"absences": rows[(page - 1) * page_size: page * page_size], "page": page, "page_size": page_size, "total": len(rows)}


@payroll.delete("/v1/absences/{sid}")
def void(sid: str, x_api_key: str = Header(None)):
    if (r := need_key(x_api_key)):
        return r
    return {"submission_id": sid, "status": "VOIDED"} if subs.pop(sid, None) else JSONResponse({"error": "NOT_FOUND"}, 404)


@payroll.post("/v1/admin/reset")
def reset():
    subs.clear()
    return {"status": "reset"}


@payroll.get("/_dump")
def dump():
    return list(subs.values())


# ---------------------------------------------------------------- dispatch
dispatch = FastAPI()
tokens: dict[str, float] = {}
calls = itertools.count()


@dispatch.post("/oauth/token")
async def token(req: Request):
    form = dict(x.split("=", 1) for x in (await req.body()).decode().split("&") if "=" in x)
    if form.get("client_id") != "me-assess" or form.get("client_secret") != "d1sp4tch-s3cret":
        return JSONResponse({"error": "invalid_client"}, 401)
    t = secrets.token_hex(8)
    tokens[t] = time.time() + 300
    return {"access_token": t, "token_type": "Bearer", "expires_in": 300}


def authed(authorization):
    t = (authorization or "").removeprefix("Bearer ")
    if tokens.get(t, 0) < time.time():
        return JSONResponse({"error": "invalid_token"}, 401)
    if next(calls) == 2:
        return JSONResponse({"error": "rate_limited"}, 429, headers={"Retry-After": "1"})
    return None


def page(rows, limit, cursor):
    start = int(cursor or 0)
    limit = max(1, min(50, limit))
    nxt = start + limit
    return {"data": rows[start:nxt], "next_cursor": str(nxt) if nxt < len(rows) else None}


@dispatch.get("/v2/sites")
def sites(limit: int = 50, cursor: str | None = None, authorization: str = Header(None)):
    return authed(authorization) or page(SNAP["dispatch_sites"], limit, cursor)


@dispatch.get("/v2/workers")
def workers(limit: int = 50, cursor: str | None = None, authorization: str = Header(None)):
    return authed(authorization) or page(SNAP["dispatch_workers"], limit, cursor)


@dispatch.get("/v2/postings")
def postings(limit: int = 50, cursor: str | None = None, site_id: str | None = None, status: str | None = None,
             updated_since: str | None = None, authorization: str = Header(None)):
    rows = [p for p in SNAP["postings"] if (site_id is None or p["site_id"] == site_id)
            and (status is None or p["status"] == status) and (updated_since is None or p["updated_at"] >= updated_since)]
    return authed(authorization) or page(rows, limit, cursor)


# ---------------------------------------------------------------- finance
finance = FastAPI()
jobs: dict[str, dict] = {}


def basic(authorization):
    ok = "Basic " + base64.b64encode(b"svc_assess:Q4-close!").decode()
    return None if authorization == ok else JSONResponse({"faultcode": "AUTH-001", "faultstring": "Unauthorized"}, 401)


@finance.get("/api/v1/entities")
def entities(authorization: str = Header(None)):
    return basic(authorization) or {"items": SNAP["entities"]}


@finance.get("/api/v1/customers")
def customers(offset: int = 0, limit: int = 100, entity_code: str | None = None, authorization: str = Header(None)):
    rows = [c for c in SNAP["customers"] if entity_code is None or c["entity_code"] == entity_code]
    return basic(authorization) or {"items": rows[offset: offset + min(limit, 100)], "total": len(rows)}


@finance.get("/api/v1/sites")
def fsites(authorization: str = Header(None)):
    return basic(authorization) or {"items": SNAP["finance_sites"]}


@finance.post("/api/v1/reports")
async def submit(req: Request, authorization: str = Header(None)):
    if (r := basic(authorization)):
        return r
    b = await req.json()
    jid = "J-" + secrets.token_hex(4)
    key = f"{b.get('report_code')}/{b.get('entity_code')}/{b.get('period')}"
    if key not in REPORTS:
        return JSONResponse({"faultcode": "RPT-020", "faultstring": f"No data for period {b.get('period')}"}, 404)
    jobs[jid] = {"key": key, "polls": 0, "failed_once": key.startswith("GL_LABOR") and not any(
        j["key"] == key for j in jobs.values())}
    return JSONResponse({"job_id": jid, "status": "QUEUED"}, 202)


@finance.get("/api/v1/reports/{jid}")
def status(jid: str, authorization: str = Header(None)):
    if (r := basic(authorization)):
        return r
    j = jobs.get(jid)
    if j is None:
        return JSONResponse({"faultcode": "RPT-404", "faultstring": "No such job"}, 404)
    j["polls"] += 1
    if j["polls"] < 2:
        return {"job_id": jid, "status": "RUNNING"}
    if j["failed_once"]:  # the first GL job fails, as the docs warn; a resubmission works
        return {"job_id": jid, "status": "FAILED", "error": "Report engine timeout"}
    if j["key"] not in REPORTS:
        return JSONResponse({"faultcode": "RPT-020", "faultstring": f"No data for period {j['key'].split('/')[-1]}"}, 404)
    return {"job_id": jid, "status": "COMPLETE", "file_url": f"/api/v1/reports/{jid}/file"}


@finance.get("/api/v1/reports/{jid}/file")
def file(jid: str, authorization: str = Header(None)):
    return basic(authorization) or PlainTextResponse(REPORTS[jobs[jid]["key"]])


for app, port in ((payroll, 9081), (dispatch, 9082), (finance, 9083)):
    threading.Thread(target=uvicorn.run, args=(app,), kwargs={"host": "127.0.0.1", "port": port, "log_level": "warning"},
                     daemon=True).start()
print("serving", PERIOD, flush=True)
while True:
    time.sleep(3600)
