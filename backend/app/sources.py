"""Readers for the client files in DATA_DIR. Each returns plain records with a source reference."""

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl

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
    sick_days_remaining: int
    clinic_day_used: bool
    primary_language: str
    ref: str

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


def _int(text: str | None) -> int:
    try:
        return int(float((text or "0").strip() or 0))
    except ValueError:
        return 0


def read_roster(data_dir: Path) -> list[RosterRow]:
    path = data_dir / "hr" / "hr_roster.csv"
    out = []
    with path.open(encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        reader.fieldnames = [h.strip().lower() for h in reader.fieldnames]
        rows = [{k: (v or "").strip() for k, v in raw.items() if k} for raw in reader]
        dayfirst = day_first([r.get(c, "") for r in rows for c in ("hire_date", "termination_date")])

        def when(text):
            try:
                return parse_date_in_order(text, dayfirst)
            except ValueError:
                return None

        for i, r in enumerate(rows, start=2):
            sick_col = next((k for k in r if k.startswith("sick_days_remaining")), None)
            clinic_col = next((k for k in r if k.startswith("clinic_day_used")), None)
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
                sick_days_remaining=_int(r[sick_col]) if sick_col else 0,
                clinic_day_used=flag(r[clinic_col]) if clinic_col else False,
                primary_language=r.get("primary_language", ""),
                ref=f"hr_roster.csv:{i}",
            ))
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
        with codes_file.open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                site_codes[r["SiteCode"].strip()] = r["SiteName"].strip()
    rows = []
    for path in sorted(ta.glob("*punch*.csv")):
        with path.open(encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            cols = {k: next(c for c in names if c in reader.fieldnames) for k, names in PUNCH_COLUMNS.items()}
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


def read_callout_log_with_issues(data_dir: Path) -> tuple[list[CalloutLogRow], list[tuple[int, str]]]:
    path = next((data_dir / "callouts").glob("*.xlsx"), None)
    if path is None:
        return [], []
    ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    header = [str(h).strip() if h is not None else "" for h in rows[0]]
    idx = {h: i for i, h in enumerate(header)}
    out, skipped = [], []
    for n, r in enumerate(rows[1:], start=2):
        if not any(r):
            continue
        logged_time = _cell_time_or_none(r[idx["Time"]])
        if logged_time is None:
            skipped.append((n, "no time in the Time column"))
            continue
        logged = datetime.combine(_cell_date(r[idx["Date"]]), logged_time)
        out.append(CalloutLogRow(
            row=n,
            logged_at=logged,
            taken_by=str(r[idx.get("Taken By")] or "").strip(),
            channel=str(r[idx["Channel"]] or "").strip(),
            vm_received=_vm_time(r[idx["VM Received"]], logged) if "VM Received" in idx else None,
            caller=str(r[idx["Caller"]] or "").strip(),
            message=str(r[idx["Message"]] or "").strip(),
            sent_to_ops=str(r[idx.get("Sent to Ops")] or "").strip() if "Sent to Ops" in idx else "",
        ))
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
    return out, issues


@dataclass
class BudgetRow:
    building_text: str
    position: str
    employee: str
    shift: str
    status: str
    weekly_hours: Decimal
    rate: Decimal
    ref: str


def read_labor_budget(data_dir: Path) -> list[BudgetRow]:
    path = next((data_dir / "labor_budget").glob("*.xlsx"), None)
    if not path:
        return []
    ws = openpyxl.load_workbook(path, data_only=False).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    start = next(i for i, r in enumerate(rows) if r and r[0] == "Building")
    out = []
    for n, r in enumerate(rows[start + 1:], start=start + 2):
        if not r or not r[0] or not r[2]:  # blank or subtotal rows
            continue
        out.append(BudgetRow(
            building_text=str(r[0]).strip(), position=str(r[1]).strip(), employee=str(r[2]).strip(),
            shift=str(r[3]).strip(), status=str(r[4]).strip(),
            weekly_hours=Decimal(str(r[5] or 0)), rate=Decimal(str(r[6] or 0)),
            ref=f"{path.name}:{n}",
        ))
    return out
