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
from . import run_events as observe
from .llm import ModelServiceUnavailable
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


def markup_terms(base: Decimal | None, source: str, changes: list[tuple[date, Decimal, str]],
                 on: date) -> tuple[Decimal | None, str]:
    for effective, rate, document in sorted(changes):
        if effective <= on:
            base, source = rate, document
    return base, source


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
        return markup_terms(self.markup, self.source, self.markup_changes, on)[0]

    def posts_on(self, on: date) -> tuple[int, int]:
        day, night = self.day_posts, self.night_posts
        for c in sorted(self.changes, key=lambda c: c.effective):
            if c.effective <= on:
                if c.shift == "DAY":
                    day = c.new
                else:
                    night = c.new
        return day, night


# One Schedule B row: building name (any characters), day and night posts ("3" or "three (3)"), the pricing basis,
# and the coverage-labor clause. Rows are read one after another, so a name starts where the last row ended.
ROW = re.compile(
    r"(?P<name>\S.*?) (?:[a-z]+ \()?(?P<day>\d+)\)? (?:[a-z]+ \()?(?P<night>\d+)\)? "
    r"(?P<pricing>Fixed monthly fee of \$(?P<fee>[\d,]+(?:\.\d{2})?)"
    r"|Cost[- ]plus (?:[a-z -]+\()?(?P<markup>\d+(?:\.\d+)?)%\)?(?: on [^.]*?(?:\)|\.(?= )))?)"
    r" (?P<coverage>(?:Included|Billable|Not)[^.]*\.?(?: Not separately billable\.)?)",
    re.I,
)

_NEGATION = r"(?:shall not|must not|may not|will not|not require|does not require|without|no)\b"


def backup_template(exhibit_c: str) -> str | None:
    """A: the client wants the replacement named (and time on site). B: the client wants no names of personnel.
    A ban on naming the *absent* employee is part of both templates and decides nothing."""
    t = _flat(exhibit_c).lower()
    if not t:
        return None
    wants_names = re.search(
        r"full name|name of the replacement|replacement(?: worker| employee)?'s name|replacement (?:worker|employee) "
        r"by (?:first and last )?name|names? of the (?:contractor )?(?:personnel|workers?|employees?) who performed", t)
    if wants_names and not re.search(_NEGATION + r"[^.]{0,40}" + re.escape(wants_names.group(0)), t):
        return "A"
    for sentence in re.split(r"(?<=\.)\s", t):
        if "absent" in sentence:
            continue
        if (re.search(_NEGATION + r"[^.]{0,80}\bnamed?s?\b", sentence) or re.search(r"\bshall not be named\b", sentence)
                or re.search(r"\bnames?\b[^.]{0,60}\b(?:shall|must|may|will) not be (?:included|stated|shown|given)", sentence)):
            return "B"
    return None


def parse_agreement(path: Path, text: str, log: ExceptionLog, reader=None) -> list[BuildingTerms]:
    flat = _flat(text)
    client = re.search(r'by and between (.+?) \("Client"\)', flat)
    contractor = re.search(r'\("Client"\) and (.+?) \("Contractor"\)', flat)
    sched = re.search(r"SCHEDULE B.*?Coverage labor (.*?)(?= Posts are staffed| EXHIBIT C|$)", flat)
    exhibit = re.search(r"EXHIBIT C\b[:.]?\s*(?:COVERAGE BACKUP DOCUMENTATION)?(.*)", flat)
    if not (client and sched):
        log.add(path.name, path.name, "could not read client or Schedule B from agreement", "agreement skipped", 0.0)
        return []
    template = backup_template(exhibit.group(1)) if exhibit else None
    out = []
    for m in ROW.finditer(sched.group(1)):
        billable = m["coverage"].lower().startswith("billable")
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
    if not out and reader is not None and hasattr(reader, "agreement"):
        out = agreement_from_model(path, text, client.group(1).strip(),
                                   contractor.group(1).strip() if contractor else "", template, log, reader)
    if not out:
        log.add(path.name, path.name, "Schedule B has no readable building rows", "agreement skipped", 0.0)
    return out


