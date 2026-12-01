"""One run: collect every source, resolve, decide, write payroll, compute KPIs, write ./output.

collect() talks to the three systems; process() is everything after, and takes the model-backed
reader as a parameter so the whole decision path can run against fixtures in tests.
"""

import csv
import json
import logging
import shutil
from collections import Counter
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from . import callouts as co
from .callouts import message_digest
from . import run_events as observe
from .run_operations import OUTPUTS
from .absence_rules import CodedAbsence
from .clients import ApiError, DispatchClient, FinanceClient, PayrollClient
from .attendance import localize_punches, unrostered_punches
from .config import Settings
from .contracts import load_contracts
from .coverage import attach_punches, backup_note, build_coverage, match_invoices, normalize_postings
from .decisions import write_decisions_log
from .exceptions import ExceptionLog
from .extraction import LlmReader
from .finance_reports import (ar_record_count, merge_invoice_registers, parse_ar_open, parse_gl_labor, parse_invoice_register,
                              register_total)
from .kpis import BUCKETS, KPI_COLUMNS, ar_aging, compute_kpis
from .llm import Llm, LlmUnavailable, ModelServiceUnavailable
from .names import match_building
from .payroll_writer import Audit, PayrollWriter, Submission, event_key
from .resolve import build_employees, resolve_clients, resolve_departments, match_badges, match_payroll, match_workers, resolve_buildings
from .sources import (balances_for_period, read_callout_log_with_issues, read_chat_with_issues, read_labor_budget, read_punches,
                      read_roster)
from .ties import tie_outs

log = logging.getLogger("pipeline")


@dataclass
class ApiSnapshot:
    """Everything read from the three systems in one run, kept as the APIs returned it."""
    period: str
    payroll_employees: list
    payroll_codes: list
    dispatch_sites: list
    dispatch_workers: list
    postings: list
    entities: list
    customers: list
    finance_sites: list
    reports: dict  # "INV_REG/NBS/2026-10" -> report text exactly as printed
    errors: list = field(default_factory=list)

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "api_snapshot.json").write_text(json.dumps(asdict(self), indent=1), encoding="utf-8")

    @classmethod
    def load(cls, folder: Path) -> "ApiSnapshot":
        return cls(**json.loads((folder / "api_snapshot.json").read_text(encoding="utf-8")))


def next_period(period: str) -> str:
    y, m = map(int, period.split("-"))
    return f"{y + (m == 12)}-{m % 12 + 1:02d}"


def collect(s: Settings, payroll: PayrollClient) -> ApiSnapshot:
    dispatch, finance = DispatchClient(s), FinanceClient(s)
    def read_list(name, read):
        observe.input_record(name, "API · JSON")
        try:
            records = read()
        except Exception as exc:
            observe.input_record(name, "API · JSON", issues=["Read failed: " + type(exc).__name__])
            raise
        observe.input_record(name, "API · JSON", len(records), 0)
        return records

    def report(code, ent, period):
        name = f"{code}/{ent}/{period}"
        observe.input_record(name, "Finance report")
        try:
            return finance.report(code, ent, period)
        except ApiError as exc:
            observe.input_record(name, "Finance report", issues=[f"Finance report unavailable (HTTP {exc.status})"])
            raise

    entities = read_list("Finance entities", finance.entities)
    reports, errors = {}, []
    for ent in [e["entity_code"] for e in entities]:
        for code in ("INV_REG", "AR_OPEN", "GL_LABOR"):
            reports[f"{code}/{ent}/{s.period}"] = report(code, ent, s.period)
        # coverage worked this period can be invoiced in the next one; it is then not unbilled
        try:
            reports[f"INV_REG/{ent}/{next_period(s.period)}"] = report("INV_REG", ent, next_period(s.period))
        except ApiError as e:
            if "no data for period" not in str(e).lower():
                errors.append(f"INV_REG/{ent}/{next_period(s.period)}: {e}")
    return ApiSnapshot(
        period=s.period,
        payroll_employees=read_list("Payroll employees", payroll.employees),
        payroll_codes=read_list("Payroll codes", payroll.codes),
        dispatch_sites=read_list("Dispatch sites", dispatch.sites),
        dispatch_workers=read_list("Dispatch workers", dispatch.workers),
        postings=read_list("Dispatch postings", dispatch.postings),
        entities=entities,
        customers=read_list("Finance customers", finance.customers),
        finance_sites=read_list("Finance sites", finance.sites),
        reports=reports,
        errors=errors,
    )


