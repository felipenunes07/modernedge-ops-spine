"""Entity resolution: one record per building, department, client and employee.

Buildings are anchored on the Schedule B names (the KPI definitions require them). Every other
source's location reference is mapped onto them by evidence, and the evidence is kept so that
conflicts end up in the exceptions list instead of being silently resolved.
"""

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .contracts import BuildingTerms
from .exceptions import ExceptionLog
from .extraction import PafExtraction
from .names import match_building, name_score, person_tokens
from .sources import BudgetRow, Punch, RosterRow
from .sources import parse_date as _parse_date


# a location code followed by its name, as PAFs print it: "BLD-05 (Bramwell House)", "LOC 12 (Annex)"
LOCATION_WITH_LABEL = r"\b([A-Z]{1,5}[- ]?\d{1,4})\s*\(([^)]+)\)"


@dataclass
class Building:
    name: str
    client: str
    contractor: str
    terms: BuildingTerms
    hr_codes: set[str] = field(default_factory=set)
    department: str | None = None
    dispatch_site_ids: set[str] = field(default_factory=set)
    finance_sites: set[str] = field(default_factory=set)
    ta_sites: set[str] = field(default_factory=set)
    timezone: str = "America/New_York"


@dataclass
class HomeChange:
    effective: date
    building: str
    source: str


@dataclass
class Employee:
    hr: RosterRow
    buildings_by_code: dict[str, str]
    home_changes: list[HomeChange] = field(default_factory=list)
    hire_date: date | None = None
    termination_date: date | None = None
    payroll_id: int | None = None
    payroll_status: str | None = None
    worker_ids: set[str] = field(default_factory=set)

    @property
    def id(self) -> str:
        return self.hr.employee_id

    @property
    def name(self) -> str:
        return self.hr.full_name

    @property
    def is_permanent(self) -> bool:
        return self.hr.employment_type == "PERMANENT"

    def employed_on(self, d: date) -> bool:
        if self.hire_date and d < self.hire_date:
            return False
        if self.termination_date and d > self.termination_date:
            return False
        return True

    def home_building(self, d: date) -> str | None:
        """Roster home building, overridden by fully-approved PAF transfers from their effective date.
        Before the first transfer the employee is at that transfer's 'from' building (stored at date.min)."""
        real = sorted((c for c in self.home_changes if c.effective != date.min), key=lambda c: c.effective)
        if not real:
            return self.buildings_by_code.get(self.hr.home_location)
        current = next((c.building for c in self.home_changes if c.effective == date.min and c.source == real[0].source),
                       self.buildings_by_code.get(self.hr.home_location))
        for c in real:
            if c.effective <= d:
                current = c.building
        return current


def _code_votes(roster: list[RosterRow], budget: list[BudgetRow], punches: list[Punch],
                pafs: list[tuple[str, PafExtraction]], names: list[str]) -> dict[str, Counter]:
    """Evidence for which Schedule B building each HR location code is."""
    votes: dict[str, Counter] = defaultdict(Counter)
    by_name = {(r.first_name.upper(), r.last_name.upper()): r for r in roster}
    # 1. PAF text "BLD-05 (Bramwell House)"
    for _, paf in pafs:
        for text in (paf.from_location, paf.to_location, paf.location):
            for code, label in re.findall(LOCATION_WITH_LABEL, text or ""):
                b, conf = match_building(label, names)
                if b:
                    votes[code][b] += 3 * conf
    # 2. labor budget: employees listed under a building name
    for row in budget:
        b, conf = match_building(row.building_text, names)
        toks = person_tokens(row.employee)
        if not b or len(toks) < 2:
            continue
        r = by_name.get((toks[0], toks[-1]))
        if r and r.employment_type == "PERMANENT":
            votes[r.home_location][b] += 0.5 * conf
    # 3. time clock: where the employees of each code punch
    # only permanent staff have a home location worth voting on; floaters punch everywhere
    badge_code = {re.sub(r"\D", "", r.employee_id).lstrip("0"): r.home_location for r in roster
                  if r.employment_type == "PERMANENT"}
    for p in punches:
        code = badge_code.get(p.badge)
        if code and p.kind == "IN":
            b, conf = match_building(p.site_text, names)
            if b:
                votes[code][b] += 0.05 * conf
    return votes


