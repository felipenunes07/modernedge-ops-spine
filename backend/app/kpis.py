"""KPI calculations, exactly as docs/kpi_definitions.md defines them. Every figure keeps its source refs."""

import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal

from .callouts import AbsenceEvent
from .coverage import Coverage, cents
from .exceptions import ExceptionLog
from .finance_reports import ArDoc, GlLine, InvoiceLine
from .names import match_building
from .resolve import Building, Employee, buildings_by_department

ZERO = Decimal(0)


def weekdays(start: date, end: date):
    d = start
    while d <= end:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


@dataclass
class BuildingKpi:
    building: str
    contracted_headcount: int = 0
    active_headcount: int = 0
    scheduled_shifts: int = 0
    callout_shifts: int = 0
    postings: int = 0
    filled_postings: int = 0
    overtime_hours: Decimal = ZERO
    overtime_dollars: Decimal = ZERO
    revenue: Decimal = ZERO
    labor_allocated: bool = True
    labor_cost: Decimal = ZERO
    unbilled_coverage_count: int = 0
    unbilled_coverage_dollars: Decimal = ZERO
    unbilled_fully_priced: bool = True
    # source refs per figure, for the UI and the chatbot
    refs: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    @property
    def headcount_variance(self) -> int:
        return self.active_headcount - self.contracted_headcount

    @property
    def callout_rate(self) -> Decimal:
        return Decimal(self.callout_shifts) / self.scheduled_shifts if self.scheduled_shifts else ZERO

    @property
    def fill_rate(self) -> Decimal:
        return Decimal(self.filled_postings) / self.postings if self.postings else ZERO

    @property
    def gross_margin(self) -> Decimal:
        return self.revenue - self.labor_cost

    @property
    def gross_margin_pct(self) -> Decimal:
        return self.gross_margin / self.revenue if self.revenue else ZERO

    def row(self) -> dict:
        r4 = lambda x: f"{x:.4f}"
        r2 = lambda x: f"{cents(x):.2f}"
        return {
            "building": self.building,
            "contracted_headcount": self.contracted_headcount,
            "active_headcount": self.active_headcount,
            "headcount_variance": self.headcount_variance,
            "scheduled_shifts": self.scheduled_shifts,
            "callout_shifts": self.callout_shifts,
            "callout_rate": r4(self.callout_rate),
            "fill_rate": r4(self.fill_rate),
            "overtime_hours": f"{self.overtime_hours:.2f}",
            "overtime_dollars": r2(self.overtime_dollars),
            "revenue": r2(self.revenue),
            "labor_cost": r2(self.labor_cost) if self.labor_allocated else "",
            "gross_margin": r2(self.gross_margin) if self.labor_allocated else "",
            "gross_margin_pct": r4(self.gross_margin_pct) if self.labor_allocated else "",
            "unbilled_coverage_count": self.unbilled_coverage_count,
            "unbilled_coverage_dollars": r2(self.unbilled_coverage_dollars) if self.unbilled_fully_priced else "",
        }


KPI_COLUMNS = list(BuildingKpi("x").row().keys())


def compute_kpis(buildings: dict[str, Building], emps: dict[str, Employee], events: list[AbsenceEvent],
                 cov: list[Coverage], invoice_lines: list[InvoiceLine], gl: list[GlLine],
                 period_label: str, start: date, end: date, log: ExceptionLog) -> dict[str, BuildingKpi]:
    k = {name: BuildingKpi(name) for name in buildings}

    for b in buildings.values():
        day, night = b.terms.posts_on(end)
        k[b.name].contracted_headcount = day + night
        k[b.name].refs["contracted_headcount"].append(
            f"{b.terms.source} (day {day}, night {night}"
            + (", as amended by " + ", ".join(c.source for c in b.terms.changes) if b.terms.changes else "") + ")")

    for e in emps.values():
        if not e.is_permanent:
            continue
        hb = e.home_building(end)
        if hb and e.employed_on(end) and e.hire_date <= end:
            k[hb].active_headcount += 1
            k[hb].refs["active_headcount"].append(e.id)
        for d in weekdays(start, end):
            if e.employed_on(d):
                b = e.home_building(d)
                if b:
                    k[b].scheduled_shifts += 1
                else:
                    log.add("hr_roster.csv", e.hr.ref, f"{e.id} has no home building on {d}", "shift not counted", 0.0)
        for b in {e.home_building(d) for d in weekdays(start, end) if e.employed_on(d)} - {None}:
            k[b].refs["scheduled_shifts"].append(e.id)

    for ev in events:
        if not (ev.employee and ev.date and ev.kind) or not (start <= ev.date <= end) or ev.rejected:
            continue
        if ev.date.weekday() >= 5 or not ev.employee.employed_on(ev.date):
            continue
        b = ev.employee.home_building(ev.date)
        if b is None:
            log.add(ev.message.source, ev.message.ref, f"call-out by {ev.employee.id} with no home building",
                    "not counted in call-out rate", 0.3)
            continue
        if not ev.employee.is_permanent:
            log.add(ev.message.source, ev.message.ref, f"call-out by non-permanent {ev.employee.id}",
                    "counted at their assignment building is unknown; not counted", 0.5)
            continue
        k[b].callout_shifts += 1
        k[b].refs["callout_shifts"].append(f"{ev.message.source}:{ev.message.ref}")

    for c in cov:
        if not c.building or c.status == "CANCELLED":
            continue
        kb = k[c.building]
        kb.postings += 1
        kb.refs["fill_rate"].append(c.id)
        if c.filled:
            kb.filled_postings += 1
            if c.overtime:
                kb.overtime_hours += 8
                kb.overtime_dollars += c.overtime_dollars
                kb.refs["overtime_hours"].append(c.id)
            if buildings[c.building].terms.coverage_billable and c.invoice_line is None:
                kb.unbilled_coverage_count += 1
                kb.refs["unbilled_coverage"].append(c.id)
                if c.billable is None:
                    kb.unbilled_fully_priced = False
                    log.add("dispatch/postings", c.id, "unbilled coverage with incomplete pricing inputs",
                            "shift counted; unbilled value withheld", 0.3)
                else:
                    kb.unbilled_coverage_dollars += c.billable

    names = list(buildings)
    for l in invoice_lines:
        if not l.service_period:
            log.add(f"{l.entity}/INV_REG", l.ref, "invoice line has no service period",
                    "excluded from revenue; confirm which month it belongs to", 0.3)
            continue
        if not re.fullmatch(r"\d{4}-\d{2}", l.service_period):
            log.add(f"{l.entity}/INV_REG", l.ref, f"service period '{l.service_period}' not recognised",
                    "excluded from revenue; confirm which month it belongs to", 0.3)
            continue
        if l.service_period != period_label:
            continue
        b = match_building(l.site, names)[0]
        if b is None:
            log.add(f"{l.entity}/INV_REG", l.ref, f"invoice site '{l.site}' matches no building",
                    "excluded from revenue", 0.0)
            continue
        k[b].revenue += l.amount
        k[b].refs["revenue"].append(l.ref)

    sites_by_dept = buildings_by_department(buildings)
    for g in gl:
        sites = sites_by_dept.get(g.dept, [])
        if len(sites) > 1:
            for site in sites:
                k[site].labor_allocated = False
                k[site].refs["labor_cost"].append(g.ref)
            log.add(f"{g.entity}/GL_LABOR", g.ref,
                    f"department {g.dept} serves {', '.join(sorted(sites))}",
                    f"{g.amount} retained in GL pending allocation; building margins withheld", 0.0)
        elif sites:
            b = sites[0]
            k[b].labor_cost += g.amount
            k[b].refs["labor_cost"].append(g.ref)
        else:
            log.add(f"{g.entity}/GL_LABOR", g.dept, f"department {g.dept} has no building",
                    "excluded from building labor cost", 0.5)
    return k


