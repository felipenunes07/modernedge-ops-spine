"""Read-only shortcuts for two screen questions with a deterministic answer."""
from decimal import Decimal

from fastapi import HTTPException

from .run_control import recorded_run


def run_record(run_id):
    if not isinstance(run_id, str):
        return None
    try:
        run = recorded_run(run_id)
    except HTTPException as exc:
        if exc.status_code == 404:
            return None
        raise
    if not run:
        return None
    fields = ("period", "status", "trigger", "started_at", "finished_at", "payroll_mode", "payroll", "counters", "summary")
    return {"source": "pipeline_run", "ref": run_id, "data": {k: run.get(k) for k in fields}}


def reply(text, refs=()):
    return {"answerable": bool(refs), "answer": text, "citations": list(refs), "rejected_citations": [],
            "queries": [], "method": "record_lookup"}


def payroll_receipts(screen):
    run_id = screen.scope.get("runs", {}).get("run_id")
    record = run_record(run_id)
    if not record:
        return reply("Select a recorded execution to inspect its payroll receipts.")
    data = record["data"]
    counts = data["payroll"] or {}
    if counts.get("confirmed_posted") is None or counts.get("distinct_receipts") is None or data["status"] != "succeeded":
        return reply("This execution has no completed payroll receipt audit.")
    ref = {"source": record["source"], "ref": run_id}
    posted = f"{counts['confirmed_posted']} posted receipts"
    distinct = f"{counts['distinct_receipts']} distinct"
    attempts = f"{counts.get('post', 0)} POST attempts"
    existing = f"{counts.get('exists', 0) + counts.get('adopted_existing', 0)} existing submissions"
    text = f"Execution {run_id} confirmed {posted} ({distinct}). It made {attempts} and matched {existing}."
    values = [{"text": phrase, "context": text, "refs": [ref]} for phrase in (posted, distinct, attempts, existing)]
    return {**reply(text, [ref]), "verified_values": values}


def unbilled_postings(screen, query):
    scope = screen.scope.get("billing", {})
    if scope.get("filter") not in ("all", "unbilled"):
        return reply("Select Awaiting invoice or All shifts to trace unbilled coverage.")
    if scope.get("search_active") and scope.get("ids_limited"):
        return reply("Narrow the search to see the complete set of contributing postings.")
    site = scope.get("building")
    ids = scope.get("matching_posting_ids", []) if scope.get("search_active") else None
    if (site is not None and not isinstance(site, str)) or (ids is not None and not isinstance(ids, list)):
        return reply("Select a building or refresh the coverage register.")
    rows = query("""SELECT c.posting_id,c.date,c.billable,s.ref FROM coverage c
                    LEFT JOIN source_record s ON s.source='dispatch_posting' AND s.ref=c.posting_id
                    LEFT JOIN building b ON b.name=c.building
                    WHERE c.status='FILLED' AND (b.coverage_billable OR c.billable IS NOT NULL) AND c.invoice_ref IS NULL
                      AND (SELECT period FROM run ORDER BY id DESC LIMIT 1)=%s
                      AND (%s::text IS NULL OR c.building=%s)
                      AND (%s::text[] IS NULL OR c.posting_id=ANY(%s::text[]))
                    ORDER BY c.billable DESC,c.posting_id""", [screen.period, site, site, ids, ids])
    if not rows:
        return reply("There are no priced, unbilled postings to cite for this period and selection.")
    if any(r["ref"] is None for r in rows):
        return reply("Some dispatch source records are unavailable for these shifts.")
    unpriced = [row for row in rows if row["billable"] is None]
    if unpriced:
        refs = [{"source": "dispatch_posting", "ref": row["ref"]} for row in unpriced[:15]]
        return reply(f"{len(unpriced)} unbilled posting(s) have incomplete pricing. The total is pending.", refs)
    total = sum(Decimal(str(row["billable"])) for row in rows)
    lines = [f"{site or 'All buildings'} has ${total:,.2f} in unbilled coverage across {len(rows)} priced shifts.",
             "", "| Posting | Shift date | Contract charge |", "| --- | --- | --- |"]
    refs = [{"source": "dispatch_posting", "ref": row["ref"]} for row in rows[:15]]
    values = []
    for row, ref in zip(rows, refs):
        amount = f"${row['billable']:,.2f}"
        entry = f"{row['posting_id']} | {row['date']} | {amount}"
        lines.append(f"| {entry} |")
        values.append({"text": amount, "context": entry, "refs": [ref]})
    if len(rows) > 15:
        lines.append(f"\nThe table lists the 15 largest charges out of {len(rows)}.")
    else:
        values.extend({"text": text, "context": lines[0], "refs": refs}
                      for text in (f"${total:,.2f}", f"{len(rows)} priced shifts"))
    return {**reply("\n".join(lines), refs), "verified_values": values}
