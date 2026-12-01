"""Readers for the client files in DATA_DIR. Each returns plain records with a source reference."""

import csv
import io
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl

from . import run_events as observe
from .timeparse import (clean, date_part, day_first, month_first, parse_date as _parse_date, parse_date_in_order,
                        parse_stamp, parse_time_of_day)

LOCAL_TZ = ZoneInfo("America/New_York")


def parse_date(text) -> date | None:
    try:
        return _parse_date(text)
    except ValueError:
        return None

@dataclass
class RosterRow:
    employee_id: str
    last_name: str
    first_name: str
    middle_initial: str
    job_class: str
    union_member: bool
    local_member_no: str
    home_location: str
    department: str
    shift: str
    employment_type: str
    hire_date: date
    status: str
    termination_date: date | None
    sick_days_remaining: int | None
    clinic_day_used: bool | None
    primary_language: str
    ref: str
    balance_as_of: date | None = None  # from the column name, e.g. sick_days_remaining_2026_10_01
    clinic_balance_year: int | None = None

    @property
    def full_name(self) -> str:
        return f"{self.first_name.title()} {self.last_name.title()}"


TRUE_WORDS = {"Y", "YES", "TRUE", "T", "1", "X"}
EMPLOYMENT_TYPES = {"PERMANENT": "PERMANENT", "PERM": "PERMANENT", "FULL-TIME": "PERMANENT", "FULL TIME": "PERMANENT",
                    "FLOATER": "FLOATER", "FLOAT": "FLOATER", "FLOATING": "FLOATER",
                    "TEMP": "TEMP", "TEMPORARY": "TEMP", "AGENCY": "TEMP"}
SHIFTS = {"DAY": "DAY", "D": "DAY", "NIGHT": "NIGHT", "N": "NIGHT", "FLEX": "FLEX", "FLOAT": "FLEX"}


def flag(text: str | None) -> bool:
    return (text or "").strip().upper() in TRUE_WORDS


def norm_dept(text: str | None) -> str:
    t = (text or "").strip()
    return t.lstrip("0") or t if t.isdigit() else t


def _sick_balance(text: str) -> int | None:
    value = text.strip()
    return int(value.split(".")[0]) if re.fullmatch(r"[0-9]+(?:\.0+)?", value) else None


def _clinic_used(text: str) -> bool | None:
    value = text.strip().upper()
    if value in TRUE_WORDS:
        return True
    return False if value in {"N", "NO", "FALSE", "F", "0"} else None


ROSTER_REQUIRED = ("employee_id", "last_name", "first_name", "job_class", "union_member", "home_location",
                   "department", "shift", "employment_type", "hire_date", "status")


def _sniff(text: str) -> str:
    first = text.splitlines()[0] if text else ""
    return max(",;\t|", key=first.count)


def _as_of(column: str | None) -> date | None:
    m = re.search(r"(\d{4})_(\d{1,2})_(\d{1,2})$", column or "")
    try:
        return date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except ValueError:
        return None


SICK_DAYS_PER_YEAR = 10  # Article 14.3


def balances_for_period(rows: list[RosterRow], period_start: date, issues: list[str]) -> list[RosterRow]:
    """Balances are per calendar year (14.3, 14.4): a balance dated in an earlier year than the period is the
    new year's full entitlement. A roster with no balance column is reported; its sick absences are held."""
    if any(r.sick_days_remaining is None for r in rows):
        issues.append("Some sick_days_remaining values are unknown; cases that need this balance require review.")
    stale = {r.balance_as_of for r in rows if r.balance_as_of and r.balance_as_of.year < period_start.year}
    reset_clinic = any(r.clinic_balance_year and r.clinic_balance_year < period_start.year for r in rows)
    if not stale and not reset_clinic:
        return rows
    issues.append(f"Reset documented prior-year leave balances to the {period_start.year} annual entitlement.")
    updated = []
    for row in rows:
        sick = row.sick_days_remaining
        clinic = row.clinic_day_used
        if sick is not None and row.balance_as_of in stale:
            sick = SICK_DAYS_PER_YEAR
        if clinic is not None and row.clinic_balance_year and row.clinic_balance_year < period_start.year:
            clinic = False
        updated.append(replace(row, sick_days_remaining=sick, clinic_day_used=clinic))
    return updated


