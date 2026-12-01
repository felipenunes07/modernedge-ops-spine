"""Parsers for the three ERP print reports. Pure functions over the report text."""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from .timeparse import day_first, month_first


def money(text: str) -> Decimal:
    """'72,400.00' -> 72400.00 ; '(1,250.00)' -> -1250.00 ; '1250.00-' -> -1250.00"""
    t = text.strip().replace(",", "").replace("$", "").replace(" ", "")
    neg = False
    if t.upper().endswith("CR"):
        neg, t = True, t[:-2]
    elif t.upper().endswith("DR"):
        t = t[:-2]
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    if t.endswith("-"):
        neg, t = True, t[:-1]
    if t.startswith("-"):
        neg, t = True, t[1:]
    value = Decimal(t)
    return -value if neg else value


def us_date(text: str, dayfirst: bool = False) -> date | None:
    """Report dates: '10/31/26', '31-OCT-26', '2026-10-31', '2026-10-31T00:00:00', blank; '31/10/26' when the
    report writes day first (decided once per report by the caller)."""
    t = (text or "").strip()
    if not t:
        return None
    if dayfirst:
        t = month_first(t)
    t = re.split(r"[T ]\d{1,2}:\d{2}", t)[0]  # drop a time part
    for fmt in ("%m/%d/%y", "%m/%d/%Y", "%d-%b-%y", "%d-%b-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(t.title() if "-" in t and fmt.startswith("%d-%b") else t, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {text!r}")


MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def norm_period(text: str) -> str:
    """'2026-10', '10/2026', 'Oct-2026', 'October 2026', '202610' -> '2026-10'. Anything else is returned as is."""
    t = (text or "").strip().upper()
    if m := re.fullmatch(r"(\d{4})[-/.]?(\d{1,2})", t):
        return f"{m[1]}-{int(m[2]):02d}"
    if m := re.fullmatch(r"(\d{1,2})[-/.](\d{4})", t):
        return f"{m[2]}-{int(m[1]):02d}"
    if m := re.fullmatch(r"([A-Z]{3})[A-Z]*[-/ .,]*(\d{4})", t):
        if m[1] in MONTHS:
            return f"{m[2]}-{MONTHS[m[1]]:02d}"
    return (text or "").strip()


@dataclass(frozen=True)
class InvoiceLine:
    entity: str
    invoice: str
    invoice_date: date
    customer_no: str
    customer: str
    service_period: str
    site: str
    line: int
    type: str
    service_date: date | None
    description: str
    amount: Decimal

    @property
    def ref(self) -> str:
        return f"{self.entity}/{self.invoice}#{self.line}"

    @property
    def posting_ref(self) -> str | None:
        m = re.search(r"\bref(?:erence)?\s*(?:[:=#]\s*|\s+)([\w][\w./:-]*)", self.description, re.I)
        return m.group(1).rstrip(".:") if m else None


def merge_invoice_registers(current: list[InvoiceLine], following: list[InvoiceLine], log) -> list[InvoiceLine]:
    """One line per issuer, invoice and position across overlapping register extracts."""
    distinct = {}
    for line in current + following:
        original = distinct.setdefault(line.ref, line)
        if original != line:
            log.add(f"{line.entity}/INV_REG", line.ref, "inconsistent copies of one invoice line",
                    "first register occurrence retained for reconciliation", 0.4)
    return list(distinct.values())


def _key(h: str) -> str:
    return re.sub(r"[^a-z]", "", h.lower())


def parse_invoice_register(entity: str, text: str, issues: list[str] | None = None) -> list[InvoiceLine]:
    """CSV under a printed banner. Banners and the header can repeat at page breaks, so only rows
    with the header's column count, other than the header itself, are read. Header cells are matched
    by name, ignoring case, spaces, quotes and a byte-order mark."""
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if _key(l.split(",")[0]) == "invoice" and "amount" in l.lower())
    header = [_key(h) for h in next(csv.reader([lines[start]]))]
    rows = []
    for raw in csv.reader(io.StringIO("\n".join(lines[start + 1:]))):
        cells = [c.strip() for c in raw]
        if len(cells) < len(header) or [_key(c) for c in cells[:len(header)]] == header:
            continue  # banner, blank line, repeated header
        r = dict(zip(header, cells))
        if r["invoice"]:  # not the REPORT TOTAL row
            rows.append(r)
    dayfirst = day_first([r[c] for r in rows for c in ("invdate", "svcdate")])
    out = []
    for r in rows:
        try:
            out.append(_invoice_line(entity, r, dayfirst))
        except (ValueError, ArithmeticError) as e:
            if issues is None:
                raise
            issues.append(f"{r['invoice']}: {e}")
    return out


