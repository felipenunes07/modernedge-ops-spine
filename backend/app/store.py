"""Postgres: every source record as ingested, the resolved entities, and the run's results.

`source_record` holds one row per input record (roster row, punch, call-out, chat message, posting,
invoice line, GL line, AR document, contract building, PAF) keyed by (source, ref). Every figure
the API serves carries the (source, ref) keys it was computed from, so the interface can open them.

Each run replaces the derived tables in one transaction. Review decisions made by a person and the
payroll audit log are appended and survive re-runs.
"""

import json
from dataclasses import asdict
from datetime import date, datetime, timedelta
from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb

from .attendance import DISPATCH_SHIFT, on_site
from .kpis import weekdays
from . import run_events
from .run_operations import SCHEMA as EXECUTION_SCHEMA

SCHEMA = """
CREATE TABLE IF NOT EXISTS run (
  id serial PRIMARY KEY, finished_at timestamptz DEFAULT now(), period text, summary jsonb);
CREATE TABLE IF NOT EXISTS close_action (
  period text, task_key text, state text NOT NULL, note text NOT NULL, updated_at timestamptz DEFAULT now(),
  PRIMARY KEY(period, task_key));
CREATE TABLE IF NOT EXISTS source_record (
  source text, ref text, data jsonb, PRIMARY KEY (source, ref));
CREATE TABLE IF NOT EXISTS building (
  name text PRIMARY KEY, client text, contractor text, department text, pricing text, markup numeric,
  fixed_fee numeric, coverage_billable boolean, backup_template text, day_posts int, night_posts int,
  hr_codes text[], dispatch_sites text[], finance_sites text[], ta_sites text[], contract text);
CREATE TABLE IF NOT EXISTS employee (
  id text PRIMARY KEY, name text, job_class text, union_member boolean, employment_type text, shift text,
  hire_date date, termination_date date, home_building text, payroll_id int, payroll_status text,
  worker_ids text[], home_changes jsonb);
CREATE TABLE IF NOT EXISTS absence (
  id serial PRIMARY KEY, source text, source_ref text, employee_id text, employee_name text, payroll_id int,
  date date, shift text, building text, kind text, code text, rule text, decision text, submission_id text,
  final_status text, reason text, confidence numeric, received_at timestamp, received_basis text,
  message text, summary text, notes jsonb, duplicates jsonb, posting_id text);
ALTER TABLE absence ADD COLUMN IF NOT EXISTS review_token uuid NOT NULL DEFAULT gen_random_uuid();
CREATE TABLE IF NOT EXISTS coverage (
  posting_id text PRIMARY KEY, building text, date date, shift text, reason text, status text,
  absent_text text, absent_employee_id text, position text, worker_id text, covering_employee_id text,
  covering_name text, fill_type text, base_rate numeric, burden numeric, overtime_dollars numeric,
  billable numeric, invoice_ref text, invoiced_amount numeric, on_site_in timestamp, on_site_out timestamp,
  backup_note text);
CREATE TABLE IF NOT EXISTS invoice_line (
  ref text PRIMARY KEY, entity text, invoice text, invoice_date date, customer text, service_period text,
  site text, building text, type text, service_date date, description text, amount numeric, posting_ref text);
CREATE TABLE IF NOT EXISTS gl_line (
  ref text PRIMARY KEY, entity text, dept text, building text, account text, account_name text,
  week_ending date, amount numeric);
CREATE TABLE IF NOT EXISTS ar_item (
  doc_no text, entity text, customer text, doc_type text, doc_date date, due_date date, open_amount numeric,
  days_past_due int, bucket text, PRIMARY KEY (entity, doc_no));
CREATE TABLE IF NOT EXISTS kpi (building text PRIMARY KEY, figures jsonb, refs jsonb);
CREATE TABLE IF NOT EXISTS ar_bucket (bucket text PRIMARY KEY, open_amount numeric, position int, refs jsonb);
CREATE TABLE IF NOT EXISTS client (
  name text PRIMARY KEY, contractor text, entity_code text, buildings text[], erp_customers text[]);
CREATE TABLE IF NOT EXISTS department (code text PRIMARY KEY, building text, entities text[], gl_total numeric);
CREATE TABLE IF NOT EXISTS exception (
  id serial PRIMARY KEY, source text, record_ref text, issue text, action_taken text, confidence numeric);
CREATE TABLE IF NOT EXISTS tie (id serial PRIMARY KEY, data jsonb);
CREATE TABLE IF NOT EXISTS shift_roster (
  building text, date date, shift text, contracted int, employee_id text, employee_name text, role text,
  status text, clock_in timestamp, clock_out timestamp, code text, why text, posting_id text, refs jsonb);
CREATE TABLE IF NOT EXISTS review_action (
  id serial PRIMARY KEY, at timestamptz DEFAULT now(), source text, source_ref text, date date,
  action text, code text, note text, submission_id text, result text);
CREATE TABLE IF NOT EXISTS audit_log (id serial PRIMARY KEY, at timestamptz DEFAULT now(), data jsonb);
ALTER TABLE coverage ADD COLUMN IF NOT EXISTS backup_note text;
ALTER TABLE absence ADD COLUMN IF NOT EXISTS notice_scenarios jsonb;
ALTER TABLE ar_bucket ADD COLUMN IF NOT EXISTS refs jsonb;
ALTER TABLE review_action ADD COLUMN IF NOT EXISTS employee_id text;
ALTER TABLE review_action ADD COLUMN IF NOT EXISTS message_sha text;
CREATE INDEX IF NOT EXISTS shift_roster_idx ON shift_roster (building, date, shift);
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'spine_reader') THEN CREATE ROLE spine_reader NOLOGIN; END IF;
END $$;
"""