def resolve_buildings(terms: list[BuildingTerms], roster: list[RosterRow], budget: list[BudgetRow],
                      punches: list[Punch], pafs: list[tuple[str, PafExtraction]],
                      finance_sites: list[dict], dispatch_sites: list[dict], ta_site_codes: dict[str, str],
                      log: ExceptionLog) -> dict[str, Building]:
    buildings = {t.name: Building(t.name, t.client, t.contractor, t) for t in terms}
    names = list(buildings)

    # HR location codes
    for code, counter in _code_votes(roster, budget, punches, pafs, names).items():
        (best, score), *rest = counter.most_common()
        share = score / sum(counter.values())
        buildings[best].hr_codes.add(code)
        if share < 0.9:
            log.add("hr_roster.csv", code, f"location code evidence split: {dict(counter)}",
                    f"mapped to {best}", round(share, 2))
    mapped = {c for b in buildings.values() for c in b.hr_codes}
    for code in sorted({r.home_location for r in roster if r.employment_type == "PERMANENT"} - mapped):
        log.add("hr_roster.csv", code, "HR location code matches no building in any agreement",
                "employees at this code have no home building", 0.0)

    # departments: from the roster (employees of a code are charged to a department)
    dept_votes: dict[str, Counter] = defaultdict(Counter)
    for r in roster:
        for b in buildings.values():
            if r.home_location in b.hr_codes:
                dept_votes[b.name][r.department] += 1
    for s in finance_sites:
        b, conf = match_building(s.get("description") or s["site_name"], names)
        if b:
            dept_votes[b][str(s["department"]).strip().lstrip("0") or str(s["department"])] += 5 * conf
            buildings[b].finance_sites.add(s["site_name"])
        elif s.get("description"):
            log.add("finance/sites", s["site_name"], "finance site matches no building in any agreement",
                    "ignored for building KPIs", 0.0)
    for b, counter in dept_votes.items():
        (dept, score), *rest = counter.most_common()
        buildings[b].department = dept
        others = [o.name for o in buildings.values() if o.name != b and o.department == dept]
        if others:
            log.add("finance/sites", b, f"department {dept} also maps to {', '.join(others)}",
                    "labor cost cannot be split by building; review", 0.3)
        if rest:
            log.add("finance/sites", b, f"department evidence split: {dict(counter)}", f"used {dept}",
                    round(score / sum(counter.values()), 2))
    for b in buildings.values():
        if b.department is None:
            log.add("finance/sites", b.name, "no ledger department found for building",
                    "labor cost reported as 0", 0.0)
        elif not b.finance_sites:
            log.add("finance/sites", b.name,
                    f"finance site map has no entry for this building; department {b.department} taken from HR roster",
                    "used HR department", 0.8)

    # dispatch sites
    for s in dispatch_sites:
        b, conf = match_building(s["name"], names)
        if b:
            buildings[b].dispatch_site_ids.add(s["site_id"])
            zone = s.get("timezone") or buildings[b].timezone
            try:
                ZoneInfo(zone)
                buildings[b].timezone = zone
            except (ValueError, ZoneInfoNotFoundError):
                log.add("dispatch/sites", s["site_id"], f"time zone {zone!r} is not a zone name",
                        f"kept {buildings[b].timezone}", 0.5)
            if not s.get("active", True):
                log.add("dispatch/sites", s["site_id"], f"inactive duplicate site '{s['name']}' for {b}",
                        "postings at it still count for the building", 0.9)
        else:
            log.add("dispatch/sites", s["site_id"], f"dispatch site '{s['name']}' matches no building",
                    "postings at it are excluded", 0.0)

    # time clock sites (names before the firmware update, codes after it)
    for site in sorted({p.site_text for p in punches} | set(ta_site_codes.values())):
        b, conf = match_building(site, names)
        if b:
            buildings[b].ta_sites.add(site)
        else:
            log.add("time_attendance", site, "time clock site matches no building", "punches at it ignored", 0.0)
    for b in buildings.values():
        codes = [c for c, n in ta_site_codes.items() if n in b.ta_sites]
        if len(codes) > 1:
            log.add("ta_site_codes.csv", ",".join(codes), f"{len(codes)} time clock site codes for {b.name}",
                    "punches at all of them counted for the building", 0.9)
    return buildings