def agreement_from_model(path, text, client, contractor, template, log, reader) -> list[BuildingTerms]:
    """Schedule B in a wording the parser does not know: the model reads the rows, every one is reported."""
    try:
        extracted = reader.agreement(path, text)
    except ModelServiceUnavailable:
        raise
    except Exception as e:  # noqa: BLE001 - an unreadable agreement is an exception row, not a crash
        log.add(path.name, path.name, f"Schedule B could not be read by the model either: {e}", "agreement skipped", 0.0)
        return []
    out = []
    for b in extracted.buildings if extracted else []:
        out.append(BuildingTerms(
            name=b.name, client=client, contractor=contractor, day_posts=b.day_posts, night_posts=b.night_posts,
            pricing="FIXED" if b.fixed_monthly_fee is not None else "COST_PLUS",
            fixed_fee=Decimal(str(b.fixed_monthly_fee)) if b.fixed_monthly_fee is not None else None,
            markup=Decimal(str(b.markup_percent)) / 100 if b.markup_percent is not None else None,
            coverage_billable=b.coverage_billable, backup_template=template if b.coverage_billable else None,
            source=path.name))
        log.add(path.name, b.name, "Schedule B row read by the model, not the parser",
                f"applied: {b.day_posts} day / {b.night_posts} night posts; verify against the PDF", 0.7)
    return out


POST_CHANGE = re.compile(
    r"\beffective (?:as of |on |from )?(?P<eff>[a-z]+ \d{1,2}, \d{4}), the number of (?P<shift>day|night) posts at "
    r"(?P<building>.+?) stated in Schedule B is (?:increased|decreased|reduced|changed) "
    r"from (?P<old>\d+) to (?P<new>\d+)",
    re.I,
)


TIME_LIMIT = re.compile(r"\b(?:through|until|till|ending|expir\w*|terminat\w*|temporar\w*|interim|pilot|revert\w*)\b", re.I)


PRICING_WORDS = re.compile(r"mark[- ]?up|percentage|cost[- ]plus|monthly fee|billable|exhibit c|backup note|template|rate",
                           re.I)


def parse_amendment(path: Path, text: str, terms: list[BuildingTerms], log: ExceptionLog, reader=None) -> None:
    """Post-count clauses are read by regex. The model reads every amendment too: it reports the clauses the regex
    has no pattern for (pricing, billable coverage, Exhibit C), and its post changes are cross-checked."""
    flat = _flat(text)
    changes = [("POSTS", m["building"].strip(), m["shift"].upper(), int(m["old"]), int(m["new"]), _long_date(m["eff"]))
               for m in POST_CHANGE.finditer(flat)]
    other_clauses = bool(PRICING_WORDS.search(POST_CHANGE.sub("", flat)))
    for m in POST_CHANGE.finditer(flat):
        rest = re.split(r"\.(?:\s|$)", flat[m.end():], maxsplit=1)[0]
        if TIME_LIMIT.search(rest):
            log.add(path.name, m["building"].strip(),
                    f"temporary post change: '{m.group(0)}{rest}' has an end the parser does not apply",
                    "applied from its effective date with no end; review the amendment", 0.4)
    extracted = None
    if reader is not None:
        try:
            extracted = reader.amendment(path, text)
        except ModelServiceUnavailable:
            raise
        except Exception as e:  # noqa: BLE001 - an unreadable amendment is an exception row, not a crash
            log.add(path.name, path.name, f"amendment could not be read by the model: {e}",
                    "regex-read post changes applied; other clauses not applied", 0.3)
    if extracted:
        model_posts = []
        for c in extracted.changes:
            eff = _parse_long_date(c.effective_date)
            if c.field in ("DAY_POSTS", "NIGHT_POSTS") and c.new_value and eff:
                model_posts.append(("POSTS", c.building, c.field.split("_")[0], _int_or(c.old_value, -1),
                                    _int_or(c.new_value, None), eff))
            elif c.field == "MARKUP_PERCENT" and eff and (rate := markup_rate(c.new_value)) is not None:
                changes.append(("MARKUP", c.building, None, None, rate, eff))
            else:
                log.add(path.name, c.building, f"amendment clause not applied automatically: {c.clause[:160]}",
                        "review the amendment", 0.4)
        regex_posts = {(b.lower(), s, new, eff) for kind, b, s, _old, new, eff in changes if kind == "POSTS"}
        if not regex_posts:
            changes += [m for m in model_posts if m[4] is not None]
        elif {(b.lower(), s, new, eff) for _kind, b, s, _old, new, eff in model_posts} - regex_posts:
            log.add(path.name, path.name, "model reads post changes the parser did not; parser's reading applied",
                    "review the amendment", 0.5)
    elif other_clauses or not changes:
        log.add(path.name, path.name, "amendment has clauses the parser does not apply and the model did not read",
                "only regex-read post changes applied; review the amendment", 0.3)

    for kind, building, shift, old, new, eff in sorted(changes, key=lambda c: c[5]):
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
        if old is not None and old >= 0 and current != old:
            log.add(path.name, t.name, f"amendment says {shift.lower()} posts change from {old}, agreement has {current}",
                    "applied the amendment's new figure", 0.7)
        t.changes.append(PostChange(eff, shift, old, new, path.name))


