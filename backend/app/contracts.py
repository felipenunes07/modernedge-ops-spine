"""Read client agreements, amendments and the wage schedule from their PDFs.

These are text PDFs produced from one template, so parsing is deterministic regex over the
extracted text. Anything the parser cannot read becomes an exception instead of a guess.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from pypdf import PdfReader

from .exceptions import ExceptionLog
from .names import match_building


def pdf_text(path: Path) -> str:
    return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _long_date(text: str) -> date:
    return datetime.strptime(text.strip(), "%B %d, %Y").date()


@dataclass
class PostChange:
    effective: date
    shift: str  # DAY or NIGHT
    old: int
    new: int
    source: str


@dataclass
class BuildingTerms:
    name: str
    client: str
    contractor: str
    day_posts: int
    night_posts: int
    pricing: str  # FIXED or COST_PLUS
    fixed_fee: Decimal | None
    markup: Decimal | None
    coverage_billable: bool
    backup_template: str | None  # "A", "B" or None when coverage is not billable
    source: str
    changes: list[PostChange] = field(default_factory=list)
    markup_changes: list[tuple[date, Decimal, str]] = field(default_factory=list)

    def markup_on(self, on: date) -> Decimal | None:
        markup = self.markup
        for eff, value, _ in sorted(self.markup_changes):
            if eff <= on:
                markup = value
        return markup

    def posts_on(self, on: date) -> tuple[int, int]:
        day, night = self.day_posts, self.night_posts
        for c in sorted(self.changes, key=lambda c: c.effective):
            if c.effective <= on:
                if c.shift == "DAY":
                    day = c.new
                else:
                    night = c.new
        return day, night


ROW = re.compile(
    r"(?P<name>[A-Z0-9][A-Za-z0-9.'& -]*?) (?P<day>\d+) (?P<night>\d+) "
    r"(?P<pricing>Fixed monthly fee of \$(?P<fee>[\d,]+\.\d{2})|Cost plus (?P<markup>\d+(?:\.\d+)?)% on .*?\))"
    r" (?P<coverage>Included in the fixed fee\. Not separately billable\.|Billable at .*?Exhibit C\.)"
)


def backup_template(exhibit_c: str) -> str | None:
    t = _flat(exhibit_c).lower()
    if not t:
        return None
    if re.search(r"(not require|shall not include|without).{0,60}names", t):
        return "B"
    if "full name" in t or "name of the replacement" in t:
        return "A"
    return None


def parse_agreement(path: Path, text: str, log: ExceptionLog) -> list[BuildingTerms]:
    flat = _flat(text)
    client = re.search(r'by and between (.+?) \("Client"\)', flat)
    contractor = re.search(r'\("Client"\) and (.+?) \("Contractor"\)', flat)
    sched = re.search(r"SCHEDULE B.*?Coverage labor (.*?) Posts are staffed", flat)
    exhibit = re.search(r"EXHIBIT C: COVERAGE BACKUP DOCUMENTATION (.*)", flat)
    if not (client and sched):
        log.add(path.name, path.name, "could not read client or Schedule B from agreement", "agreement skipped", 0.0)
        return []
    template = backup_template(exhibit.group(1)) if exhibit else None
    out = []
    for m in ROW.finditer(sched.group(1)):
        billable = m["coverage"].startswith("Billable")
        if billable and template is None:
            log.add(path.name, m["name"], "coverage is billable but Exhibit C template could not be determined",
                    "no backup notes generated for this building", 0.5)
        out.append(BuildingTerms(
            name=m["name"].strip(),
            client=client.group(1).strip(),
            contractor=contractor.group(1).strip() if contractor else "",
            day_posts=int(m["day"]),
            night_posts=int(m["night"]),
            pricing="FIXED" if m["fee"] else "COST_PLUS",
            fixed_fee=Decimal(m["fee"].replace(",", "")) if m["fee"] else None,
            markup=Decimal(m["markup"]) / 100 if m["markup"] else None,
            coverage_billable=billable,
            backup_template=template if billable else None,
            source=path.name,
        ))
    if not out:
        log.add(path.name, path.name, "Schedule B has no readable building rows", "agreement skipped", 0.0)
    return out


POST_CHANGE = re.compile(
    r"Effective (?P<eff>[A-Z][a-z]+ \d{1,2}, \d{4}), the number of (?P<shift>day|night) posts at "
    r"(?P<building>.+?) stated in Schedule B is (?:increased|decreased|reduced|changed) "
    r"from (?P<old>\d+) to (?P<new>\d+)"
)


def parse_amendment(path: Path, text: str, terms: list[BuildingTerms], log: ExceptionLog, reader=None) -> None:
    """Post-count changes are read by regex. Anything the regex cannot account for goes to the reader
    (the model) for extraction; the changes it reports are applied here, by effective date."""
    flat = _flat(text)
    changes = [("POSTS", m["building"].strip(), m["shift"].upper(), int(m["old"]), int(m["new"]), _long_date(m["eff"]))
               for m in POST_CHANGE.finditer(flat)]
    pricing_words = re.search(r"(markup|monthly fee|cost plus \d|pricing basis.{0,40}(amended|changed|replaced))", flat, re.I)
    pricing_unchanged = re.search(r"pricing basis[^.]{0,80}is unchanged", flat, re.I)
    needs_reader = not changes or (pricing_words and not pricing_unchanged)
    if needs_reader and reader is not None:
        try:
            extracted = reader.amendment(path, text)
        except Exception as e:  # noqa: BLE001 - an unreadable amendment is an exception row, not a crash
            log.add(path.name, path.name, f"amendment could not be read: {e}", "agreement terms used unamended", 0.0)
            extracted = None
        if extracted:
            changes = []
            for c in extracted.changes:
                eff = date.fromisoformat(c.effective_date) if c.effective_date else None
                if c.field in ("DAY_POSTS", "NIGHT_POSTS") and c.new_value and eff:
                    changes.append(("POSTS", c.building, c.field.split("_")[0], int(float(c.old_value or -1)),
                                    int(float(c.new_value)), eff))
                elif c.field == "MARKUP_PERCENT" and c.new_value and eff:
                    changes.append(("MARKUP", c.building, None, None, Decimal(c.new_value) / 100, eff))
                else:
                    log.add(path.name, c.building, f"amendment clause not applied automatically: {c.clause[:160]}",
                            "review the amendment", 0.4)
    elif needs_reader:
        log.add(path.name, path.name, "amendment has clauses the parser does not recognise and no model is available",
                "agreement terms used unamended for those clauses", 0.3)

    for kind, building, shift, old, new, eff in changes:
        name = match_building(building, [t.name for t in terms])[0]
        target = [t for t in terms if t.name == name]
        if not target:
            log.add(path.name, building, "amendment names a building not in any Schedule B", "clause ignored", 0.3)
            continue
        t = target[0]
        if kind == "MARKUP":
            t.markup_changes.append((eff, new, path.name))
            continue
        current = t.posts_on(eff)[0 if shift == "DAY" else 1]
        if old >= 0 and current != old:
            log.add(path.name, t.name, f"amendment says {shift.lower()} posts change from {old}, agreement has {current}",
                    "applied the amendment's new figure", 0.7)
        t.changes.append(PostChange(eff, shift, old, new, path.name))


@dataclass
class WageSchedule:
    union_rates: dict[str, Decimal]  # job class -> 2026 hourly rate (CBA Appendix A)
    nonunion_rates: dict[str, Decimal]  # job class -> rate card
    union_burden: Decimal
    nonunion_burden: Decimal
    floater_min_class: str = "Cleaner"
    source: str = ""
    # effective date (first day of the first full payroll week) -> CBA rates; union_rates is the period's set
    union_rates_by_effective: dict[date, dict[str, Decimal]] = field(default_factory=dict)

    def base_rate(self, job_class: str, union: bool, employment_type: str, on: date | None = None) -> Decimal | None:
        """None when the schedule has no rate for the classification: the caller reports it, never guesses."""
        if not (union and employment_type != "TEMP"):
            return self.nonunion_rates.get(job_class)
        if on is not None and self.union_rates_by_effective:
            in_force = [eff for eff in self.union_rates_by_effective if eff <= on]
            if in_force:
                return self.union_rates_by_effective[max(in_force)].get(job_class)
        return self.union_rates.get(job_class)

    def burden(self, union: bool, employment_type: str) -> Decimal:
        return self.union_burden if union and employment_type != "TEMP" else self.nonunion_burden


def first_full_week_on_or_after(d: date) -> date:
    """CBA Appendix A: rates take effect on the first day of the first full payroll week on or after the date.
    Payroll weeks run Monday to Sunday (the GL's weeks end on Sundays)."""
    return d + timedelta(days=(7 - d.weekday()) % 7)


def parse_wage_schedule(path: Path, text: str, year: int) -> WageSchedule:
    flat = _flat(text)
    header = re.search(r"Classification((?: Effective \d{2}/\d{2}/\d{4})+)", flat)
    effective = [datetime.strptime(d, "%m/%d/%Y").date() for d in re.findall(r"(\d{2}/\d{2}/\d{4})", header.group(1))]
    by_effective: dict[date, dict[str, Decimal]] = {first_full_week_on_or_after(e): {} for e in effective}
    for m in re.finditer(r"([A-Z][a-z]+)((?: \$[\d.]+){%d})" % len(effective), flat):
        rates = re.findall(r"\$([\d.]+)", m.group(2))
        for e, rate in zip(effective, rates):
            by_effective[first_full_week_on_or_after(e)].setdefault(m.group(1), Decimal(rate))
    years = [e.year for e in effective]
    col = years.index(year) if year in years else len(years) - 1
    union_rates = by_effective[first_full_week_on_or_after(effective[col])]
    card = flat[flat.find("RATE CARD"):]
    nonunion_rates = {m.group(1): Decimal(m.group(2))
                      for m in re.finditer(r"(Cleaner|Porter|Handyperson|Supervisor) \$([\d.]+)", card)}
    burden = re.search(r"of (\d+(?:\.\d+)?)% for bargaining unit employees and (\d+(?:\.\d+)?)% for non-union", flat)
    return WageSchedule(
        union_rates=union_rates,
        nonunion_rates=nonunion_rates,
        union_burden=Decimal(burden.group(1)) / 100,
        nonunion_burden=Decimal(burden.group(2)) / 100,
        source=path.name,
        union_rates_by_effective=by_effective,
    )


def load_contracts(contract_dir: Path, period_end: date, log: ExceptionLog, reader=None) -> tuple[list[BuildingTerms], WageSchedule]:
    terms: list[BuildingTerms] = []
    amendments, wage = [], None
    for path in sorted(contract_dir.glob("*.pdf")):
        text = pdf_text(path)
        head = _flat(text[:600]).upper()
        if "WAGE SCHEDULE" in head:
            wage = parse_wage_schedule(path, text, period_end.year)
        elif head.lstrip().startswith("AMENDMENT") or "AMENDMENT NO" in head:
            amendments.append((path, text))
        elif "MASTER SERVICES AGREEMENT" in head:
            terms += parse_agreement(path, text, log)
        else:
            log.add(path.name, path.name, "unrecognised contract document", "ignored", 0.0)
    for path, text in sorted(amendments, key=lambda a: a[0].name):
        parse_amendment(path, text, terms, log, reader)
    if wage is None:
        raise RuntimeError("no wage schedule found in contracts")
    return terms, wage