ORG_WORDS = {"MGMT": "MANAGEMENT", "MGT": "MANAGEMENT", "ASSOC": "ASSOCIATES", "PTNRS": "PARTNERS", "PROP": "PROPERTIES"}
ORG_NOISE = {"LLC", "INC", "CO", "CORP", "LTD", "THE", "COMPANY"}


def org_tokens(name: str) -> frozenset[str]:
    words = re.findall(r"[A-Z0-9]+", name.upper())
    return frozenset(ORG_WORDS.get(w, w) for w in words if w not in ORG_NOISE)


@dataclass
class Client:
    name: str  # as in the agreement
    contractor: str  # the legal entity that signed it
    entity_code: str | None
    buildings: list[str] = field(default_factory=list)
    customers: set[tuple[str, str]] = field(default_factory=set)  # (entity, customer_no) it is invoiced as


@dataclass
class Department:
    code: str
    building: str | None
    entities: set[str] = field(default_factory=set)
    gl_total: object = 0


def resolve_clients(buildings: dict[str, "Building"], entities: list[dict], customers: list[dict],
                    invoice_lines: list, log: ExceptionLog) -> dict[str, Client]:
    """One record per client: agreement, contracting legal entity, and the ERP customer records it is billed as."""
    ent_by_tokens = {org_tokens(e["name"]): e["entity_code"] for e in entities}
    master = {(c["entity_code"], str(c["customer_no"])): c for c in customers}
    clients: dict[str, Client] = {}
    for b in buildings.values():
        cl = clients.get(b.client)
        if cl is None:
            code = ent_by_tokens.get(org_tokens(b.contractor))
            cl = clients[b.client] = Client(b.client, b.contractor, code)
            if code is None:
                log.add(b.terms.source, b.client, f"contracting party '{b.contractor}' is not a legal entity in the ERP",
                        "client kept; entity unknown", 0.5)
        cl.buildings.append(b.name)
    names = list(buildings)
    for l in invoice_lines:
        bname = match_building(l.site, names)[0]
        if not bname:
            continue
        cl = clients[buildings[bname].client]
        key = (l.entity, l.customer_no)
        if key in cl.customers:
            continue
        cl.customers.add(key)
        ref = f"{l.entity}/{l.customer_no}"
        if key not in master:
            log.add(f"{l.entity}/INV_REG", ref, f"invoiced customer '{l.customer}' ({cl.name}) is not in the {l.entity} "
                    "customer master", "invoices kept and attributed to the client by building", 0.8)
        elif master[key].get("status") != "ACTIVE":
            log.add(f"{l.entity}/INV_REG", ref, f"invoiced customer '{l.customer}' is {master[key].get('status')} in "
                    "the customer master", "invoices kept", 0.7)
        if cl.entity_code and l.entity != cl.entity_code:
            log.add(f"{l.entity}/INV_REG", ref, f"{cl.name} is invoiced by {l.entity}, but its agreement is with "
                    f"{cl.contractor}", "invoices kept", 0.6)
    for key, c in master.items():
        for cl in clients.values():
            if org_tokens(c["customer_name"]) == org_tokens(cl.name) and key not in cl.customers:
                billed = ", ".join(f"{e}/{n}" for e, n in sorted(cl.customers)) or "nothing this period"
                log.add("finance/customers", f"{key[0]}/{key[1]}",
                        f"customer master lists {cl.name} as {key[0]}/{key[1]} ({c.get('status')}), but it is "
                        f"invoiced as {billed}", "two customer records for one client; review", 0.6)
    return clients


