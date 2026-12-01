"""One parser for every date and time the client files carry.

Spreadsheet cells arrive as time/datetime objects, Excel serial numbers, day fractions or typed text;
chat exports put a narrow no-break space before AM/PM; voicemail stamps may lack a year or seconds.
Every reader goes through here so a new format is fixed once.
"""

import re
from datetime import date, datetime, time, timedelta

EXCEL_EPOCH = date(1899, 12, 30)
_SPACES = re.compile(r"[\s   ]+")
_TIME_FORMATS = ("%I:%M:%S %p", "%I:%M %p", "%I:%M:%S%p", "%I:%M%p", "%H:%M:%S", "%H:%M")
_DATE_FORMATS = ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d", "%d-%b-%y", "%d-%b-%Y", "%m-%d-%Y", "%Y/%m/%d",
                 "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%d/%m/%Y", "%d.%m.%Y")  # day-first only when month-first fails


def clean(text: str) -> str:
    t = _SPACES.sub(" ", str(text)).strip()
    return re.sub(r"\b([AaPp])\.?\s*[Mm]\.?", lambda m: f" {m.group(1).upper()}M", t).replace("  ", " ").strip()


def parse_time_of_day(value) -> time:
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1:
        seconds = round(value * 86400)
        return (datetime.min + timedelta(seconds=seconds)).time()
    t = clean(value).upper()
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(t, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"unrecognised time {value!r}")


_NUMERIC_DATE = re.compile(r"^(\d{1,2})([/.-])(\d{1,2})\2(\d{2,4})$")


def day_first(texts) -> bool:
    """Whether a file writes numeric dates day first: decided once for the whole file, because '05/10/26' alone
    cannot tell. A first number above 12 means day first; otherwise month first (the US export default). A file
    that shows both (a hand-merged export) is read line by line instead, where only unambiguous dates are sure."""
    pairs = [(int(m[1]), int(m[3])) for t in texts if (m := _NUMERIC_DATE.match(clean(t)))]
    return any(a > 12 for a, _ in pairs) and not any(b > 12 for _, b in pairs)


def month_first(text: str) -> str:
    """'13/10/2026 06:46' -> '10/13/2026 06:46': a day-first date at the start of a cell, rewritten month first."""
    return re.sub(r"^(\d{1,2})([/.-])(\d{1,2})\2(\d{2,4})", r"\3\2\1\2\4", clean(text))


def date_part(text: str) -> str:
    return re.split(r"[ T,]", clean(text), maxsplit=1)[0]


def parse_date_in_order(value, dayfirst: bool) -> date | None:
    if dayfirst and isinstance(value, str):
        value = month_first(value)
    return parse_date(value)


def parse_date(value) -> date | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 59:
        return EXCEL_EPOCH + timedelta(days=int(value))
    t = clean(value)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(t.title() if "-" in t and t[2:3] == "-" and t[3:4].isalpha() else t, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {value!r}")


_STAMP = re.compile(r"^(?P<d>\d{1,4}[/-]\d{1,2}(?:[/-]\d{2,4})?)[ T,]+(?P<t>\d{1,2}:\d{2}(?::\d{2})?(?: ?[AP]M)?)$")


def parse_stamp(value, reference: datetime) -> datetime | None:
    """A date and time, possibly without a year ('10/05 22:00'). A missing year is the one that puts the
    stamp closest before the reference moment (a voicemail is transcribed after it was left)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 59:  # Excel serial date-time
        return datetime.combine(EXCEL_EPOCH, time()) + timedelta(days=float(value))
    text = clean(value).upper()
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?(?: ?[AP]M)?", text):  # time only: the latest such moment before reading
        t = datetime.combine(reference.date(), parse_time_of_day(text))
        return t if t <= reference else t - timedelta(days=1)
    m = _STAMP.match(text)
    if not m:
        return None
    d_text, t_part = m["d"], parse_time_of_day(m["t"])
    parts = re.split(r"[/-]", d_text)
    if len(parts) == 2:
        month, day = int(parts[0]), int(parts[1])
        for year in (reference.year, reference.year - 1):
            try:
                stamp = datetime.combine(date(year, month, day), t_part)
            except ValueError:
                continue
            if stamp <= reference + timedelta(days=1):  # minutes of phone-clock skew are not a year
                return stamp
        return None
    return datetime.combine(parse_date(d_text), t_part)
