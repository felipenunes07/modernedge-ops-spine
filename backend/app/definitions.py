"""Metric methodology, the client's optional source document, and the applicable decisions."""

import os
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

router = APIRouter()
DECISIONS = Path(__file__).resolve().parents[1] / "docs" / "decisions.md"
IDENTITY = "Identity and buildings"
ATTENDANCE = "Attendance and entities"
CALLOUTS = "Call-outs"
FINANCE = "Coverage, billing and finance"

# Text used when the evaluator supplies the data folder without the companion definitions.
# Never label these implementation descriptions as quotations from a client document.
METRICS = {
    "contracted_headcount": ("Contracted headcount", "Day posts + night posts at period end", "Contract terms", ["Client agreement, Schedule B", "Effective amendments"], IDENTITY, "Apply the amendment effective at period end."),
    "active_headcount": ("Active headcount", "Count permanent employees assigned to the building at period end", "Roster-derived", ["HR roster", "Approved personnel actions"], IDENTITY, "Use the home building on the date being measured."),
    "headcount_variance": ("Headcount variance", "Active permanent employees − contracted posts", "Calculated", ["HR roster", "Client agreement, Schedule B"], IDENTITY, "Both counts use the same month-end building scope."),
    "scheduled_shifts": ("Scheduled shifts", "Sum of employed weekdays by home building for permanent employees", "Roster-derived", ["HR roster", "Approved personnel actions"], ATTENDANCE, "Allocate each employee to their assignment on that date."),
    "callout_shifts": ("Call-out shifts", "Count distinct qualifying absences by employee and service date", "Resolved records", ["Reception log", "Area managers’ chat", "HR roster"], CALLOUTS, "Merge corroborating reports of the same absence."),
    "callout_rate": ("Call-out rate", "Qualifying call-out shifts ÷ scheduled shifts", "Calculated", ["Reception log", "Area managers’ chat", "HR roster"], CALLOUTS, "Count a duplicate report once, including reports received through different channels."),
    "fill_rate": ("Fill rate", "Filled dispatch postings ÷ eligible dispatch postings", "Calculated", ["Dispatch postings"], FINANCE, "Include vacation cover and call-out cover. Exclude cancelled postings."),
    "overtime_hours": ("Overtime hours", "Overtime coverage shifts × 8 paid hours", "Calculated", ["Dispatch postings", "Time attendance"], ATTENDANCE, "A night shift belongs to its start date."),
    "overtime_dollars": ("Overtime dollars", "Sum of overtime hours × the covering worker’s rate × 1.5", "Calculated", ["Dispatch postings", "Wage schedule and rate card"], FINANCE, "Overtime wages exclude burden."),
    "revenue": ("Revenue", "Sum signed invoice lines for the service period", "Invoice register", ["Invoice register, all issuing entities"], FINANCE, "Use the service period of each line, including credits."),
    "labor_cost": ("Labor cost", "Sum ledger labor postings for the building’s department and service period", "General ledger", ["General ledger", "Department and building mapping"], FINANCE, "Keep shared-department costs unallocated when no reliable split exists."),
    "gross_margin": ("Gross margin", "Revenue − labor cost", "Calculated", ["Invoice register", "General ledger"], FINANCE, "Use ledger labor for margin. The roster wage comparison is an estimate."),
    "gross_margin_pct": ("Gross margin", "(Revenue − labor cost) ÷ revenue", "Calculated", ["Invoice register", "General ledger"], FINANCE, "Report the shared-department limitation where it applies."),
    "unbilled_coverage_count": ("Unbilled coverage", "Count filled billable postings without a matching invoice line", "Matched records", ["Dispatch postings", "Client agreement", "Invoice register"], FINANCE, "Check subsequent invoices for the same service date."),
    "unbilled_coverage_dollars": ("Unbilled coverage", "Sum each outstanding shift after rounding hours × base rate × overtime factor × burden factor × markup factor to cents", "Contract calculation", ["Dispatch postings", "Wage schedule and rate card", "Client agreement", "Invoice register"], FINANCE, "Round individual coverage charges before adding them."),
    "ar_aging": ("AR aging", "Sum signed open document balances by days past due at period end", "Receivables ledger", ["AR open-items reports"], FINANCE, "Age credit memos from their document date."),
}


def slug(heading):
    return re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")


def _client_definitions() -> str:
    if docs := os.getenv("KPI_DOCS_DIR"):
        directories = (Path(docs),)
    else:
        data = Path(os.getenv("DATA_DIR") or "./data").resolve()
        directories = (data.parent / "docs", data)
    for directory in directories:
        path = directory / "kpi_definitions.md"
        if path.is_file():
            return path.read_text(encoding="utf-8-sig")
    return ""


@router.get("/api/definitions")
def definitions():
    source = _client_definitions()
    parts = re.split(r"(?m)^\*\*([^*\n]+)\*\*\s*$", source)
    sections = {name: re.split(r"(?m)^#{1,6}[ \t]+", body, maxsplit=1)[0].strip()
                for name, body in zip(parts[1::2], parts[2::2])}
    result = {}
    for key, (heading, formula, basis, sources, section, decision) in METRICS.items():
        official = sections.get(heading)
        result[key] = dict(definition=official or formula, formula=formula, basis=basis,
                           sources=sources, decision=decision, decision_heading=section,
                           official=bool(official), decision_url="/api/definitions/decisions/" + slug(section))
    return {"document": "kpi_definitions.md" if source else "Implementation methodology", "metrics": result}


@router.get("/api/definitions/decisions", response_class=PlainTextResponse)
def decisions():
    return DECISIONS.read_text(encoding="utf-8")


@router.get("/api/definitions/decisions/{section}", response_class=PlainTextResponse)
def decision_section(section: str):
    sections = re.split(r"(?m)^(#{2,3} [^\n]+)$", decisions())
    for heading, body in zip(sections[1::2], sections[2::2]):
        if slug(heading) == section:
            return heading + "\n" + body
    raise HTTPException(404, "Decision section not found")