def buildings_by_department(buildings):
    sites = defaultdict(list)
    for b in buildings.values():
        if b.department:
            sites[b.department].append(b.name)
    return sites


def resolve_departments(buildings: dict[str, "Building"], gl_lines: list, roster: list) -> dict[str, Department]:
    depts: dict[str, Department] = {}
    for code, sites in buildings_by_department(buildings).items():
        depts[code] = Department(code, sites[0] if len(sites) == 1 else None)
    for r in roster:
        depts.setdefault(r.department, Department(r.department, None))
    for g in gl_lines:
        d = depts.setdefault(g.dept, Department(g.dept, None))
        d.entities.add(g.entity)
        d.gl_total += g.amount
    return depts


# Approved forms below this legibility must be re-read before changing the roster.
LEGIBLE_ENOUGH = 0.5


def build_employees(roster: list[RosterRow], buildings: dict[str, Building],
                    pafs: list[tuple[str, PafExtraction]], period_start: date, period_end: date,
                    log: ExceptionLog) -> dict[str, Employee]:
    code_map = {c: b.name for b in buildings.values() for c in b.hr_codes}
    names = list(buildings)
    emps = {}
    seen_ids = Counter(r.employee_id for r in roster)
    for r in roster:
        if seen_ids[r.employee_id] > 1:
            log.add("hr_roster.csv", r.ref, f"duplicate employee_id {r.employee_id}", "last row kept", 0.5)
        emps[r.employee_id] = Employee(r, code_map, hire_date=r.hire_date or date.min,
                                       termination_date=r.termination_date)
        if r.hire_date is None:
            log.add("hr_roster.csv", r.ref, f"{r.employee_id} has no hire date",
                    "counted as employed all period; absences held because probation cannot be checked", 0.4)
        if r.status == "TERMINATED" and not r.termination_date:
            log.add("hr_roster.csv", r.ref, "terminated with no termination date", "treated as terminated before the period", 0.5)
            emps[r.employee_id].termination_date = period_start - timedelta(days=1)
        if r.status == "ACTIVE" and r.termination_date:
            log.add("hr_roster.csv", r.ref, "active with a termination date", "termination date applied", 0.6)

    for fname, paf in pafs:
        ref = f"personnel_action_forms/{fname}"
        signed = [a for a in paf.approvals if a.signed]
        roles = {a.role.strip().lower() for a in signed}
        approved = all(any(k in role for role in roles) for k in ("human", "operation", "payroll"))
        emp = emps.get((paf.employee_id or "").strip().upper())
        if emp is None:
            cands = [e for e in emps.values()
                     if name_score(paf.employee_name, e.hr.first_name, e.hr.last_name) >= 0.85]
            emp = cands[0] if len(cands) == 1 else None
            if emp is not None and paf.employee_id:
                log.add(ref, emp.id, f"employee ID {paf.employee_id} on the form is not on the HR roster; matched on name",
                        "employee matched by name; verify the ID", 0.6)
        if approved and paf.legibility < LEGIBLE_ENOUGH:
            employee_ref = emp.id if emp else paf.employee_id or paf.employee_name
            log.add(ref, employee_ref, f"scan read with legibility {paf.legibility}, too low to act on",
                    "form not applied; re-read the scan", paf.legibility)
            continue
        if emp is None and paf.action == "NEW_HIRE" and approved and paf.employee_id:
            emp = _hire_from_paf(paf, ref, code_map, names)
            if emp:
                emps[emp.id] = emp
                log.add(ref, emp.id, "approved new hire not on the HR roster", "employee added from the form", 0.8)
        if emp is None:
            log.add(ref, paf.employee_name, "PAF employee not found in HR roster", "form ignored", 0.3)
            continue
        if name_score(paf.employee_name, emp.hr.first_name, emp.hr.last_name) < 0.85:
            log.add(ref, emp.id, f"PAF name '{paf.employee_name}' does not match roster name '{emp.name}'",
                    "matched on employee ID", 0.6)
        eff = _parse_date(paf.effective_date)
        if paf.effective_date and eff is None:
            log.add(ref, emp.id, f"effective date '{paf.effective_date}' not readable", "form not applied", 0.3)
            continue
        if not approved:
            missing = [label for key, label in (("human", "Human Resources"), ("operation", "Operations"),
                                                ("payroll", "Payroll")) if not any(key in role for role in roles)]
            log.add(ref, emp.id, f"{paf.action} not in effect: missing approval(s) {', '.join(missing)}",
                    "roster left unchanged", 0.95)
            continue
        if eff is None and paf.action in ("TRANSFER", "TERMINATION", "NEW_HIRE"):
            log.add(ref, emp.id, f"approved {paf.action} form: effective date missing", "form not applied", 0.3)
            continue
        if paf.legibility < 0.8:
            log.add(ref, emp.id, f"scan read with low legibility {paf.legibility}", "applied, please verify", paf.legibility)
        if paf.action == "TRANSFER" and eff:
            to_b = match_building(paf.to_location or "", names)[0] or code_map.get(_code(paf.to_location))
            from_b = match_building(paf.from_location or "", names)[0] or code_map.get(_code(paf.from_location))
            if not to_b:
                log.add(ref, emp.id, f"transfer destination '{paf.to_location}' not recognised", "transfer ignored", 0.3)
                continue
            if from_b:
                emp.home_changes.append(HomeChange(date.min, from_b, ref))
            emp.home_changes.append(HomeChange(eff, to_b, ref))
            roster_b = code_map.get(emp.hr.home_location)
            if roster_b != to_b and eff <= period_end:
                log.add("hr_roster.csv", emp.hr.ref,
                        f"roster home {emp.hr.home_location} ({roster_b}) not updated for approved transfer to {to_b} on {eff}",
                        "approved PAF applied from its effective date", 0.95)
        elif paf.action == "TERMINATION" and eff:
            if emp.termination_date != eff:
                log.add(ref, emp.id, f"roster termination date {emp.termination_date} differs from PAF {eff}",
                        "PAF date applied", 0.9)
            emp.termination_date = eff
        elif paf.action not in ("TRANSFER", "TERMINATION", "NEW_HIRE"):
            log.add(ref, emp.id, f"approved {paf.action} form", "not applied automatically; review", 0.5)
        elif paf.action == "NEW_HIRE" and eff:
            if emp.hire_date != eff:
                log.add(ref, emp.id, f"roster hire date {emp.hire_date} differs from PAF {eff}", "PAF date applied", 0.9)
            emp.hire_date = eff
    return emps