def read_roster(data_dir: Path, issues: list[str] | None = None) -> list[RosterRow]:
    path = data_dir / "hr" / "hr_roster.csv"
    observe.input_record(path, "CSV · HR roster")
    out = []
    text = path.read_text(encoding="utf-8-sig")
    delimiter = _sniff(text)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    headers = list(reader.fieldnames or [])
    reader.fieldnames = [re.sub(r"[\s-]+", "_", h.strip().lower()) for h in reader.fieldnames]
    missing = [c for c in ROSTER_REQUIRED if c not in reader.fieldnames]
    if missing and issues is not None:
        issues.append(f"hr_roster.csv has no {', '.join(missing)} column; those fields are blank for everyone")
    rows = [{k: (v or "").strip() for k, v in raw.items() if k} for raw in reader]
    for r in rows:
        for c in missing:
            r[c] = ""
    dayfirst = day_first([r.get(c, "") for r in rows for c in ("hire_date", "termination_date")])

    def when(text):
        try:
            return parse_date_in_order(text, dayfirst)
        except ValueError:
            return None

    sick_col = next((k for k in reader.fieldnames if k.startswith("sick_days_remaining")), None)
    clinic_col = next((k for k in reader.fieldnames if k.startswith("clinic_day_used")), None)
    clinic_year = re.search(r"_(\d{4})(?:_|$)", clinic_col or "")
    for name, col in (("sick_days_remaining", sick_col), ("clinic_day_used", clinic_col)):
        if col is None and issues is not None:
            issues.append(f"hr_roster.csv has no {name} column")
    for i, r in enumerate(rows, start=2):
        sick = _sick_balance(r[sick_col]) if sick_col else None
        clinic = _clinic_used(r[clinic_col]) if clinic_col else None
        if issues is not None:
            for col, value in ((sick_col, sick), (clinic_col, clinic)):
                if col and value is None:
                    issues.append(f"hr_roster.csv:{i}: {col} is blank or invalid; balance unknown")
        etype = r["employment_type"].upper()
        out.append(RosterRow(
            employee_id=r["employee_id"].upper(),
            last_name=r["last_name"],
            first_name=r["first_name"],
            middle_initial=r.get("middle_initial", ""),
            job_class=r["job_class"].title(),
            union_member=flag(r["union_member"]),
            local_member_no=r.get("local_member_no", ""),
            home_location=r["home_location"].upper(),
            department=norm_dept(r["department"]),
            shift=SHIFTS.get(r["shift"].upper(), r["shift"].upper()),
            employment_type=EMPLOYMENT_TYPES.get(etype, etype),
            hire_date=when(r["hire_date"]),
            status=r["status"].upper(),
            termination_date=when(r.get("termination_date")),
            sick_days_remaining=sick,
            clinic_day_used=clinic,
            primary_language=r.get("primary_language", ""),
            ref=f"hr_roster.csv:{i}",
            balance_as_of=_as_of(sick_col),
            clinic_balance_year=int(clinic_year[1]) if clinic_year else None,
        ))
    balance_dates = sorted({row.balance_as_of.isoformat() for row in out if row.balance_as_of})
    observe.input_record(path, "CSV · HR roster", len(out), 0, issues or [], headers=headers, delimiter=delimiter,
                         balance_as_of=", ".join(balance_dates) or None,
                         date_order="Day-first parser" if dayfirst else "Month-first parser")
    return out


@dataclass
class Punch:
    badge: str  # digits without leading zeros
    name: str
    site_text: str
    kind: str  # IN or OUT
    at: datetime  # naive local time
    device: str
    ref: str
    aware: datetime | None = None  # the stamp with its UTC offset, when the export carried one


def _badge(text: str) -> str:
    digits = re.sub(r"\D", "", text)
    return digits.lstrip("0") or "0"


