"""Inputs shaped a little differently than the sample: the unseen dataset has 'the same structure', not the same bytes."""

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.exceptions import ExceptionLog
from app.sources import read_roster

HEADER = ("employee_id,last_name,first_name,middle_initial,job_class,union_member,local_member_no,home_location,"
          "department,shift,employment_type,hire_date,status,termination_date,sick_days_remaining_2026_10_01,"
          "clinic_day_used_2026,primary_language")


def roster(tmp_path, *rows, header=HEADER):
    (tmp_path / "hr").mkdir(exist_ok=True)
    (tmp_path / "hr" / "hr_roster.csv").write_text("﻿" + header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return read_roster(tmp_path)


def test_roster_flag_and_type_spellings(tmp_path):
    rows = roster(tmp_path,
                  "E1,A,B,,CLEANER,Yes,L-1,BLD-01,410,day,Permanent,2020-01-01,Active,,4,yes,English",
                  "E2,C,D,,porter,TRUE,L-2,BLD-01,410,Night,PERM,01/15/2021,ACTIVE,,,N,English",
                  "E3,E,F,,Cleaner,N,,FLOAT,490,FLEX,Float,2026-05-11,ACTIVE,,0,0,English",
                  "E4,G,H,,Cleaner,No,,FLOAT,490,FLEX,Temporary,2026-05-11,ACTIVE,,0,,English")
    got = [(r.job_class, r.union_member, r.shift, r.employment_type, r.hire_date, r.status, r.sick_days_remaining,
            r.clinic_day_used) for r in rows]
    assert got == [
        ("Cleaner", True, "DAY", "PERMANENT", date(2020, 1, 1), "ACTIVE", 4, True),
        ("Porter", True, "NIGHT", "PERMANENT", date(2021, 1, 15), "ACTIVE", None, False),
        ("Cleaner", False, "FLEX", "FLOATER", date(2026, 5, 11), "ACTIVE", 0, False),
        ("Cleaner", False, "FLEX", "TEMP", date(2026, 5, 11), "ACTIVE", 0, None),
    ]


def test_roster_headers_with_spaces_and_case(tmp_path):
    header = " Employee_ID , Last_Name,First_Name,Middle_Initial,Job_Class,Union_Member,Local_Member_No,Home_Location," \
             "Department,Shift,Employment_Type,Hire_Date,Status,Termination_Date,Sick_Days_Remaining_2026_10_01," \
             "Clinic_Day_Used_2026,Primary_Language"
    rows = roster(tmp_path, "E1,A,B,,Cleaner,Y,L-1,BLD-01,410,DAY,PERMANENT,2020-01-01,ACTIVE,,4,N,English", header=header)
    assert (rows[0].employee_id, rows[0].sick_days_remaining) == ("E1", 4)


def test_unknown_job_class_is_an_exception_not_a_crash():
    from app.contracts import WageSchedule
    from app.coverage import base_rate
    w = WageSchedule({"Cleaner": Decimal("24.10")}, {"Cleaner": Decimal("21.00")}, Decimal("0.32"), Decimal("0.18"))
    emp = SimpleNamespace(hr=SimpleNamespace(job_class="Window Washer", union_member=True, employment_type="PERMANENT"))
    assert base_rate(emp, w) is None


def test_invoice_line_without_a_service_period_is_flagged_not_dropped_silently():
    from app.finance_reports import InvoiceLine
    from app.kpis import compute_kpis
    terms = SimpleNamespace(posts_on=lambda d: (1, 1), source="x", changes=[], coverage_billable=False)
    b = SimpleNamespace(name="Halcyon Tower", terms=terms, department=None)
    line = InvoiceLine("NBS", "I-1", date(2026, 10, 31), "C", "Halcyon", "", "Halcyon Twr", 1, "SUNDRY", None, "x",
                       Decimal("10.00"))
    log = ExceptionLog()
    compute_kpis({"Halcyon Tower": b}, {}, [], [], [line], [], "2026-10", date(2026, 10, 1), date(2026, 10, 31), log)
    assert [r.record_ref for r in log.rows if "service period" in r.issue] == [line.ref]


@pytest.mark.parametrize("names", [("East", "West"), ("West", "East")])
def test_shared_gl_keeps_the_cost_and_withholds_both_building_margins(names):
    from app.kpis import compute_kpis
    from app.resolve import resolve_departments

    terms = SimpleNamespace(posts_on=lambda day: (1, 0), source="test", changes=[])
    buildings = {name: SimpleNamespace(name=name, department="410", terms=terms) for name in names}
    gl = [SimpleNamespace(ref="GL1", dept="410", entity="E", amount=Decimal("100.00"))]
    log = ExceptionLog()
    departments = resolve_departments(buildings, gl, [])
    assert departments["410"].building is None and departments["410"].gl_total == 100
    kpis = compute_kpis(buildings, {}, [], [], [], gl, "2026-10", date(2026, 10, 1), date(2026, 10, 31), log)
    for k in kpis.values():
        assert k.row()["labor_cost"] == k.row()["gross_margin"] == k.row()["gross_margin_pct"] == ""
        assert k.refs["labor_cost"] == ["GL1"]
    assert log.rows[0].record_ref == "GL1" and "100.00" in log.rows[0].action_taken


def test_gl_departments_written_with_leading_zeros_still_match():
    from app.finance_reports import parse_gl_labor
    rep = parse_gl_labor("NBS", "0410  5100  WAGES - STRAIGHT TIME               10/04/26          4,491.20\n")
    assert rep.lines[0].dept == "410"


def test_two_reports_of_one_absence_with_different_reasons_are_held():
    from app.callouts import AbsenceEvent, Message, dedupe
    emp = SimpleNamespace(id="E1")

    def ev(ref, kind, at):
        m = Message("reception_log", ref, "Phone", at, at, "call", "x", "x")
        return AbsenceEvent(m, None, emp, date(2026, 10, 14), "NIGHT", kind, at, 0.95)

    log = ExceptionLog()
    out = dedupe([ev("2", "SICK", datetime(2026, 10, 14, 9)), ev("3", "FAMILY_EMERGENCY", datetime(2026, 10, 14, 10))], log)
    assert len(out) == 1 and out[0].message.ref == "2"
    assert any("disagree" in h for h in out[0].hold_reasons)


def test_labor_budget_uses_cached_excel_results_and_keeps_rows_when_cache_is_missing(tmp_path):
    from io import BytesIO
    from xml.etree import ElementTree
    from zipfile import ZipFile

    from openpyxl import Workbook

    from app.sources import read_labor_budget

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Building", "Position", "Employee", "Shift", "Status", "Weekly hours", "Rate"])
    sheet.append(["North", "Cleaner", "First", "DAY", "Active", "=4*8", "=20+1.5"])
    sheet.append(["North", "Cleaner", "Second", "NIGHT", "Active", "=5*8", 17.50])
    sheet.append(["South", "Porter", "Third", "DAY", "Active", 35, 22])
    template = BytesIO()
    workbook.save(template)
    workbook.close()
    directory = tmp_path / "labor_budget"
    directory.mkdir()
    # Excel writes the last calculated value in <v>; openpyxl creates the formulas with empty caches.
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(template) as original, ZipFile(directory / "budget.xlsx", "w") as saved:
        for member in original.infolist():
            data = original.read(member)
            if member.filename == "xl/worksheets/sheet1.xml":
                xml = ElementTree.fromstring(data)
                for cell, value in [("F2", "32"), ("G2", "21.5")]:
                    xml.find(f".//s:c[@r='{cell}']/s:v", ns).text = value
                data = ElementTree.tostring(xml)
            saved.writestr(member, data)

    issues = []
    rows = read_labor_budget(tmp_path, issues)
    assert [(row.employee, row.weekly_hours, row.rate) for row in rows] == [
        ("First", Decimal("32"), Decimal("21.5")),
        ("Second", None, Decimal("17.5")),
        ("Third", Decimal("35"), Decimal("22")),
    ]
    assert [ref for ref, _ in issues] == ["budget.xlsx:F3"]
    assert "saved result" in issues[0][1]