BUCKETS = ["current", "1_30", "31_60", "61_90", "over_90"]
INVOICE_LIKE = {"INV", "DM"}  # amounts the customer owes by a due date


def bucket(days_past_due: int) -> str:
    if days_past_due <= 0:
        return "current"
    if days_past_due <= 30:
        return "1_30"
    if days_past_due <= 60:
        return "31_60"
    if days_past_due <= 90:
        return "61_90"
    return "over_90"


@dataclass
class OpenItem:
    doc: ArDoc
    open_amount: Decimal
    aged_from: date
    days: int
    bucket: str


def ar_aging(docs: list[ArDoc], as_of: date, log: ExceptionLog) -> tuple[dict[str, Decimal], list[OpenItem]]:
    applied: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    invoices = {(d.entity, d.doc_no.upper()): d for d in docs if d.doc_type in INVOICE_LIKE}
    items: list[OpenItem] = []
    for d in docs:
        if d.doc_date > as_of:
            log.add(f"{d.entity}/AR_OPEN", d.doc_no, f"dated {d.doc_date}, after {as_of}", "excluded from aging", 0.9)
            continue
        if d.doc_type == "PMT":
            if d.amount > 0:
                log.add(f"{d.entity}/AR_OPEN", d.doc_no, f"payment printed as positive {d.amount}",
                        "treated as cash received (reduces the balance)", 0.7)
                d = replace(d, amount=-d.amount)
            target = invoices.get((d.entity, d.apply_to.upper())) if d.apply_to else None
            if target is not None and target.doc_date <= as_of:
                applied[(d.entity, target.doc_no.upper())] += d.amount  # payments are negative
            else:
                # unapplied cash is open credit, aged from its own date like a credit memo
                items.append(OpenItem(d, d.amount, d.doc_date, (as_of - d.doc_date).days, bucket((as_of - d.doc_date).days)))
                log.add(f"{d.entity}/AR_OPEN", d.doc_no,
                        f"payment applied to '{d.apply_to}', which is unknown or dated after {as_of}",
                        "aged as open credit from its date", 0.6)
    for d in docs:
        if d.doc_date > as_of or d.doc_type == "PMT":
            continue
        if d.doc_type in INVOICE_LIKE:
            open_amt = d.amount + applied[(d.entity, d.doc_no.upper())]
            if open_amt == 0:
                continue
            if open_amt < 0:
                log.add(f"{d.entity}/AR_OPEN", d.doc_no, f"overpaid by {-open_amt}", "aged as open credit", 0.8)
            due = d.due_date or d.doc_date
            if not d.due_date:
                log.add(f"{d.entity}/AR_OPEN", d.doc_no, "invoice has no due date", "aged from document date", 0.6)
            days = (as_of - due).days
            items.append(OpenItem(d, open_amt, due, days, bucket(days)))
        else:  # credit memos, and anything unknown: open at its own amount, aged from its document date
            if d.doc_type != "CM":
                log.add(f"{d.entity}/AR_OPEN", d.doc_no, f"document type '{d.doc_type}' not recognised",
                        "aged from its document date at its own amount", 0.4)
            days = (as_of - d.doc_date).days
            items.append(OpenItem(d, d.amount, d.doc_date, days, bucket(days)))
    totals = {b: ZERO for b in BUCKETS}
    for it in items:
        totals[it.bucket] += it.open_amount
    return totals, items