def _punch_kind(text: str) -> str:
    t = text.strip().upper()
    if t in ("IN", "CLOCK_IN", "PUNCH_IN", "I"):
        return "IN"
    if t in ("OUT", "CLOCK_OUT", "PUNCH_OUT", "O"):
        return "OUT"
    return t


def _punch_aware(text: str) -> datetime | None:
    t = text.strip()
    if re.search(r"[+-]\d{2}:?\d{2}$|Z$", t):
        return datetime.fromisoformat(t.replace("Z", "+00:00"))
    return None


def _punch_time(text: str, reference: datetime | None = None) -> datetime:
    t = text.strip()
    if re.search(r"[+-]\d{2}:?\d{2}$|Z$", t):
        return datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(LOCAL_TZ).replace(tzinfo=None)
    stamp = parse_stamp(t.replace("T", " "), reference or datetime.now())
    if stamp is None:
        raise ValueError(f"unrecognised punch time {text!r}")
    return stamp


# both export layouts, keyed by our field name
PUNCH_COLUMNS = {
    "badge": ("badge_no", "EmpBadge"),
    "name": ("employee_name", "Name"),
    "site": ("site", "SiteCode"),
    "kind": ("punch_type", "Event"),
    "at": ("punch_time", "Timestamp"),
    "device": ("device_id", "Terminal"),
}


def _export_reference(texts: list[str]) -> datetime | None:
    """The moment a yearless punch ('12/30 06:00') is read against: a week after the latest punch in the
    export that carries its own year, so the year comes from the data and never from the machine clock."""
    full = []
    for t in texts:
        a = parse_stamp(t.strip().replace("T", " "), datetime(2000, 1, 1)) if not _punch_aware(t) else None
        b = parse_stamp(t.strip().replace("T", " "), datetime(2100, 1, 1)) if not _punch_aware(t) else None
        if a is not None and a == b:
            full.append(a)
    return max(full) + timedelta(days=7) if full else None