@dataclass
class RunResult:
    settings: Settings
    buildings: dict
    employees: dict
    events: list
    submissions: list
    coverage: list
    kpis: dict
    ar_totals: dict
    ar_items: list
    invoice_lines: list
    gl_lines: list
    punches: list
    badges: dict
    exceptions: ExceptionLog
    wages: object = None
    ties: list = field(default_factory=list)
    messages: list = field(default_factory=list)
    snapshot: ApiSnapshot | None = None
    terms: list = field(default_factory=list)
    unrostered: list = field(default_factory=list)
    clients: dict = field(default_factory=dict)
    departments: dict = field(default_factory=dict)
    pafs: list = field(default_factory=list)
    budget: list = field(default_factory=list)
    ta_site_codes: dict = field(default_factory=dict)


def derive_period(punches, log_rows=()) -> str:
    """The month most punches fall in (a tie goes to the later month: a night shift's last punch spills into
    the next day, never the previous one); with no punches, the call log's; with neither, PERIOD must be set."""
    for stamps in ([p.at for p in punches], [r.logged_at for r in log_rows]):
        months = Counter(s.strftime("%Y-%m") for s in stamps)
        if months:
            top = max(months.values())
            return max(m for m, n in months.items() if n == top)
    raise RuntimeError("no time-clock punches or call log rows to derive the period from; set PERIOD (YYYY-MM)")


def run(s: Settings, store=None) -> RunResult:
    if store is not None and s.database_url:
        from .run_operations import Attempt
        return Attempt(s, "cli").execute(_run, store)
    return _run(s, store)


def _run(s: Settings, store=None) -> RunResult:
    observe.stage("Determine service period")
    s.output_dir.mkdir(parents=True, exist_ok=True)
    if not s.period:
        object.__setattr__(s, "period", derive_period(read_punches(s.data_dir, [])[0],
                                                      read_callout_log_with_issues(s.data_dir)[0]))
    payroll = PayrollClient(s)
    observe.stage("Collect upstream APIs")
    snap = collect(s, payroll)
    if attempt := observe.active.get():
        attempt.original_snapshot = asdict(snap)
    snap.save(s.raw_dir)
    llm = Llm(s)
    res = process(s, snap, LlmReader(llm), payroll, store)
    log.info("LLM calls this run: %d", llm.calls)
    return res


def _report(snap, kind: str, ent: str, period: str, xlog) -> str | None:
    """A report the finance API did not return is an exception row, not a crash."""
    key = f"{kind}/{ent}/{period}"
    text = snap.reports.get(key)
    if not text or not text.strip():
        observe.input_record(key, "Finance report", 0, None, ["Report not returned"])
        xlog.add(f"{ent}/{kind}", key, f"{kind} report for {ent} {period} not returned by the finance API",
                 "figures from this report left out", 0.0)
        return None
    return text


def _read_report(parse, ent: str, text: str, bad: list[str], xlog, kind: str, period: str) -> list:
    """A report whose header cannot be found is reported and left out."""
    name = f"{kind}/{ent}/{period}"
    fmt = "Finance · CSV invoice register" if kind == "INV_REG" else "Finance · pipe-delimited receivables"
    prior = len(bad)
    observe.input_record(name, fmt)
    try:
        rows = parse(ent, text, bad)
        observe.input_record(name, fmt, len(rows), len(bad)-prior, bad[prior:])
        return rows
    except StopIteration:
        observe.input_record(name, fmt, 0, None, ["Report header not recognised"])
        xlog.add(f"{ent}/{kind}", kind, f"{kind} report for {ent} has no recognisable header row",
                 "report left out; check its layout", 0.0)
        return []


