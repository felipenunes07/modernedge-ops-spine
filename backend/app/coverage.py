"""Dispatch postings -> coverage shifts, overtime, billable amounts, invoice matching, backup notes."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import InvalidOperation, ROUND_HALF_UP, Decimal

from .attendance import DISPATCH_SHIFT, SHIFT_TIMES, on_site
from .contracts import WageSchedule, markup_terms
from .exceptions import ExceptionLog
from .finance_reports import InvoiceLine
from .names import match_building, name_score
from .resolve import Building, Employee
from .sources import Punch

HOURS = Decimal("8")
OT_MULTIPLIER = Decimal("1.5")
CENT = Decimal("0.01")


def cents(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def base_rate(e: Employee, wages: WageSchedule, on: date | None = None) -> Decimal:
    return wages.base_rate(e.hr.job_class, e.hr.union_member, e.hr.employment_type, on)


def billable_amount(rate: Decimal, overtime: bool, burden: Decimal, markup: Decimal) -> Decimal:
    """8 h x base rate x (1.5 if overtime) x (1 + burden) x (1 + markup), rounded to the cent."""
    mult = OT_MULTIPLIER if overtime else Decimal(1)
    return cents(HOURS * rate * mult * (1 + burden) * (1 + markup))


def stored_calculation(row: dict, terms: dict | None) -> dict:
    """Reconcile a stored shift to the agreement in force on its service date."""
    overtime = row.get("fill_type") == "OT"
    factor = {"OT": OT_MULTIPLIER, "STANDARD": Decimal(1)}.get(row.get("fill_type"))
    result = {"hours": str(HOURS), "multiplier": str(factor) if factor is not None else None,
              "markup": None, "document": None, "computed": None}
    if not isinstance(terms, dict) or terms.get("coverage_billable") is not True or not isinstance(row.get("date"), date):
        return result
    try:
        changes = [(date.fromisoformat(eff), Decimal(str(rate)), doc)
                   for eff, rate, doc in terms.get("markup_changes", [])]
        base = Decimal(str(terms["markup"])) if terms.get("markup") is not None else None
        rate, document = markup_terms(base, terms.get("source"), changes, row["date"])
        if rate is None or not rate.is_finite():
            return result
        result.update(markup=str(rate), document=document)
        if factor is not None and row.get("base_rate") is not None and row.get("burden") is not None:
            wage, burden = Decimal(str(row["base_rate"])), Decimal(str(row["burden"]))
            if wage.is_finite() and burden.is_finite():
                result["computed"] = str(billable_amount(wage, overtime, burden, rate))
    except (InvalidOperation, KeyError, TypeError, ValueError):
        pass  # Keep the stored amount and any verified inputs from an incomplete legacy record.
    return result


@dataclass
class Coverage:
    posting: dict
    building: str | None
    date: date
    shift: str  # D or N
    reason: str
    status: str
    absent_text: str
    absent: Employee | None
    worker_id: str | None
    fill_type: str | None
    covering: Employee | None
    base_rate: Decimal | None = None
    burden: Decimal | None = None
    overtime_dollars: Decimal = Decimal(0)
    billable: Decimal | None = None
    invoice_line: InvoiceLine | None = None
    invoice_amount_mismatch: bool = False
    on_site: tuple[datetime | None, datetime | None] = (None, None)
    punch_refs: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.posting["posting_id"]

    @property
    def filled(self) -> bool:
        return self.status == "FILLED"

    @property
    def overtime(self) -> bool:
        return self.fill_type == "OT"

    @property
    def shift_name(self) -> str:
        return "Day" if self.shift == "D" else "Night"


def final_assignment(events: list[dict]) -> tuple[str | None, str | None]:
    worker, fill = None, None
    for ev in sorted(events, key=lambda e: e.get("at") or ""):
        if ev["type"] == "ASSIGNED":
            worker, fill = ev.get("worker_id"), ev.get("fill_type")
        elif ev["type"] in ("UNASSIGNED", "CANCELLED", "EXPIRED"):
            worker, fill = None, None
    return worker, fill


SHIFT_CODES = {"D": "D", "DAY": "D", "DAYS": "D", "AM": "D", "N": "N", "NIGHT": "N", "NIGHTS": "N", "PM": "N"}


def normalize_postings(postings: list[dict], log: ExceptionLog) -> list[dict]:
    """One record per posting_id (the latest update wins: the API can page the same posting twice), the shift as
    D or N, and the shift date as a plain date. A posting that still cannot be read is reported and left out."""
    latest: dict[str, dict] = {}
    for p in postings:
        pid = p.get("posting_id")
        if pid in latest:
            log.add("dispatch/postings", pid, "posting returned more than once", "latest update used", 0.9)
            if str(p.get("updated_at") or "") < str(latest[pid].get("updated_at") or ""):
                continue
        latest[pid] = p
    out = []
    for p in latest.values():
        shift = SHIFT_CODES.get(str(p.get("shift") or "").strip().upper())
        try:
            day = date.fromisoformat(str(p.get("shift_date") or "")[:10])
        except ValueError:
            day = None
        if shift is None or day is None:
            log.add("dispatch/postings", p.get("posting_id"), f"shift {p.get('shift')!r} on {p.get('shift_date')!r} not readable",
                    "posting left out", 0.0)
            continue
        out.append({**p, "shift": shift, "shift_date": day.isoformat()})
    return out


def build_coverage(postings: list[dict], site_building: dict[str, str], buildings: dict[str, Building],
                   workers: dict[str, Employee], emps: dict[str, Employee], wages: WageSchedule,
                   period: tuple[date, date], log: ExceptionLog) -> list[Coverage]:
    out = []
    for p in postings:
        d = date.fromisoformat(p["shift_date"])
        if not (period[0] <= d <= period[1]):
            continue
        b = site_building.get(p["site_id"])
        if b is None:
            log.add("dispatch/postings", p["posting_id"], f"site {p['site_id']} is not a known building", "excluded", 0.0)
        worker, fill = final_assignment(p.get("events", []))
        status = p["status"]
        if status == "FILLED" and not worker:
            log.add("dispatch/postings", p["posting_id"], "status FILLED but no worker remains assigned",
                    "treated as filled, coverage cannot be costed", 0.4)
        if status != "FILLED" and worker:
            log.add("dispatch/postings", p["posting_id"], f"status {status} but worker {worker} assigned",
                    "treated as not filled", 0.5)
            worker = fill = None
        covering = workers.get(worker) if worker else None
        if worker and covering is None:
            log.add("dispatch/postings", p["posting_id"], f"assigned worker {worker} not resolved to an employee",
                    "coverage cannot be costed", 0.0)
        cands = [e for e in emps.values()
                 if name_score(p.get("absent_employee_text") or "", e.hr.first_name, e.hr.last_name) >= 0.85]
        at_b = [e for e in cands if e.home_building(d) == b]
        absent = (at_b or cands)[0] if len(at_b or cands) == 1 else None
        if absent is None:
            log.add("dispatch/postings", p["posting_id"],
                    f"absent employee '{p.get('absent_employee_text')}' not uniquely identified",
                    "position covered unknown", 0.4)
        c = Coverage(p, b, d, p.get("shift", "D"), p.get("reason", ""), status, p.get("absent_employee_text", ""),
                     absent, worker, fill, covering)
        if covering and c.filled:
            c.base_rate = base_rate(covering, wages, d)
            if c.base_rate is None:
                log.add("dispatch/postings", c.id, f"no wage rate for {covering.id}'s classification "
                        f"'{covering.hr.job_class}'", "overtime and billable amount not computed", 0.0)
                out.append(c)
                continue
            c.burden = wages.burden(covering.hr.union_member, covering.hr.employment_type)
            if c.overtime:
                c.overtime_dollars = cents(HOURS * c.base_rate * OT_MULTIPLIER)
                if covering.hr.employment_type == "TEMP":
                    log.add("dispatch/postings", c.id, f"overtime fill by temp {covering.id}",
                            "costed as overtime as dispatched", 0.7)
            t = buildings[b].terms if b else None
            if t and t.coverage_billable:
                markup = t.markup_on(d)
                if markup is None or fill not in {"STANDARD", "OT"} or c.burden is None:
                    log.add("dispatch/postings", c.id, "coverage price lacks a verified markup, fill type or burden",
                            "contract amount withheld until the missing inputs are resolved", 0.3)
                else:
                    c.billable = billable_amount(c.base_rate, c.overtime, c.burden, markup)
        out.append(c)
    return out


def attach_punches(cov: list[Coverage], punches: list[Punch], badges: dict[str, Employee],
                   buildings: dict[str, Building]) -> None:
    """First clock-in and last clock-out of the covering employee around the scheduled shift, at the building."""
    by_emp: dict[str, list[Punch]] = {}
    for p in punches:
        e = badges.get(p.badge)
        if e:
            by_emp.setdefault(e.id, []).append(p)
    for c in cov:
        if not (c.covering and c.filled and c.building):
            continue
        pin, pout = on_site(by_emp.get(c.covering.id, []), buildings[c.building].ta_sites, c.date,
                            DISPATCH_SHIFT[c.shift])
        c.on_site = (pin.at if pin else None, pout.at if pout else None)
        c.punch_refs = [p.ref for p in (pin, pout) if p]


def match_invoices(cov: list[Coverage], lines: list[InvoiceLine], buildings: dict[str, Building],
                   period: str, log: ExceptionLog) -> None:
    """Match the cited dispatch ID first, then compare building, date, shift, name and amount."""
    by_id = {c.id: c for c in cov}
    names = list(buildings)
    taken: set[str] = set()
    pending = []
    for l in lines:
        if l.type != "COVERAGE":
            continue
        b = match_building(l.site, names)[0]
        if l.posting_ref:
            c = by_id.get(l.posting_ref)
            if c is None:
                log.add(f"{l.entity}/INV_REG", l.ref, f"coverage line cites unknown posting {l.posting_ref}",
                        "line not matched", 0.2)
                continue
            if c.building != b or c.date != l.service_date:
                log.add(f"{l.entity}/INV_REG", l.ref,
                        f"line cites {c.id} but site/date differ ({l.site} {l.service_date} vs {c.building} {c.date})",
                        "matched on the cited reference", 0.6)
            _link(c, l, taken, log)
        else:
            pending.append((l, b))
    for l, b in pending:
        text = l.description.lower()
        shift = "N" if re.search(r"\bnight\b", text) else "D" if re.search(r"\bday\b", text) else None
        cands = [c for c in cov if c.id not in taken and c.filled and c.building == b and c.date == l.service_date
                 and (shift is None or c.shift == shift)]
        if not cands and l.service_date and shift != "D":  # a night shift billed on the date it ended
            cands = [c for c in cov if c.id not in taken and c.filled and c.building == b and c.shift == "N"
                     and c.date == l.service_date - timedelta(days=1)]
        named = [c for c in cands if c.covering and c.covering.hr.last_name.lower() in l.description.lower()
                 and c.covering.hr.first_name.lower() in l.description.lower()]
        cands = named or cands
        if len(cands) > 1:
            by_amount = [c for c in cands if c.billable == l.amount]
            cands = by_amount or cands
        if len(cands) == 1:
            log.add(f"{l.entity}/INV_REG", l.ref, f"coverage line has no posting reference; matched to {cands[0].id} "
                    f"by building, date, shift{', name' if named else ''} and amount",
                    "matched", 0.85 if named else 0.75)
            _link(cands[0], l, taken, log)
        else:
            log.add(f"{l.entity}/INV_REG", l.ref,
                    f"coverage line matches {len(cands)} postings ({', '.join(c.id for c in cands) or 'none'})",
                    "line not matched; its postings may show as unbilled", 0.3)


def _link(c: Coverage, l: InvoiceLine, taken: set[str], log: ExceptionLog) -> None:
    if c.id in taken:
        log.add(f"{l.entity}/INV_REG", l.ref, f"posting {c.id} billed more than once", "second line not matched", 0.3)
        return
    taken.add(c.id)
    c.invoice_line = l
    if c.billable is not None and c.billable != l.amount:
        c.invoice_amount_mismatch = True
        log.add(f"{l.entity}/INV_REG", l.ref,
                f"billed {l.amount} for {c.id}; agreement formula gives {c.billable}", "billed amount left as invoiced", 0.9)
    if c.billable is None:
        log.add(f"{l.entity}/INV_REG", l.ref, f"invoice for {c.id} has no comparable calculated contract amount",
                "invoice kept; check contract billability and pricing inputs", 0.8)


def fmt_t(t: datetime | None) -> str:
    return t.strftime("%H:%M") if t else "Not recorded"


def backup_note(c: Coverage, b: Building) -> str:
    start_t, end_t = SHIFT_TIMES[DISPATCH_SHIFT[c.shift]]
    position = c.absent.hr.job_class if c.absent else "Not recorded"
    if b.terms.backup_template == "A":
        lines = [
            "COVERAGE BACKUP NOTE",
            f"Client:            {b.client}",
            f"Building:          {b.name}",
            f"Date of service:   {c.date:%m/%d/%Y}",
            f"Shift:             {c.shift_name}, {start_t:%H:%M} to {end_t:%H:%M}",
            f"Position covered:  {position}",
            f"Coverage type:     {'Overtime' if c.overtime else 'Replacement'}",
            f"Replacement:       {c.covering.hr.first_name.title()} {c.covering.hr.last_name.title()}",
            f"On site:           {fmt_t(c.on_site[0])} to {fmt_t(c.on_site[1])}",
            "Billable hours:    8.00",
            f"Billable amount:   ${c.billable:.2f}",
            f"Posting reference: {c.id}",
        ]
    else:
        lines = [
            "COVERAGE BACKUP NOTE",
            f"Client:            {b.client}",
            f"Building:          {b.name}",
            f"Date of service:   {c.date:%m/%d/%Y}",
            f"Shift:             {c.shift_name}",
            f"Position covered:  {position}",
            "Coverage:          Replacement provided",
            "Billable hours:    8.00",
            f"Billable amount:   ${c.billable:.2f}",
            f"Posting reference: {c.id}",
        ]
    return "\n".join(lines) + "\n"