# what the chatbot's model-written SQL may read: the run's tables, nothing else
READER_TABLES = ["source_record", "building", "client", "department", "employee", "absence", "coverage",
                 "invoice_line", "gl_line", "ar_item", "kpi", "ar_bucket", "exception", "tie", "shift_roster"]

DERIVED = ["source_record", "building", "client", "department", "employee", "absence", "coverage", "invoice_line", "gl_line", "ar_item",
           "kpi", "ar_bucket", "exception", "tie", "shift_roster"]


def _j(value):
    """JSON-safe copy of dataclasses, dates and decimals."""
    return json.loads(json.dumps(value, default=lambda o: str(o) if isinstance(o, (Decimal, date, datetime))
                                 else asdict(o) if hasattr(o, "__dataclass_fields__") else str(o)))


class Store:
    def __init__(self, url: str):
        self.url = url
        with self.connect() as c:
            c.execute(SCHEMA + EXECUTION_SCHEMA)
            c.execute("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM spine_reader")
            c.execute("GRANT USAGE ON SCHEMA public TO spine_reader")
            c.execute("GRANT SELECT ON " + ", ".join(READER_TABLES) + " TO spine_reader")
            c.execute("GRANT spine_reader TO CURRENT_USER")

    def connect(self):
        return psycopg.connect(self.url, autocommit=False)

    def review_decisions(self) -> dict[tuple[str, str, str, str, str], dict]:
        """The latest review decision per absence (source, source_ref, date, employee, message digest), re-applied by
        every run. A decision recorded without the message digest cannot be matched to a message and is not applied."""
        with self.connect() as c:
            rows = c.execute("SELECT DISTINCT ON (source, source_ref, date, employee_id, message_sha) source, source_ref, "
                             "date, coalesce(employee_id, ''), message_sha, action, code, note FROM review_action "
                             "WHERE message_sha IS NOT NULL AND (action = 'reject' OR (action = 'approve' "
                             "AND split_part(result, ' ', 1) = 'written' "
                             "AND NOT starts_with(result, 'written (payroll rejected:'))) "
                             "ORDER BY source, source_ref, date, employee_id, message_sha, at DESC, id DESC").fetchall()
        return {(r[0], r[1], r[2].isoformat() if r[2] else "", r[3], r[4]): {"action": r[5], "code": r[6], "note": r[7]}
                for r in rows}

    def audit(self, rec: dict) -> None:
        with self.connect() as c:
            c.execute("INSERT INTO audit_log (data) VALUES (%s)", [Jsonb(_j(rec))])

    def save(self, r) -> None:
        with self.connect() as c, c.cursor() as cur:
            cur.execute("TRUNCATE " + ", ".join(DERIVED) + " RESTART IDENTITY")
            cur.executemany("INSERT INTO source_record VALUES (%s, %s, %s)",
                            [(s, ref, Jsonb(_j(d))) for s, ref, d in unique_keys(source_records(r))])
            self._entities(cur, r)
            self._results(cur, r)
            cur.executemany(
                "INSERT INTO shift_roster VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [(*row[:-1], Jsonb(row[-1])) for row in shift_roster(r)])
            written = sum(1 for s in r.submissions if s.decision == "written")
            summary = {
                "absences": len(r.submissions), "written": written,
                "held": sum(s.decision == "held_for_review" for s in r.submissions),
                "rejected": sum(s.decision == "rejected" for s in r.submissions),
                "exceptions": len(r.exceptions.rows), "payroll_mode": r.settings.payroll_mode,
                "ties_ok": all(t.ok for t in r.ties if t.exact)}
            cur.execute("INSERT INTO run (period, summary) VALUES (%s, %s) RETURNING id",
                        [r.settings.period, Jsonb(summary)])
            snapshot_id = cur.fetchone()[0]
            if attempt := run_events.active.get():
                attempt.publish(cur, r, snapshot_id, summary)

    def _entities(self, cur, r) -> None:
        end = r.settings.period_end
        for b in r.buildings.values():
            t = b.terms
            day, night = t.posts_on(end)
            cur.execute("INSERT INTO building VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", [
                b.name, b.client, b.contractor, b.department, t.pricing, t.markup_on(end), t.fixed_fee,
                t.coverage_billable, t.backup_template, day, night, sorted(b.hr_codes), sorted(b.dispatch_site_ids),
                sorted(b.finance_sites), sorted(b.ta_sites), t.source])
        for e in r.employees.values():
            cur.execute("INSERT INTO employee VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", [
                e.id, e.name, e.hr.job_class, e.hr.union_member, e.hr.employment_type, e.hr.shift,
                e.hire_date if e.hire_date != date.min else None, e.termination_date, e.home_building(end),
                e.payroll_id, e.payroll_status, sorted(e.worker_ids),
                Jsonb(_j([{"effective": c.effective if c.effective != date.min else None, "building": c.building,
                           "source": c.source} for c in e.home_changes]))])
        for cl in r.clients.values():
            cur.execute("INSERT INTO client VALUES (%s,%s,%s,%s,%s)", [
                cl.name, cl.contractor, cl.entity_code, cl.buildings, sorted(f"{e}/{n}" for e, n in cl.customers)])
        for d in r.departments.values():
            cur.execute("INSERT INTO department VALUES (%s,%s,%s,%s)", [d.code, d.building, sorted(d.entities), d.gl_total])
        dept_building = {code: d.building for code, d in r.departments.items()}
        names = list(r.buildings)
        from .names import match_building
        cur.executemany("INSERT INTO invoice_line VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", [
            (l.ref, l.entity, l.invoice, l.invoice_date, l.customer, l.service_period, l.site,
             match_building(l.site, names)[0], l.type, l.service_date, l.description, l.amount, l.posting_ref)
            for l in r.invoice_lines])
        cur.executemany("INSERT INTO gl_line VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", [
            (g.ref, g.entity, g.dept, dept_building.get(g.dept), g.account, g.account_name, g.week_ending, g.amount)
            for g in r.gl_lines])

    def _results(self, cur, r) -> None:
        for s in r.submissions:
            ev = s.event
            cur.execute("""INSERT INTO absence (source, source_ref, employee_id, employee_name, payroll_id, date,
                shift, building, kind, code, rule, decision, submission_id, final_status, reason, confidence,
                received_at, received_basis, message, summary, notes, duplicates, posting_id, notice_scenarios)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", [
                ev.message.source, ev.message.ref, ev.employee.id if ev.employee else None,
                ev.employee.name if ev.employee else None,
                ev.employee.payroll_id if ev.employee else None, ev.date, ev.shift, ev.building, ev.kind,
                ev.coded.code if ev.coded else None, ev.coded.rule if ev.coded else None, s.decision,
                s.submission_id or None, s.final_status or None, s.reason, ev.confidence, ev.received_at,
                ev.message.received_basis, ev.message.text, ev.extraction.english_summary if ev.extraction else None,
                Jsonb(ev.notes), Jsonb([[m.source, m.ref] for m in ev.duplicates]), ev.corroborating_posting,
                Jsonb(ev.notice_scenarios) if ev.notice_scenarios else None])
        notes_dir = r.settings.output_dir / "backup_notes"
        for c in r.coverage:
            note = notes_dir / f"{c.id}.txt"
            cur.execute("INSERT INTO coverage VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", [
                c.id, c.building, c.date, c.shift, c.reason, c.status, c.absent_text,
                c.absent.id if c.absent else None, c.absent.hr.job_class if c.absent else None, c.worker_id,
                c.covering.id if c.covering else None, c.covering.name if c.covering else None, c.fill_type,
                c.base_rate, c.burden, c.overtime_dollars, c.billable,
                c.invoice_line.ref if c.invoice_line else None, c.invoice_line.amount if c.invoice_line else None,
                c.on_site[0], c.on_site[1], note.read_text(encoding="utf-8") if note.exists() else None])
        for it in r.ar_items:
            cur.execute("INSERT INTO ar_item VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", [
                it.doc.doc_no, it.doc.entity, it.doc.customer, it.doc.doc_type, it.doc.doc_date, it.doc.due_date,
                it.open_amount, it.days, it.bucket])
        for i, (b, amt) in enumerate(r.ar_totals.items()):
            refs = [{"source": "ar_document", "ref": f"{it.doc.entity}/{it.doc.doc_no}"} for it in r.ar_items if it.bucket == b]
            cur.execute("INSERT INTO ar_bucket VALUES (%s,%s,%s,%s)", [b, amt, i, Jsonb(refs)])
        for name, k in r.kpis.items():
            cur.execute("INSERT INTO kpi VALUES (%s,%s,%s)", [name, Jsonb(k.row()), Jsonb(kpi_refs(k))])
        cur.executemany("INSERT INTO exception (source, record_ref, issue, action_taken, confidence) "
                        "VALUES (%s,%s,%s,%s,%s)",
                        [(e.source, e.record_ref, e.issue, e.action_taken, e.confidence) for e in r.exceptions.rows])
        cur.executemany("INSERT INTO tie (data) VALUES (%s)", [(Jsonb(_j(t.row())),) for t in r.ties])


def link_rate_inputs(refs):
    """Percentage measures use the same source records as their underlying operands."""
    if "gross_margin" in refs:
        refs["gross_margin_pct"] = refs["gross_margin"]
    if "callout_shifts" in refs and "scheduled_shifts" in refs:
        refs["callout_rate"] = refs["callout_shifts"] + refs["scheduled_shifts"]
    return refs


def kpi_refs(k) -> dict:
    """Every KPI figure -> the (source, ref) records it was computed from."""
    def as_refs(items, source=None):
        out = []
        for x in items:
            if source:
                out.append({"source": source, "ref": x})
            else:  # "reception_log:12" / "area_manager_chat:2026-10-07 09:47:00"
                s, _, ref = x.partition(":")
                out.append({"source": s, "ref": ref})
        return out
    refs = k.refs
    return link_rate_inputs({
        "contracted_headcount": [{"source": "contract", "ref": k.building}],
        "active_headcount": as_refs(refs.get("active_headcount", []), "employee"),
        "headcount_variance": [{"source": "contract", "ref": k.building}]
        + as_refs(refs.get("active_headcount", []), "employee"),
        "scheduled_shifts": as_refs(refs.get("scheduled_shifts", []), "employee"),
        "callout_shifts": as_refs(refs.get("callout_shifts", [])),
        "fill_rate": as_refs(refs.get("fill_rate", []), "dispatch_posting"),
        "overtime_hours": as_refs(refs.get("overtime_hours", []), "dispatch_posting"),
        "overtime_dollars": as_refs(refs.get("overtime_hours", []), "dispatch_posting"),
        "revenue": as_refs(refs.get("revenue", []), "invoice_line"),
        "labor_cost": as_refs(refs.get("labor_cost", []), "gl_line"),
        "gross_margin": as_refs(refs.get("revenue", []), "invoice_line") + as_refs(refs.get("labor_cost", []), "gl_line"),
        "unbilled_coverage_count": as_refs(refs.get("unbilled_coverage", []), "dispatch_posting"),
        "unbilled_coverage_dollars": as_refs(refs.get("unbilled_coverage", []), "dispatch_posting"),
    })


def unique_keys(records):
    """Two records with the same (source, ref), e.g. two chat messages in the same second, both stay:
    the second becomes ref#2, so nothing the run read is lost."""
    seen: dict[tuple, int] = {}
    for source, ref, data in records:
        n = seen.get((source, ref), 0) + 1
        seen[(source, ref)] = n
        yield source, ref if n == 1 else f"{ref}#{n}", data


def source_records(r):
    """(source, ref, data) for every input record, as it was read."""
    s = r.settings
    for e in r.employees.values():
        yield "employee", e.id, {**asdict(e.hr), "resolved_home_building": e.home_building(s.period_end)}
    for p in r.punches:
        yield "punch", p.ref, asdict(p)
    for m in r.messages:
        yield m.source, m.ref, {"channel": m.channel, "posted_at": m.posted_at, "received_at": m.received_at,
                                "received_basis": m.received_basis, "caller": m.caller, "text": m.text}
    for ev in r.events:
        if ev.extraction:
            yield f"{ev.message.source}_extraction", ev.message.ref, ev.extraction.model_dump()
    if r.snapshot:
        for p in r.snapshot.postings:
            yield "dispatch_posting", p["posting_id"], p
        for w in r.snapshot.dispatch_workers:
            yield "dispatch_worker", w["worker_id"], w
        for p in r.snapshot.payroll_employees:
            yield "payroll_employee", str(p["employee_id"]), p
    for l in r.invoice_lines:
        yield "invoice_line", l.ref, asdict(l)
    for g in r.gl_lines:
        yield "gl_line", g.ref, asdict(g)
    for it in r.ar_items:
        yield "ar_document", f"{it.doc.entity}/{it.doc.doc_no}", asdict(it.doc)
    for b in r.buildings.values():
        t = b.terms
        yield "contract", b.name, {**{k: v for k, v in asdict(t).items()},
                                   "posts_on_period_end": t.posts_on(s.period_end)}
    for row in r.budget:
        yield "labor_budget", row.ref, asdict(row)
    for name, paf in r.pafs:
        yield "paf", name, paf.model_dump()
    for code, site in r.ta_site_codes.items():
        yield "ta_site_code", code, {"site_code": code, "site_name": site}
    if r.snapshot:
        for e in r.snapshot.entities:
            yield "finance_entity", e["entity_code"], e
        for c in r.snapshot.customers:
            yield "finance_customer", f"{c['entity_code']}/{c['customer_no']}", c
        for f in r.snapshot.finance_sites:
            yield "finance_site", f["site_name"], f
        for d in r.snapshot.dispatch_sites:
            yield "dispatch_site", d["site_id"], d
        for c in r.snapshot.payroll_codes:
            yield "payroll_code", c["code"], c
    from .contracts import pdf_text
    for path in sorted((s.data_dir / "contracts").glob("*.pdf")):
        try:
            text = pdf_text(path)
        except Exception:  # noqa: BLE001 - reported by load_contracts; the record keeps the file name only
            text = ""
        yield "contract_document", path.name, {"file": path.name, "text": text}
    for row in r.exceptions.rows:
        yield "exception", f"{row.source}|{row.record_ref}|{row.issue}"[:400], asdict(row)


def shift_roster(r):
    """Who was assigned, in, out and why, and who covered, for every building, weekday and shift."""
    s = r.settings
    punches_by_emp: dict[str, list] = {}
    for p in r.punches:
        e = r.badges.get(p.badge)
        if e:
            punches_by_emp.setdefault(e.id, []).append(p)
    absences = {(ev.employee.id, ev.date): ev for ev in r.events if ev.employee and ev.date and not ev.rejected}
    subs = {id(sub.event): sub for sub in r.submissions}
    cov_by_key: dict[tuple, list] = {}
    for c in r.coverage:
        if c.building and c.status != "CANCELLED":
            cov_by_key.setdefault((c.building, c.date, DISPATCH_SHIFT[c.shift]), []).append(c)

    def attendance(emp_id, b, d, shift):
        return on_site(punches_by_emp.get(emp_id, []), b.ta_sites, d, shift)

    unrostered: dict[tuple, list] = {}
    for e, bname, d, shift, p, kind, _why in r.unrostered:
        unrostered.setdefault((bname, d, shift), []).append((e, p, kind))

    for b in r.buildings.values():
        for d in weekdays(s.period_start, s.period_end):
            day_posts, night_posts = b.terms.posts_on(d)
            for shift, contracted in (("DAY", day_posts), ("NIGHT", night_posts)):
                for e in r.employees.values():
                    if not (e.is_permanent and e.employed_on(d) and e.home_building(d) == b.name and e.hr.shift == shift):
                        continue
                    refs = [{"source": "employee", "ref": e.id}]
                    ev = absences.get((e.id, d))
                    if ev:
                        sub = subs.get(id(ev))
                        refs.append({"source": ev.message.source, "ref": ev.message.ref})
                        yield (b.name, d, shift, contracted, e.id, e.name, "assigned", "absent", None, None,
                               ev.coded.code if ev.coded else None,
                               f"{(ev.kind or '').replace('_', ' ').lower()}"
                               + (f", held for review" if sub and sub.decision == "held_for_review" else ""),
                               ev.corroborating_posting, refs)
                        continue
                    planned = [c for c in cov_by_key.get((b.name, d, shift), []) if c.absent is e]
                    if planned:  # out with no call-out on record: dispatch knew (planned vacation)
                        c = planned[0]
                        yield (b.name, d, shift, contracted, e.id, e.name, "assigned", "absent", None, None, None,
                               f"{c.reason.lower()} (dispatch posting)", c.id,
                               refs + [{"source": "dispatch_posting", "ref": c.id}])
                        continue
                    pin, pout = attendance(e.id, b, d, shift)
                    refs += [{"source": "punch", "ref": p.ref} for p in (pin, pout) if p]
                    status = "present" if pin else "no punch"
                    yield (b.name, d, shift, contracted, e.id, e.name, "assigned", status,
                           pin.at if pin else None, pout.at if pout else None, None,
                           None if pin else "no clock-in and no call-out on record", None, refs)
                for e, p, kind in unrostered.get((b.name, d, shift), []):
                    _, pout = attendance(e.id, b, d, shift)
                    yield (b.name, d, shift, contracted, e.id, e.name, "not rostered", "unexpected punch", p.at,
                           pout.at if pout else None, None,
                           "punched in, but not employed on this date" if kind == "not_employed"
                           else "punched in without being scheduled or covering",
                           None, [{"source": "employee", "ref": e.id}, {"source": "punch", "ref": p.ref}])
                for c in cov_by_key.get((b.name, d, shift), []):
                    refs = [{"source": "dispatch_posting", "ref": c.id}]
                    if c.filled and c.covering:
                        pin, pout = attendance(c.covering.id, b, d, shift)
                        refs += [{"source": "punch", "ref": p.ref} for p in (pin, pout) if p]
                        yield (b.name, d, shift, contracted, c.covering.id, c.covering.name, "covering",
                               "overtime" if c.overtime else "replacement", pin.at if pin else None,
                               pout.at if pout else None, None,
                               f"covering {c.absent_text} ({c.reason.lower()})", c.id, refs)
                    else:
                        yield (b.name, d, shift, contracted, None, None, "open post", c.status.lower(), None, None,
                               None, f"no cover for {c.absent_text} ({c.reason.lower()})", c.id, refs)