class OutageWatch:
    """Passes every model read through and remembers the first provider failure, wherever it was caught."""

    def __init__(self, reader):
        self._reader = reader
        self.outage: str | None = None

    def __getattr__(self, name):
        attr = getattr(self._reader, name)
        if not callable(attr):
            return attr

        def read(*args, **kwargs):
            try:
                return attr(*args, **kwargs)
            except ModelServiceUnavailable as e:
                self.outage = self.outage or str(e)
                raise
        return read


def process(s: Settings, snap: ApiSnapshot, reader, payroll, store=None) -> RunResult:
    reader = OutageWatch(reader)
    xlog = ExceptionLog()
    out = s.output_dir
    out.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- local files
    observe.stage("Read local source files")
    roster_issues: list[str] = []
    roster = read_roster(s.data_dir, roster_issues)
    for issue in roster_issues:
        ref = issue.split(": ", 1)[0] if issue.startswith("hr_roster.csv:") else "header"
        xlog.add("hr_roster.csv", ref, issue, "continued with those fields blank", 0.0)
    punch_issues: list[str] = []
    punches, ta_codes = read_punches(s.data_dir, punch_issues)
    if not s.period:
        object.__setattr__(s, "period", derive_period(punches, read_callout_log_with_issues(s.data_dir)[0]))
    start, end = s.period_start, s.period_end
    balance_issues: list[str] = []
    roster = balances_for_period(roster, start, balance_issues)
    for issue in balance_issues:
        xlog.add("hr_roster.csv", "balances", issue, "applied as described", 0.5)
    log.info("period %s (%s to %s)", s.period, start, end)
    log_rows, log_issues = read_callout_log_with_issues(s.data_dir)
    chat, chat_issues = read_chat_with_issues(s.data_dir)
    for issue in punch_issues:
        xlog.add("time_attendance", issue.split(": ")[0], f"punch row not readable: {issue}", "punch not used", 0.0)
    for kind, pattern in (("call log", "*.xlsx"), ("chat export", "*.txt")):
        if not any((s.data_dir / "callouts").glob(pattern)):
            xlog.add("callouts", pattern, f"no {kind} file in callouts", "continued without it", 0.0)
    for row, issue in log_issues:
        xlog.add("reception_log", str(row), issue, "row not processed; needs manual entry", 0.0)
    for line, text in chat_issues:
        xlog.add("area_manager_chat", f"line {line}", f"message header not readable: {text[:120]}",
                 "message not processed; needs manual entry", 0.0)
    budget_issues = []
    budget = read_labor_budget(s.data_dir, budget_issues)
    for ref, issue in budget_issues:
        xlog.add("labor_budget", ref, issue, "field excluded from budget comparison; retained other source data", 0.0)
    if not budget and any((s.data_dir / "labor_budget").glob("*.xlsx")):
        xlog.add("labor_budget", "header", "labor budget has no header row starting with 'Building'",
                 "continued without the budget", 0.0)
    terms, wages = load_contracts(s.data_dir / "contracts", end, xlog, reader)

    pafs = []
    for path in sorted((s.data_dir / "hr" / "personnel_action_forms").glob("*.pdf")):
        observe.input_record(path, "PDF · personnel action form")
        try:
            pafs.append((path.name, reader.paf(path)))
            observe.input_record(path, "PDF · personnel action form", 1, 0)
        except LlmUnavailable as e:
            observe.input_record(path, "PDF · personnel action form", 0, 1, [str(e)])
            xlog.add(f"personnel_action_forms/{path.name}", path.name, f"scanned form could not be read: {e}",
                     "form not applied; roster used as is", 0.0)

    # ---------------------------------------------------------------- API data
    observe.stage("Parse API records and finance reports")
    for name, records in (("Payroll employees", snap.payroll_employees), ("Payroll codes", snap.payroll_codes),
                          ("Dispatch sites", snap.dispatch_sites), ("Dispatch workers", snap.dispatch_workers),
                          ("Finance entities", snap.entities), ("Finance customers", snap.customers),
                          ("Finance sites", snap.finance_sites)):
        observe.input_record(name, "API · JSON", len(records), 0)
    for err in snap.errors:
        xlog.add("finance/reports", err.split(":")[0], f"report not available: {err}", "continued without it", 0.5)
    payroll_codes = {str(c["code"]).strip().upper() for c in snap.payroll_codes}
    original_count = len(snap.postings)
    prior_count = len(xlog.rows)
    snap.postings = normalize_postings(snap.postings, xlog)
    observe.input_record("Dispatch postings", "API · JSON", len(snap.postings), original_count - len(snap.postings),
                         [row.issue for row in xlog.rows[prior_count:]])
    invoice_lines, later_lines, ar_docs, gl_lines = [], [], [], []
    for ent in [e["entity_code"] for e in snap.entities]:
        bad: list[str] = []
        if inv_text := _report(snap, "INV_REG", ent, s.period, xlog):
            lines = _read_report(parse_invoice_register, ent, inv_text, bad, xlog, "INV_REG", s.period)
            total = register_total(inv_text)
            if total is not None and sum(l.amount for l in lines) != total:
                xlog.add(f"{ent}/INV_REG", ent, f"parsed lines {sum(l.amount for l in lines)} != report total {total}",
                         "lines used as parsed", 0.3)
            invoice_lines += lines
        if nxt := snap.reports.get(f"INV_REG/{ent}/{next_period(s.period)}"):
            later_lines += _read_report(parse_invoice_register, ent, nxt, bad, xlog, "INV_REG", next_period(s.period))
        if ar_text := _report(snap, "AR_OPEN", ent, s.period, xlog):
            docs = _read_report(lambda _e, t, b: parse_ar_open(t, b), ent, ar_text, bad, xlog, "AR_OPEN", s.period)
            if (n := ar_record_count(ar_text)) is not None and n != len(docs):
                xlog.add(f"{ent}/AR_OPEN", ent, f"parsed {len(docs)} records, report says {n}", "records used as parsed", 0.3)
            ar_docs += docs
        for issue in bad:
            xlog.add(f"{ent}/finance", issue.split(":")[0], f"report row could not be read: {issue}",
                     "row left out; check the report", 0.0)
        if gl_text := _report(snap, "GL_LABOR", ent, s.period, xlog):
            gl = parse_gl_labor(ent, gl_text)
            observe.input_record(f"GL_LABOR/{ent}/{s.period}", "Finance · fixed-width general ledger",
                                 len(gl.lines), len(gl.unparsed), gl.unparsed)
            for row in gl.unparsed:
                xlog.add(f"{ent}/GL_LABOR", row[:60], "GL line looks like data but could not be read",
                         "not counted in labor cost; check the report layout", 0.0)
            for dept, tot in gl.dept_totals.items():
                parsed = sum(l.amount for l in gl.lines if l.dept == dept)
                if parsed != tot:
                    xlog.add(f"{ent}/GL_LABOR", dept, f"parsed {parsed} != department total {tot}", "lines used as parsed", 0.3)
            if gl.entity_total is not None and sum(l.amount for l in gl.lines) != gl.entity_total:
                xlog.add(f"{ent}/GL_LABOR", ent, f"parsed {sum(l.amount for l in gl.lines)} != entity total {gl.entity_total}",
                         "lines used as parsed", 0.3)
            gl_lines += gl.lines
    invoice_lines = merge_invoice_registers(invoice_lines, later_lines, xlog)

    # ---------------------------------------------------------------- resolve
    observe.stage("Resolve employees and buildings")
    buildings = resolve_buildings(terms, roster, budget, punches, pafs, snap.finance_sites, snap.dispatch_sites,
                                  ta_codes, xlog)
    localize_punches(punches, buildings)
    emps = build_employees(roster, buildings, pafs, start, end, xlog)
    match_payroll(emps, snap.payroll_employees, xlog)
    workers = match_workers(emps, snap.dispatch_workers, xlog)
    badges = match_badges(emps, punches, xlog)
    site_building = {sid: b.name for b in buildings.values() for sid in b.dispatch_site_ids}
    check_budget(budget, emps, buildings, wages, xlog)
    clients = resolve_clients(buildings, snap.entities, snap.customers, invoice_lines, xlog)
    departments = resolve_departments(buildings, gl_lines, roster)

    # ---------------------------------------------------------------- call-outs
    observe.stage("Extract and code call-outs")
    postings_idx = co.PostingIndex(snap.postings, site_building, emps, workers)
    messages = co.build_messages(log_rows, chat)
    events = []
    for m in messages:
        try:
            x = reader.callout(m)
        except LlmUnavailable as e:
            why = (f"model service unavailable: {e}; rerun when the model is reachable"
                   if isinstance(e, ModelServiceUnavailable) else f"message could not be read: {e}")
            events.append(co.AbsenceEvent(message=m, extraction=None, employee=None, date=None, shift=None,
                                          kind=None, received_at=m.received_at, confidence=0.0,
                                          hold_reasons=[why]))
            continue
        ev = co.interpret(m, x, emps, buildings, postings_idx, s.review_threshold)
        if ev is None:
            if m.source == "reception_log":  # chat chatter is not worth a row; reception calls are
                xlog.add(m.source, m.ref, f"not an absence: {x.not_absence_reason or x.english_summary}",
                         "excluded from call-outs and payroll", x.confidence)
            continue
        if ev.kind is None and x.absence_type == "VACATION":
            xlog.add(m.source, m.ref, "planned vacation reported as a call-out", "excluded from call-outs and payroll", 0.9)
            continue
        events += co.expand(ev)
    events = co.attach_confirmations(events, xlog)
    events = co.dedupe(events, xlog)
    apply_reviews(events, store.review_decisions() if store else {}, payroll_codes)
    co.code_events(events, (start, end), payroll_codes, {n: b.timezone for n, b in buildings.items()})

    if reader.outage:
        # Balances and roster changes depend on records the model could not read, so no code is final this run.
        for ev in events:
            if not ev.rejected and not ev.held:
                ev.hold_reasons.append(f"not written: the model service failed earlier in this run "
                                       f"({reader.outage}); rerun to write it")
        xlog.add("model", "service", f"model service unavailable: {reader.outage}",
                 "records it could not read are listed as exceptions; no absence written to payroll this run; "
                 "call-out figures leave out unread messages; rerun when the model is reachable", 0.0)

    # ---------------------------------------------------------------- payroll
    observe.stage("Reconcile payroll submissions")
    audit = Audit(out / "payroll_audit.jsonl", store)
    writer = PayrollWriter(payroll, audit, dry_run=s.payroll_mode == "dry-run")
    subs: list[Submission] = []
    for ev in sorted(events, key=lambda e: (e.date or date.max, e.message.source, e.message.ref)):
        if ev.rejected:
            subs.append(Submission(ev, event_key(ev) if ev.date else "", "rejected", reason="; ".join(ev.hold_reasons)))
            continue
        if ev.held or not (ev.employee and ev.date and ev.coded and ev.coded.code):
            reason = "; ".join(ev.hold_reasons) or "incomplete event"
            subs.append(Submission(ev, event_key(ev) if ev.date else "", "held_for_review", reason=reason))
            xlog.add(ev.message.source, ev.message.ref, f"held for review: {reason}",
                     f"proposed code {ev.coded.code if ev.coded else '-'} not written", ev.confidence)
            continue
        sub = Submission(ev, event_key(ev), "written", reason=ev.coded.rule)
        writer.write(sub)
        subs.append(sub)
    if not writer.dry_run and not reader.outage:
        orphans = writer.reconcile(subs)
        if orphans is None:
            xlog.add("payroll", "reconciliation", "payroll could not be read after writing",
                     "duplicate check not done this run; rerun to converge", 0.0)
        for sid in orphans or []:
            xlog.add("payroll", sid, "payroll holds an earlier submission of ours for an absence this run did not write",
                     "left in place; a person should confirm or void it", 0.5)
        writer.settle(subs)
    for sub in subs:
        ev = sub.event
        if sub.decision == "held_for_review" and ev.coded and ev.coded.code and not ev.held:
            xlog.add(ev.message.source, ev.message.ref, f"held at payroll write: {sub.reason}",
                     f"proposed code {ev.coded.code} not written", ev.confidence)
        elif sub.final_status == "REJECTED":
            xlog.add("payroll", sub.submission_id, f"{ev.message.source} {ev.message.ref}: {sub.reason}",
                     "rejected by payroll; needs a person", 0.0)

    # ---------------------------------------------------------------- coverage and finance
    observe.stage("Calculate coverage, KPIs and controls")
    cov = build_coverage(snap.postings, site_building, buildings, workers, emps, wages, (start, end), xlog)
    attach_punches(cov, punches, badges, buildings)
    match_invoices(cov, invoice_lines, buildings, s.period, xlog)
    for c in co.unreported_callouts(cov, events):
        xlog.add("dispatch/postings", c.id,
                 f"dispatch shows a call-out for {c.absent.id} {c.absent.name} on {c.date} with no call-out in the "
                 "reception log or the chat", "absence not in payroll; a person must confirm the reason and code it",
                 0.0)
    unrostered = unrostered_punches(punches, badges, buildings, cov, (start, end))
    for e, b, d, shift, p, _kind, why in unrostered:
        xlog.add("time_attendance", p.ref, why,
                 "shown in the building view; not counted as scheduled or covering", 0.5)
    kpis = compute_kpis(buildings, emps, events, cov, invoice_lines, gl_lines, s.period, start, end, xlog)
    ar_totals, ar_items = ar_aging(ar_docs, end, xlog)

    res = RunResult(s, buildings, emps, events, subs, cov, kpis, ar_totals, ar_items, invoice_lines, gl_lines,
                    punches, badges, xlog, wages=wages, messages=messages, snapshot=snap, terms=terms)
    res.unrostered = unrostered
    res.clients, res.departments, res.pafs, res.budget, res.ta_site_codes = clients, departments, pafs, budget, ta_codes
    res.ties = tie_outs(res)
    observe.stage("Publish outputs and snapshot")
    publish_outputs(res, store)
    return res


