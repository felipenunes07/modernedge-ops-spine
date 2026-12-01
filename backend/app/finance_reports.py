"""Parsers for the three ERP print reports. Pure functions over the report text."""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal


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


def us_date(text: str) -> date | None:
    t = text.strip()
    if not t:
        return None
    for fmt in ("%m/%d/%y", "%m/%d/%Y", "%d-%b-%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(t.title() if "-" in t and fmt == "%d-%b-%y" else t, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {text!r}")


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
        return f"{self.invoice}#{self.line}"

    @property
    def posting_ref(self) -> str | None:
        m = re.search(r"\bref\s+(P-[\w-]+)", self.description)
        return m.group(1) if m else None


def parse_invoice_register(entity: str, text: str) -> list[InvoiceLine]:
    """CSV under a printed banner. Banners and the header can repeat at page breaks, so only rows
    with the header's column count, other than the header itself, are read."""
    lines = text.splitlines()
    header_line = next(l for l in lines if l.startswith("Invoice,"))
    header = next(csv.reader([header_line]))
    out = []
    for raw in csv.reader(lines[lines.index(header_line) + 1:]):
        if len(raw) != len(header) or raw == header:
            continue
        r = dict(zip(header, raw))
        if not r["Invoice"].strip():  # REPORT TOTAL row
            continue
        out.append(InvoiceLine(
            entity=entity,
            invoice=r["Invoice"].strip(),
            invoice_date=us_date(r["Inv Date"]),
            customer_no=r["Cust No"].strip(),
            customer=r["Customer"].strip(),
            service_period=r["Svc Period"].strip(),
            site=r["Site"].strip(),
            line=int(r["Ln"]),
            type=r["Type"].strip().upper(),
            service_date=us_date(r["Svc Date"]),
            description=r["Description"].strip(),
            amount=money(r["Amount"]),
        ))
    return out


def register_total(text: str) -> Decimal | None:
    m = re.search(r"REPORT TOTAL,\"?([\d,().-]+)\"?", text)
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


def parse_ar_open(text: str) -> list[ArDoc]:
    out = []
    lines = [l for l in text.splitlines() if l.strip() and not l.startswith("***")]
    start = next(i for i, l in enumerate(lines) if "|" in l and "DOC_NO" in l.upper())
    header = [h.strip().upper() for h in lines[start].split("|")]
    for l in lines[start + 1:]:
        cells = [c.strip() for c in l.split("|")]
        if len(cells) != len(header) or [c.upper() for c in cells] == header:
            continue  # banner or repeated header at a page break
        r = dict(zip(header, cells))
        out.append(ArDoc(
            entity=r["ENTITY"],
            customer_no=r["CUST_NO"],
            customer=r["CUST_NAME"],
            doc_type=r["DOC_TYPE"].upper(),
            doc_no=r["DOC_NO"],
            apply_to=r.get("APPLY_TO", ""),
            doc_date=us_date(r["DOC_DATE"]),
            due_date=us_date(r.get("DUE_DATE", "")),
            amount=money(r["AMOUNT"]),
        ))
    return out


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


GL_ROW = re.compile(
    r"^(?P<dept>\d{3,})\s+(?P<acct>\d{3,})\s+(?P<name>.+?)\s+(?P<wk>\d{2}/\d{2}/\d{2,4})\s+(?P<amt>[\d,().-]+)\s*$"
)
GL_DEPT_TOTAL = re.compile(r"^\s+DEPT\s+(?P<dept>\d+)\s+TOTAL\s+(?P<amt>[\d,().-]+)\s*$")
GL_ENTITY_TOTAL = re.compile(r"^\s+ENTITY TOTAL\s+(?P<amt>[\d,().-]+)\s*$")


@dataclass
class GlReport:
    lines: list[GlLine]
    dept_totals: dict[str, Decimal]
    entity_total: Decimal | None


def parse_gl_labor(entity: str, text: str) -> GlReport:
    lines, dept_totals, entity_total = [], {}, None
    for raw in text.splitlines():
        if m := GL_ROW.match(raw):
            lines.append(GlLine(entity, m["dept"].lstrip("0") or m["dept"], m["acct"], m["name"].strip(), us_date(m["wk"]), money(m["amt"])))
        elif m := GL_DEPT_TOTAL.match(raw):
            dept_totals[m["dept"].lstrip("0") or m["dept"]] = money(m["amt"])
        elif m := GL_ENTITY_TOTAL.match(raw):
            entity_total = money(m["amt"])
    return GlReport(lines, dept_totals, entity_total)