def _invoice_line(entity: str, r: dict, dayfirst: bool) -> InvoiceLine:
    return InvoiceLine(
            entity=entity,
            invoice=r["invoice"],
            invoice_date=us_date(r["invdate"], dayfirst),
            customer_no=r["custno"],
            customer=r["customer"],
            service_period=norm_period(r["svcperiod"]),
            site=r["site"],
            line=int(float(r["ln"] or 0)),
            type=r["type"].upper(),
            service_date=us_date(r["svcdate"], dayfirst),
            description=r["description"],
            amount=money(r["amount"]) if r["amount"] else Decimal(0),
        )


def register_total(text: str) -> Decimal | None:
    m = re.search(r"REPORT TOTAL,\"?([$\d,().\s-]+(?:CR)?)\"?", text)
    return money(m.group(1)) if m else None


@dataclass(frozen=True)
class ArDoc:
    entity: str
    customer_no: str
    customer: str
    doc_type: str  # INV, PMT, CM, ...
    doc_no: str
    apply_to: str
    doc_date: date
    due_date: date | None
    amount: Decimal


AR_TYPES = {"INV": "INV", "INVOICE": "INV", "DM": "DM", "DEBIT": "DM", "DEBITMEMO": "DM",
            "PMT": "PMT", "PAY": "PMT", "PAYMENT": "PMT", "RCPT": "PMT", "RECEIPT": "PMT", "CASH": "PMT",
            "CM": "CM", "CREDIT": "CM", "CREDITMEMO": "CM"}


def parse_ar_open(text: str, issues: list[str] | None = None) -> list[ArDoc]:
    rows = []
    lines = [l for l in text.lstrip("\ufeff").splitlines() if l.strip() and not l.startswith("***")]
    start = next(i for i, l in enumerate(lines) if "|" in l and "DOC_NO" in l.upper())
    header = [h.strip().upper() for h in lines[start].strip().strip("|").split("|")]
    for l in lines[start + 1:]:
        cells = [c.strip() for c in l.strip().split("|")]
        if len(cells) == len(header) + 1 and cells[-1] == "":
            cells = cells[:-1]  # a trailing separator
        if cells and cells[0] == "" and len(cells) == len(header) + 1:
            cells = cells[1:]  # a leading separator
        if len(cells) != len(header) or [c.upper() for c in cells] == header:
            continue  # banner or repeated header at a page break
        rows.append(dict(zip(header, cells)))
    dayfirst = day_first([r.get(c, "") for r in rows for c in ("DOC_DATE", "DUE_DATE")])
    out = []
    for r in rows:
        try:
            out.append(_ar_doc(r, dayfirst))
        except (ValueError, ArithmeticError) as e:
            if issues is None:
                raise
            issues.append(f"{r['DOC_NO']}: {e}")
    return out


def _ar_doc(r: dict, dayfirst: bool) -> ArDoc:
    kind = re.sub(r"[^A-Z]", "", r["DOC_TYPE"].upper())
    return ArDoc(
        entity=r["ENTITY"],
        customer_no=r["CUST_NO"],
        customer=r["CUST_NAME"],
        doc_type=AR_TYPES.get(kind, kind),
        doc_no=r["DOC_NO"],
        apply_to=r.get("APPLY_TO", ""),
        doc_date=us_date(r["DOC_DATE"], dayfirst),
        due_date=us_date(r.get("DUE_DATE", ""), dayfirst),
        amount=money(r["AMOUNT"]) if r["AMOUNT"] else Decimal(0),
    )


def ar_record_count(text: str) -> int | None:
    m = re.search(r"(\d+) RECORDS", text)
    return int(m.group(1)) if m else None


@dataclass(frozen=True)
class GlLine:
    entity: str
    dept: str
    account: str
    account_name: str
    week_ending: date
    amount: Decimal

    @property
    def ref(self) -> str:
        return f"{self.entity}/GL/{self.dept}/{self.account}/{self.week_ending.isoformat()}"