def publish_outputs(result, store):
    """Restore the previous scored files if the file swap or database transaction fails."""
    out = result.settings.output_dir
    with TemporaryDirectory(prefix=".publish-", dir=out) as folder:
        stage = Path(folder)
        previous = stage / "previous"
        previous.mkdir()
        write_outputs(replace(result, settings=replace(result.settings, output_dir=stage)))
        with ExitStack() as rollback:
            for name in (*OUTPUTS, "backup_notes"):
                target = out / name
                backup = previous / name
                if target.exists():
                    target.replace(backup)
                    rollback.callback(backup.replace, target)
                (stage / name).replace(target)
                rollback.callback(target.replace, stage / name)
            if store:
                store.save(result)
            rollback.pop_all()


def apply_reviews(events, reviews: dict, payroll_codes: set[str]) -> None:
    """Re-apply review decisions, keyed by (source, ref, date, employee, message text): two chat messages can share a
    timestamp, and another dataset can reuse a row number, date and employee ID for a different call."""
    for ev in events:
        key = (ev.message.source, ev.message.ref, ev.date.isoformat() if ev.date else "",
               ev.employee.id if ev.employee else "", message_digest(ev.message.text))
        decision = reviews.get(key)
        if not decision:
            continue
        if decision["action"] == "reject":
            ev.rejected = True
            ev.hold_reasons = [f"rejected in review: {decision['note'] or 'no note'}"]
        elif ev.employee and ev.employee.payroll_id and ev.date and decision["code"] in payroll_codes:
            ev.hold_reasons = []
            ev.review_approved = True
            ev.coded = CodedAbsence(ev.coded.ref if ev.coded else "", ev.date, decision["code"],
                                    f"approved in review: {decision['note'] or 'no note'}"[:120])
        elif decision["action"] == "approve":
            ev.hold_reasons.append("previous approval cannot be applied with the current payroll identity or code")