def _int_or(text, default):
    try:
        return int(float(re.sub(r"[^\d.]", "", text or "")))
    except ValueError:
        return default


def _parse_long_date(text: str | None) -> date | None:
    if not text:
        return None
    from .timeparse import parse_date
    try:
        return parse_date(re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", text))
    except ValueError:
        return None


def markup_rate(text: str | None) -> Decimal | None:
    """One plain rate: '14', '14%', '14.5%.' -> 0.14 / 0.145; '0.14' is already a fraction. Anything else ('12% to
    14%', words, over 100%) is None, so the clause is reported for review instead of applied wrong."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*%?\s*\.?\s*", text or "")
    if not m:
        return None
    n = Decimal(m[1])
    if n < 1:
        return n
    return n / 100 if n <= 100 else None


def amendment_order(text: str) -> date:
    m = re.search(r"\beffective\s+(?:as\s+of\s+|on\s+|from\s+)?([A-Za-z]+\s+\d{1,2},?\s+\d{4})", _flat(text), re.I)
    if not m:
        return date.max
    try:
        return datetime.strptime(re.sub(r",?\s+", " ", m.group(1)).title(), "%B %d %Y").date()
    except ValueError:
        return date.max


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
    warnings: list[str] = field(default_factory=list)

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


def _rate_rows(section: str, columns: int) -> dict[str, list[Decimal]]:
    """'Cleaner $23.26 $24.10 Lead Cleaner $26.00 $27.00' -> {'Cleaner': [...], 'Lead Cleaner': [...]}"""
    rows: dict[str, list[Decimal]] = {}
    pattern = r"(?P<label>[A-Z][A-Za-z]*(?: [A-Z][A-Za-z]*)*) (?P<rates>(?:\$[\d,]+(?:\.\d+)? ?){%d})" % columns
    for m in re.finditer(pattern, section):
        rates = [Decimal(r.replace(",", "")) for r in re.findall(r"\$([\d,]+(?:\.\d+)?)", m["rates"])]
        rows.setdefault(m["label"].strip(), rates)
    return rows


def parse_wage_schedule(path: Path, text: str, year: int) -> WageSchedule:
    flat = _flat(text)
    header = re.search(r"Classification((?: Effective \d{2}/\d{2}/\d{4})+)", flat)
    effective = [datetime.strptime(d, "%m/%d/%Y").date() for d in re.findall(r"(\d{2}/\d{2}/\d{4})", header.group(1))]
    table_end = re.search(r"Floater|APPENDIX B|RATE CARD|LABOR BURDEN", flat[header.end():])
    table = flat[header.end(): header.end() + (table_end.start() if table_end else len(flat))]
    by_effective: dict[date, dict[str, Decimal]] = {first_full_week_on_or_after(e): {} for e in effective}
    for label, rates in _rate_rows(table, len(effective)).items():
        for e, rate in zip(effective, rates):
            by_effective[first_full_week_on_or_after(e)][label] = rate
    years = [e.year for e in effective]
    warnings = []
    if year in years:
        col = years.index(year)
    else:
        col = len(years) - 1 if year > years[-1] else 0
        warnings.append(f"wage schedule has no column for {year}; the {years[col]} rates are used")
    union_rates = by_effective[first_full_week_on_or_after(effective[col])]
    card_start = re.search(r"RATE CARD.*?Hourly rate,? \d{4}", flat)
    card_end = re.search(r"LABOR BURDEN|BURDEN", flat[card_start.end():]) if card_start else None
    card = flat[card_start.end(): card_start.end() + (card_end.start() if card_end else 10**6)] if card_start else ""
    nonunion_rates = {label: rates[0] for label, rates in _rate_rows(card, 1).items()}
    burden = re.search(r"(\d+(?:\.\d+)?)%\s+for\s+(?:the\s+)?(?:bargaining[- ]unit|union)\b[^%]*?"
                       r"(\d+(?:\.\d+)?)%\s+for\s+(?:the\s+)?non-union", flat, re.I)
    if burden is None:
        raise RuntimeError(f"{path.name}: labor burden for union and non-union staff not found; costing is impossible")
    return WageSchedule(
        union_rates=union_rates,
        nonunion_rates=nonunion_rates,
        union_burden=Decimal(burden.group(1)) / 100,
        nonunion_burden=Decimal(burden.group(2)) / 100,
        source=path.name,
        union_rates_by_effective=by_effective,
        warnings=warnings,
    )


def load_contracts(contract_dir: Path, period_end: date, log: ExceptionLog, reader=None) -> tuple[list[BuildingTerms], WageSchedule]:
    terms: list[BuildingTerms] = []
    amendments, wage = [], None
    for path in sorted(contract_dir.glob("*.pdf")):
        observe.input_record(path, "PDF · contract document")
        try:
            text = pdf_text(path)
        except Exception as e:  # noqa: BLE001 - pypdf raises many types on a damaged file
            observe.input_record(path, "PDF · contract document", 0, 1, ["PDF unreadable: " + type(e).__name__])
            log.add(path.name, path.name, f"PDF could not be opened: {type(e).__name__}: {e}", "document skipped", 0.0)
            continue
        head = _flat(text[:600]).upper()
        title = head[:200]
        if "WAGE SCHEDULE" in head:
            wage = parse_wage_schedule(path, text, period_end.year)
            observe.input_record(path, "PDF · wage schedule", 1, 0, wage.warnings, unit="documents")
            for w in wage.warnings:
                log.add(path.name, path.name, w, "nearest year's rates used", 0.5)
        elif re.search(r"\bAMENDMENT\b", title):
            amendments.append((path, text))
            observe.input_record(path, "PDF · amendment")
        elif "MASTER SERVICES AGREEMENT" in head or "SCHEDULE B" in _flat(text).upper():
            start = len(log.rows)
            parsed = parse_agreement(path, text, log, reader)
            terms += parsed
            observe.input_record(path, "PDF · agreement", int(bool(parsed)), int(not parsed),
                                 [r.issue for r in log.rows[start:]], unit="documents", buildings=len(parsed))
        else:
            observe.input_record(path, "PDF · unrecognised", 0, 1, ["Unrecognised contract document"], unit="documents")
            log.add(path.name, path.name, "unrecognised contract document", "ignored", 0.0)
    for path, text in sorted(amendments, key=lambda a: (amendment_order(a[1]), a[0].name)):
        first_issue = len(log.rows)
        parse_amendment(path, text, terms, log, reader)
        observe.input_record(path, "PDF · amendment", 1, 0, [r.issue for r in log.rows[first_issue:]], unit="documents read")
    if wage is None:
        log.add("contracts", "wage schedule", "no wage schedule found in contracts",
                "no wage rates: coverage amounts and rate checks are reported, not computed", 0.0)
        wage = WageSchedule({}, {}, Decimal(0), Decimal(0), source="")
    return terms, wage
