"""Readers for the client files in DATA_DIR. Each returns plain records with a source reference."""

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl

LOCAL_TZ = ZoneInfo("America/New_York")


def parse_date(text: str | None) -> date | None:
    text = (text or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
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


def read_roster(data_dir: Path) -> list[RosterRow]:
    path = data_dir / "hr" / "hr_roster.csv"
    out = []
    with path.open(encoding="utf-8-sig") as f:
        for i, r in enumerate(csv.DictReader(f), start=2):
            sick_col = next((k for k in r if k.startswith("sick_days_remaining")), None)
            clinic_col = next((k for k in r if k.startswith("clinic_day_used")), None)
            out.append(RosterRow(
                employee_id=r["employee_id"].strip(),
                last_name=r["last_name"].strip(),
                first_name=r["first_name"].strip(),
                middle_initial=(r.get("middle_initial") or "").strip(),
                job_class=r["job_class"].strip().title(),
                union_member=r["union_member"].strip().upper() == "Y",
                local_member_no=(r.get("local_member_no") or "").strip(),
                home_location=r["home_location"].strip().upper(),
                department=r["department"].strip(),
                shift=r["shift"].strip().upper(),
                employment_type=r["employment_type"].strip().upper(),
                hire_date=parse_date(r["hire_date"]),
                status=r["status"].strip().upper(),
                termination_date=parse_date(r.get("termination_date")),
                sick_days_remaining=int(r[sick_col] or 0) if sick_col else 0,
                clinic_day_used=(r[clinic_col] or "").strip().upper() == "Y" if clinic_col else False,
                primary_language=(r.get("primary_language") or "").strip(),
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


def _punch_time(text: str) -> datetime:
    t = text.strip()
    if re.search(r"[+-]\d{2}:?\d{2}$|Z$", t):
        return datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(LOCAL_TZ).replace(tzinfo=None)
    for fmt in ("%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    raise ValueError(f"unrecognised punch time {text!r}")


# both export layouts, keyed by our field name
PUNCH_COLUMNS = {
    "badge": ("badge_no", "EmpBadge"),
    "name": ("employee_name", "Name"),
    "site": ("site", "SiteCode"),
    "kind": ("punch_type", "Event"),
    "at": ("punch_time", "Timestamp"),
    "device": ("device_id", "Terminal"),
}


def read_punches(data_dir: Path) -> tuple[list[Punch], dict[str, str]]:
    ta = data_dir / "time_attendance"
    site_codes: dict[str, str] = {}
    codes_file = next(ta.glob("*site_code*.csv"), None)
    if codes_file:
        with codes_file.open(encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                site_codes[r["SiteCode"].strip()] = r["SiteName"].strip()
    punches = []
    for path in sorted(ta.glob("*punch*.csv")):
        with path.open(encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            cols = {k: next(c for c in names if c in reader.fieldnames) for k, names in PUNCH_COLUMNS.items()}
            for i, r in enumerate(reader, start=2):
                site = r[cols["site"]].strip()
                punches.append(Punch(
                    badge=_badge(r[cols["badge"]]),
                    name=r[cols["name"]].strip(),
                    site_text=site_codes.get(site, site),
                    kind=_punch_kind(r[cols["kind"]]),
                    at=_punch_time(r[cols["at"]]),
                    device=r[cols["device"]].strip(),
                    ref=f"{path.name}:{i}",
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
    """'10/05 22:00' has no year: it is the latest such moment not after the log entry."""
    if text is None or str(text).strip() == "":
        return None
    if isinstance(text, datetime):
        return text
    m = re.match(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\s+(\d{1,2}):(\d{2})", str(text).strip())
    if not m:
        return None
    year = int(m[3]) if m[3] else logged_at.year
    if year < 100:
        year += 2000
    vm = datetime(year, int(m[1]), int(m[2]), int(m[4]), int(m[5]))
    if not m[3] and vm > logged_at + timedelta(days=1):  # "12/31" read in January; minutes of clock skew are not a year
        vm = vm.replace(year=year - 1)
    return vm


def _cell_date(v) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return datetime.strptime(str(v).strip(), "%m/%d/%Y").date()


def _cell_time(v):
    if isinstance(v, datetime):
        return v.time()
    if hasattr(v, "hour"):
        return v
    t = str(v).strip().upper()
    for fmt in ("%I:%M %p", "%H:%M", "%I:%M%p", "%H:%M:%S"):
        try:
            return datetime.strptime(t, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"unrecognised time {v!r}")


def read_callout_log(data_dir: Path) -> list[CalloutLogRow]:
    path = next((data_dir / "callouts").glob("*.xlsx"))
    ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    header = [str(h).strip() if h is not None else "" for h in rows[0]]
    idx = {h: i for i, h in enumerate(header)}
    out = []
    for n, r in enumerate(rows[1:], start=2):
        if not any(r):
            continue
        logged = datetime.combine(_cell_date(r[idx["Date"]]), _cell_time(r[idx["Time"]]))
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
    return out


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
    r"^\[?(?P<d>\d{1,2}/\d{1,2}/\d{2,4}),\s*(?P<t>\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AaPp]\.?[Mm]\.?)?)\]?\s*(?:-\s*)?(?P<rest>.*)$")


def read_chat(data_dir: Path) -> list[ChatMessage]:
    path = next((data_dir / "callouts").glob("*.txt"))
    out: list[ChatMessage] = []
    for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = line.replace("‎", "").strip()
        m = CHAT_LINE.match(line)
        if not m:
            if out and line:  # continuation of a multi-line message
                out[-1].text += "\n" + line
            continue
        d = m["d"]
        fmt_d = "%m/%d/%y" if len(d.split("/")[-1]) == 2 else "%m/%d/%Y"
        t = m["t"].upper().replace(" ", "").replace(".", "")
        twelve = t.endswith(("AM", "PM"))
        fmt_t = ("%I:%M:%S" if t.count(":") == 2 else "%I:%M") + ("%p" if twelve else "")
        if not twelve:
            fmt_t = fmt_t.replace("%I", "%H")
        at = datetime.strptime(f"{d} {t}", f"{fmt_d} {fmt_t}")
        rest = m["rest"]
        author, sep, text = rest.partition(": ")
        if not sep:  # system line ("Messages and calls are end-to-end encrypted.")
            continue
        out.append(ChatMessage(at=at, author=author.strip(), text=text.strip(), line=n))
    return out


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