_AMOUNT = r"\(?-?\$?[\d,]+\.\d{2}\)?-?(?:\s?(?:CR|DR))?"
_GL_AMOUNT = r"\(?-?\$?\d[\d,]*(?:\.\d{2})?\)?-?(?:\s?(?:CR|DR))?"  # a ledger row may print whole dollars
GL_ROW = re.compile(
    r"^\s*(?P<dept>[0-9A-Z]{2,8})\s+(?P<acct>\d{3,})\s+(?P<name>.+?)\s+(?P<wk>\d{1,2}/\d{1,2}/\d{2,4})"
    r"(?:\s+[\d.,]+)*?\s+(?P<amt>" + _GL_AMOUNT + r")\s*$")
GL_ROW_HEAD = re.compile(r"^\s*(?P<dept>[0-9A-Z]{2,8})\s+(?P<acct>\d{3,})\s+(?P<name>\S.*?)\s*$")  # name wraps
GL_ROW_TAIL = re.compile(r"^\s+(?P<name>\S.*?)\s+(?P<wk>\d{1,2}/\d{1,2}/\d{2,4})(?:\s+[\d.,]+)*?\s+(?P<amt>" + _GL_AMOUNT + r")\s*$")
GL_DEPT_TOTAL = re.compile(r"^\s*DEPT\s+(?P<dept>[0-9A-Z]+)\s+TOTAL\s+(?P<amt>" + _AMOUNT + r")\s*$")
GL_ENTITY_TOTAL = re.compile(r"^\s*ENTITY TOTAL\s+(?P<amt>" + _AMOUNT + r")\s*$")


@dataclass
class GlReport:
    lines: list[GlLine]
    dept_totals: dict[str, Decimal]
    entity_total: Decimal | None
    unparsed: list[str] = field(default_factory=list)


def _dept(text: str) -> str:
    return text.lstrip("0") or text


def parse_gl_labor(entity: str, text: str) -> GlReport:
    """Fixed-width print layout. Subtotal rows are skipped (they would count twice); a row whose account name
    wraps onto the next line is joined; a line that looks like data but cannot be read is returned in unparsed."""
    lines, dept_totals, entity_total, unparsed = [], {}, None, []
    pending = None
    dayfirst = day_first(re.findall(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b", text))
    for raw in text.splitlines():
        try:
            pending = _gl_line(entity, raw, pending, dayfirst, lines, dept_totals, unparsed)
        except (ValueError, ArithmeticError):
            unparsed.append(raw.strip())
            pending = None
        if m := GL_ENTITY_TOTAL.match(raw):
            entity_total = money(m["amt"])
    if pending:
        unparsed.append(pending[3])
    return GlReport(lines, dept_totals, entity_total, unparsed)


def _gl_line(entity, raw, pending, dayfirst, lines, dept_totals, unparsed):
    """One line of the GL print; returns the wrapped row still waiting for its second half, if any."""
    if pending and not GL_ROW_TAIL.match(raw):  # a wrapped row whose second half never came
        unparsed.append(pending[3])
        pending = None
    if m := GL_DEPT_TOTAL.match(raw):
        dept_totals[_dept(m["dept"])] = money(m["amt"])
    elif GL_ENTITY_TOTAL.match(raw):
        pass
    elif m := GL_ROW.match(raw):
        if not re.search(r"\bSUBTOTAL\b|\bTOTAL\b", m["name"].upper()):
            lines.append(GlLine(entity, _dept(m["dept"]), m["acct"], m["name"].strip(), us_date(m["wk"], dayfirst),
                                money(m["amt"])))
        return None
    elif pending and (m := GL_ROW_TAIL.match(raw)):
        dept, acct, name, _ = pending
        lines.append(GlLine(entity, dept, acct, f"{name} {m['name'].strip()}", us_date(m["wk"], dayfirst),
                            money(m["amt"])))
        return None
    elif (m := GL_ROW_HEAD.match(raw)) and not re.search(_AMOUNT + r"\s*$", raw) and m["dept"] != "DEPT":
        return (_dept(m["dept"]), m["acct"], m["name"].rstrip(" -"), raw.strip())
    elif re.search(r"\d", raw) and re.search(_AMOUNT + r"\s*$", raw) and not re.search(r"PAGE|TOTAL", raw.upper()):
        unparsed.append(raw.strip())
    return pending