def read_punches(data_dir: Path, issues: list[str] | None = None) -> tuple[list[Punch], dict[str, str]]:
    ta = data_dir / "time_attendance"
    site_codes: dict[str, str] = {}
    codes_file = next(ta.glob("*site_code*.csv"), None)
    if codes_file:
        observe.input_record(codes_file, "CSV · clock site codes")
        with codes_file.open(encoding="utf-8-sig") as f:
            code_rows = csv.DictReader(f)
            count = 0
            for r in code_rows:
                site_codes[r["SiteCode"].strip()] = r["SiteName"].strip()
                count += 1
            observe.input_record(codes_file, "CSV · clock site codes", count, 0, headers=code_rows.fieldnames, delimiter=",")
    rows = []
    file_stats = {}
    for path in sorted(ta.glob("*punch*.csv")):
        observe.input_record(path, "CSV · time punches")
        with path.open(encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            file_stats[path] = {"accepted": 0, "rejected": 0, "issues": [], "headers": reader.fieldnames or []}
            cols = {k: next((c for c in names if c in reader.fieldnames), None) for k, names in PUNCH_COLUMNS.items()}
            if missing := [names[0] for k, names in PUNCH_COLUMNS.items() if cols[k] is None]:
                file_stats[path].update(rejected=None, issues=["Missing columns: " + ", ".join(missing)])
                if issues is None:
                    raise ValueError(f"{path.name} has no {', '.join(missing)} column")
                issues.append(f"{path.name}: no {', '.join(missing)} column; file not read")
                continue
            rows += [(path, i, r, cols) for i, r in enumerate(reader, start=2)]
    texts = [r[cols["at"]] for _, _, r, cols in rows]
    dayfirst = day_first([date_part(t) for t in texts if not _punch_aware(t)])
    stamps = [month_first(t) if dayfirst and not _punch_aware(t) else t for t in texts]
    reference = _export_reference(stamps)
    punches = []
    for (path, i, r, cols), stamp in zip(rows, stamps):
                try:
                    at = _punch_time(stamp, reference)
                except ValueError as e:
                    file_stats[path]["rejected"] += 1
                    file_stats[path]["issues"].append(f"Row {i}: {e}")
                    if issues is None:
                        raise
                    issues.append(f"{path.name}:{i}: {e}")
                    continue
                site = r[cols["site"]].strip()
                punches.append(Punch(
                    badge=_badge(r[cols["badge"]]),
                    name=r[cols["name"]].strip(),
                    site_text=site_codes.get(site, site),
                    kind=_punch_kind(r[cols["kind"]]),
                    at=at,
                    device=r[cols["device"]].strip(),
                    ref=f"{path.name}:{i}",
                    aware=_punch_aware(r[cols["at"]]),
                ))
                file_stats[path]["accepted"] += 1
    for path, stats in file_stats.items():
        observe.input_record(path, "CSV · time punches", delimiter=",", **stats)
    return punches, site_codes


@dataclass
class CalloutLogRow:
    row: int
    logged_at: datetime
    taken_by: str
    channel: str
    vm_received: datetime | None
    caller: str
    message: str
    sent_to_ops: str

    @property
    def ref(self) -> str:
        return str(self.row)


def _vm_time(text, logged_at: datetime) -> datetime | None:
    return parse_stamp(text, logged_at)

def _cell_date(v) -> date:
    d = _parse_date(v)
    if d is None:
        raise ValueError("empty date cell")
    return d

def _cell_time(v):
    return parse_time_of_day(v)


def _cell_time_or_none(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    return parse_time_of_day(v)

def read_callout_log(data_dir: Path) -> list[CalloutLogRow]:
    return read_callout_log_with_issues(data_dir)[0]


def _col_key(h) -> str:
    return re.sub(r"[^a-z]", "", str(h).lower()) if h is not None else ""


def read_callout_log_with_issues(data_dir: Path) -> tuple[list[CalloutLogRow], list[tuple[int, str]]]:
    path = next((data_dir / "callouts").glob("*.xlsx"), None)
    if path is None:
        return [], []
    observe.input_record(path, "XLSX · reception log")
    ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    # header cells matched ignoring case, spaces and punctuation ('Taken By', 'TAKEN_BY', 'taken by:')
    keys = [[_col_key(h) for h in r] for r in rows]
    start = next((i for i, k in enumerate(keys) if {"time", "caller", "message"} <= set(k)), None)
    if start is None:
        observe.input_record(path, "XLSX · reception log", 0, None, ["Missing Time, Caller and Message header."])
        return [], [(1, f"{path.name}: no header row with Time, Caller and Message columns")]
    idx = {k: i for i, k in enumerate(keys[start]) if k}

    def cell(r, key):
        i = idx.get(key)
        return r[i] if i is not None and i < len(r) else None

    out, skipped = [], []
    for n, r in enumerate(rows[start + 1:], start=start + 2):
        if not any(r):
            continue
        logged_time = _cell_time_or_none(cell(r, "time"))
        if logged_time is None:
            skipped.append((n, "no time in the Time column"))
            continue
        try:
            logged = datetime.combine(_cell_date(cell(r, "date")), logged_time)
        except ValueError as e:
            skipped.append((n, f"date not readable: {e}"))
            continue
        out.append(CalloutLogRow(
            row=n,
            logged_at=logged,
            taken_by=str(cell(r, "takenby") or "").strip(),
            channel=str(cell(r, "channel") or "").strip(),
            vm_received=_vm_time(cell(r, "vmreceived"), logged) if "vmreceived" in idx else None,
            caller=str(cell(r, "caller") or "").strip(),
            message=str(cell(r, "message") or "").strip(),
            sent_to_ops=str(cell(r, "senttoops") or "").strip(),
        ))
    observe.input_record(path, "XLSX · reception log", len(out), len(skipped), [f"Row {n}: {msg}" for n,msg in skipped],
                         headers=[str(h) for h in rows[start] if h is not None], sheet=ws.title)
    return out, skipped


@dataclass
class ChatMessage:
    at: datetime
    author: str
    text: str
    line: int

    @property
    def ref(self) -> str:
        # the README asks for the chat message timestamp as source_ref
        return self.at.strftime("%Y-%m-%d %H:%M:%S")


# iOS "[10/07/26, 9:47:00 PM] Name: text" (12 or 24 hour) and Android "10/07/26, 9:47 PM - Name: text"
CHAT_LINE = re.compile(
    r"^\[?(?P<d>\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4}),?\s+(?P<t>\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp]\.?\s?[Mm]\.?)?)\]?\s*(?:-\s*)?(?P<rest>.*)$")
LOOKS_LIKE_HEADER = re.compile(r"^\[?\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4}")


def read_chat(data_dir: Path) -> list[ChatMessage]:
    return read_chat_with_issues(data_dir)[0]


def read_chat_with_issues(data_dir: Path) -> tuple[list[ChatMessage], list[tuple[int, str]]]:
    """Messages, plus lines that look like a message header but could not be read (never glued silently)."""
    path = next((data_dir / "callouts").glob("*.txt"), None)
    if path is None:
        return [], []
    observe.input_record(path, "Text · manager chat")
    out: list[ChatMessage] = []
    issues: list[tuple[int, str]] = []
    lines = [raw.replace("\u200e", "").replace("\u200f", "").strip()
             for raw in path.read_text(encoding="utf-8-sig").splitlines()]
    dayfirst = day_first(m["d"] for line in lines if (m := CHAT_LINE.match(line)))
    for n, line in enumerate(lines, start=1):
        m = CHAT_LINE.match(line)
        if m:
            try:
                at = datetime.combine(parse_date_in_order(m["d"], dayfirst), parse_time_of_day(m["t"]))
            except ValueError:
                m = None
        if not m:
            if LOOKS_LIKE_HEADER.match(line):
                issues.append((n, line))
            elif out and line:  # continuation of a multi-line message
                out[-1].text += "\n" + line
            continue
        author, sep, text = m["rest"].partition(": ")
        if not sep:  # system line ("Messages and calls are end-to-end encrypted.")
            continue
        out.append(ChatMessage(at=at, author=author.strip(), text=text.strip(), line=n))
    observe.input_record(path, "Text · manager chat", len(out), len(issues),
                         [f"Line {n}: unrecognised message header" for n,_ in issues],
                         date_order="Day-first parser" if dayfirst else "Month-first parser")
    return out, issues


@dataclass
class BudgetRow:
    building_text: str
    position: str
    employee: str
    shift: str
    status: str
    weekly_hours: Decimal | None
    rate: Decimal | None
    ref: str


def read_labor_budget(data_dir: Path, issues: list[tuple[str, str]] | None = None) -> list[BudgetRow]:
    path = next((data_dir / "labor_budget").glob("*.xlsx"), None)
    if not path:
        return []
    observe.input_record(path, "XLSX · labor budget")
    workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        ws = workbook.worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
    finally:
        workbook.close()
    start = next((i for i, r in enumerate(rows) if r and _col_key(r[0]) == "building"), None)
    if start is None:
        observe.input_record(path, "XLSX · labor budget", 0, None, ["Missing Building header."])
        return []
    out = []
    warnings = []
    for n, r in enumerate(rows[start + 1:], start=start + 2):
        if len(r) < 3 or not r[0] or not str(r[2] or "").strip():  # blank or subtotal rows
            continue
        r = r + (None,) * max(0, 7 - len(r))
        numbers = []
        for letter, value in zip(("F", "G"), r[5:7]):
            try:
                number = Decimal(str(value))
                if not number.is_finite():
                    raise ValueError
            except (ArithmeticError, ValueError):
                number = None
                ref = f"{path.name}:{letter}{n}"
                issue = "No numeric budget value; a formula may lack a saved result."
                warnings.append(f"{ref}: {issue}")
                if issues is not None:
                    issues.append((ref, issue))
            numbers.append(number)
        out.append(BudgetRow(
            building_text=str(r[0]).strip(), position=str(r[1]).strip(), employee=str(r[2]).strip(),
            shift=str(r[3]).strip(), status=str(r[4]).strip(),
            weekly_hours=numbers[0], rate=numbers[1],
            ref=f"{path.name}:{n}",
        ))
    observe.input_record(path, "XLSX · labor budget", len(out), 0, issues=warnings, headers=[str(h) for h in rows[start] if h is not None],
                         sheet=ws.title)
    return out