def _hire_from_paf(paf: PafExtraction, ref: str, code_map: dict, names: list[str]) -> "Employee | None":
    loc = paf.location or paf.to_location or ""
    code = _code(loc)
    building = code_map.get(code) or match_building(loc.split(",")[0], names)[0]
    eff = _parse_date(paf.effective_date)
    if not (building and eff and paf.job_class):
        return None
    if code is None:
        code = next((c for c, b in code_map.items() if b == building), building)
    said = " ".join([paf.remarks or "", *paf.other_fields, loc]).upper()
    emp_type = "TEMP" if "TEMP" in said else "FLOATER" if ("FLOAT" in said or code == "FLOAT") else "PERMANENT"
    given, _, family = paf.employee_name.replace(".", "").rpartition(" ")
    row = RosterRow(paf.employee_id.strip().upper(), family.upper(), (given or family).split(" ")[0], "",
                    paf.job_class.strip().title(), bool(paf.union_member), "", code, "",
                    "NIGHT" if "night" in loc.lower() else "DAY" if "day" in loc.lower() else "FLEX", emp_type, eff,
                    "ACTIVE", None, 0, False, "", ref)
    return Employee(row, {**code_map, code: building}, hire_date=eff)


def _code(text: str | None) -> str | None:
    m = re.search(LOCATION_WITH_LABEL, text or "")
    return m.group(1) if m else None