def check_budget(budget, emps, buildings, wages, xlog) -> None:
    """The old labor budget is not a source of truth; flag where it disagrees with HR and the CBA."""
    names = list(buildings)
    stale = []
    for row in budget:
        b = match_building(row.building_text, names)[0]
        toks = row.employee.upper().split()
        cands = [e for e in emps.values() if e.hr.first_name.upper() == toks[0] and e.hr.last_name.upper() == toks[-1]]
        if len(cands) > 1 and b:
            cands = [e for e in cands if e.buildings_by_code.get(e.hr.home_location) == b] or cands
        if len(cands) != 1:
            xlog.add("labor_budget", row.ref, f"budget employee '{row.employee}' not uniquely in HR roster",
                     "budget row not used", 0.3)
            continue
        e = cands[0]
        if e.hr.employment_type != "PERMANENT" and row.status.lower().startswith("perm"):
            xlog.add("labor_budget", row.ref,
                     f"budget lists {e.name} as {row.status} at {row.building_text}; HR says {e.hr.employment_type}",
                     "HR roster used", 0.9)
        expected = wages.base_rate(e.hr.job_class, e.hr.union_member, e.hr.employment_type)
        if expected is None:
            xlog.add("hr_roster.csv", e.hr.ref, f"no wage rate for classification '{e.hr.job_class}'",
                     "costing for this employee not computed", 0.0)
        elif row.rate is not None and row.rate != expected:
            stale.append(row.ref.split(":")[-1])
    if stale:
        xlog.add("labor_budget", f"rows {', '.join(stale)}",
                 f"{len(stale)} of {len(budget)} budget rates differ from the {wages.source} rates for the period "
                 "(the budget carries the prior year's rates)", "wage schedule used for all costing", 0.95)