def match_payroll(emps: dict[str, Employee], payroll_emps: list[dict], log: ExceptionLog) -> None:
    """Payroll IDs are integers; check every candidate pairing by name, never on the number alone."""
    by_num = {int(re.sub(r"\D", "", e.id)): e for e in emps.values() if re.sub(r"\D", "", e.id)}
    for p in payroll_emps:
        pid = int(p["employee_id"])
        last, _, rest = p["name"].partition(",")
        first = rest.strip().split(" ")[0] if rest.strip() else ""
        emp = by_num.get(pid)
        if emp and name_score(f"{first} {last}", emp.hr.first_name, emp.hr.last_name) == 1.0:
            emp.payroll_id, emp.payroll_status = pid, p.get("status")
            continue
        cands = [e for e in emps.values() if name_score(f"{first} {last}", e.hr.first_name, e.hr.last_name) == 1.0
                 and e.payroll_id is None]
        if len(cands) == 1:
            cands[0].payroll_id, cands[0].payroll_status = pid, p.get("status")
            log.add("payroll/employees", pid, f"payroll id does not follow HR id; matched by name to {cands[0].id}",
                    "matched by name", 0.8)
        else:
            log.add("payroll/employees", pid, f"payroll employee '{p['name']}' has no unique HR match", "not used", 0.0)
    for e in emps.values():
        if e.payroll_id is None:
            log.add("hr_roster.csv", e.hr.ref, f"{e.id} {e.name} not found in payroll", "absences held for review", 0.0)
        elif e.payroll_status and e.payroll_status != "ACTIVE" and e.hr.status == "ACTIVE":
            log.add("payroll/employees", e.payroll_id,
                    f"{e.id} {e.name} is {e.payroll_status} in payroll but ACTIVE in HR",
                    "absences held for review until payroll setup completes", 0.9)


def match_workers(emps: dict[str, Employee], workers: list[dict], log: ExceptionLog) -> dict[str, Employee]:
    """Dispatch worker id -> employee. The HR number typed at login creation is checked against the name."""
    out = {}
    for w in workers:
        emp = emps.get((w.get("hr_employee_no") or "").strip().upper())
        score = name_score(w["display_name"], emp.hr.first_name, emp.hr.last_name) if emp else 0.0
        if emp and score >= 0.6:
            out[w["worker_id"]] = emp
            emp.worker_ids.add(w["worker_id"])
            continue
        cands = [e for e in emps.values() if name_score(w["display_name"], e.hr.first_name, e.hr.last_name) >= 0.85]
        if len(cands) == 1:
            out[w["worker_id"]] = cands[0]
            cands[0].worker_ids.add(w["worker_id"])
            log.add("dispatch/workers", w["worker_id"],
                    f"hr_employee_no '{w.get('hr_employee_no')}' does not match '{w['display_name']}'; matched by name to {cands[0].id}",
                    "matched by name", 0.85)
        else:
            log.add("dispatch/workers", w["worker_id"],
                    f"worker '{w['display_name']}' ({w.get('hr_employee_no')}) has no unique HR match",
                    "coverage by this worker cannot be costed", 0.0)
    return out


def match_badges(emps: dict[str, Employee], punches: list[Punch], log: ExceptionLog) -> dict[str, Employee]:
    """Badge number -> employee: the badge is the numeric part of the HR id, confirmed by name."""
    by_num = {re.sub(r"\D", "", e.id).lstrip("0"): e for e in emps.values()}
    out = {}
    names_by_badge: dict[str, Counter] = defaultdict(Counter)
    for p in punches:
        names_by_badge[p.badge][p.name] += 1
    for badge, names in names_by_badge.items():
        emp = by_num.get(badge)
        name = names.most_common(1)[0][0]
        if emp and name_score(name, emp.hr.first_name, emp.hr.last_name) >= 0.85:
            out[badge] = emp
            continue
        cands = [e for e in emps.values() if name_score(name, e.hr.first_name, e.hr.last_name) == 1.0]
        if len(cands) == 1:
            out[badge] = cands[0]
            log.add("time_attendance", badge, f"badge does not follow HR id; '{name}' matched to {cands[0].id}",
                    "matched by name", 0.8)
        else:
            log.add("time_attendance", badge, f"badge {badge} ('{name}') has no HR match", "punches ignored", 0.0)
    return out