def write_outputs(r: RunResult) -> None:
    out = r.settings.output_dir
    with (out / "kpis_by_building.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=KPI_COLUMNS)
        w.writeheader()
        for name in sorted(r.kpis):
            w.writerow(r.kpis[name].row())
    with (out / "ar_aging.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["bucket", "open_amount"])
        for b in BUCKETS:
            w.writerow([b, f"{r.ar_totals[b]:.2f}"])
    with (out / "payroll_submissions.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source", "source_ref", "employee_id", "date", "code", "decision", "submission_id",
                    "final_status", "reason"])
        for s in r.submissions:
            ev = s.event
            w.writerow([
                ev.message.source, ev.message.ref,
                ev.employee.payroll_id if ev.employee and ev.employee.payroll_id else "",
                ev.date.isoformat() if ev.date else "",
                ev.coded.code if ev.coded and ev.coded.code else "",
                "held_for_review" if s.decision == "rejected" else s.decision,
                s.submission_id if s.decision == "written" else "",
                s.final_status if s.decision == "written" else "",
                s.reason,
            ])
    notes_dir = out / "backup_notes"
    if notes_dir.exists():
        shutil.rmtree(notes_dir)
    notes_dir.mkdir()
    for c in r.coverage:
        b = r.buildings.get(c.building) if c.building else None
        if not (b and c.filled and c.billable is not None and c.covering and b.terms.backup_template):
            continue
        (notes_dir / f"{c.id}.txt").write_text(backup_note(c, b), encoding="utf-8")
        if b.terms.backup_template == "A" and None in c.on_site:
            r.exceptions.add("time_attendance", c.id,
                             f"{'clock-in' if c.on_site[0] is None else 'clock-out'} missing for {c.covering.id} on {c.date}",
                             "backup note says 'Not recorded'", 0.9)
        if c.absent is None:
            r.exceptions.add("dispatch/postings", c.id, "position covered unknown", "backup note says 'Not recorded'", 0.5)
    r.exceptions.write(out / "exceptions.csv")
    write_decisions_log(r, out / "decisions_log.md")
