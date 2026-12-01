"""An independent February close from invented source records. No sample files or golden answers."""

import csv
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from app.config import Settings
from app.extraction import CalloutExtraction, DayReference
from app.pipeline import ApiSnapshot, process
from tests.fakes import FakePayroll


COST_PLUS = ("Cost plus 12.5% on Contractor's labor cost (base wages plus burden) "
             "Billable at cost plus the same markup, subject to Exhibit C.")
FIXED = "Fixed monthly fee of $110.00 Included in the fixed fee. Not separately billable."
NAMED = "The full name of the replacement and actual time on site are required."
ANONYMOUS = "Names of personnel shall not be included."
INVOICE_HEADER = "Invoice,Inv Date,Cust No,Customer,Svc Period,Site,Ln,Type,Svc Date,Description,Amount\n"
AR_HEADER = "ENTITY|CUST_NO|CUST_NAME|DOC_TYPE|DOC_NO|APPLY_TO|DOC_DATE|DUE_DATE|AMOUNT\n"


def finance_snapshot():
    reports = {}
    # Three unrelated issuers reuse the same invoice and line number for one site.
    for entity, kind, charge, labor in [("ALP", "CONTRACT", "110", "40"),
                                        ("BCH", "SUNDRY", "19", "10"), ("CED", "CREDIT", "-9", "-2")]:
        reports[f"INV_REG/{entity}/2028-02"] = (
            INVOICE_HEADER + f"I-9,02/29/28,C1,Aster,2028-02,Orchard Hall,1,{kind},,Monthly charge,{charge}\n")
        reports[f"GL_LABOR/{entity}/2028-02"] = f"790   5100   LABOR   02/27/28   {labor}.00\n"
        reports[f"AR_OPEN/{entity}/2028-02"] = AR_HEADER
    # The next register contains two March-dated lines. Only the February service earns February revenue.
    reports["INV_REG/CED/2028-03"] = (
        INVOICE_HEADER + "I-10,03/01/28,C1,Aster,2028-02,Orchard Hall,1,SUNDRY,,February supplies,4\n"
        "I-11,03/01/28,C1,Aster,2028-03,Orchard Hall,1,SUNDRY,,March supplies,80\n")
    reports["AR_OPEN/ALP/2028-02"] += (
        "ALP|C1|Aster|INV|I-9||01-FEB-28|29-FEB-28|110\n"
        "ALP|C1|Aster|PMT|CASH|I-9|29-FEB-28||40-\n"
        "ALP|C1|Aster|PMT|LATER|I-9|01-MAR-28||70-\n")
    reports["AR_OPEN/BCH/2028-02"] += "BCH|C1|Aster|INV|I-9||01-JAN-28|30-JAN-28|19\n"
    reports["AR_OPEN/CED/2028-02"] += "CED|C1|Aster|CM|CR-9||29-JAN-28||9-\n"
    return reports


def run_portfolio(tmp_path, monkeypatch, pricing=COST_PLUS, exhibit=NAMED):
    for folder in ("contracts", "callouts", "hr", "time_attendance"):
        (tmp_path / folder).mkdir()
    # Start at extracted PDF text and the model's factual transcription. The production parsers,
    # identity matching, payroll decisions, finance reconciliation and output writers all run.
    monkeypatch.setattr("app.contracts.pdf_text", Path.read_text)
    (tmp_path / "contracts" / "agreement.pdf").write_text(
        'MASTER SERVICES AGREEMENT by and between Aster ("Client") and Alpine ("Contractor"). '
        f'SCHEDULE B Coverage labor Orchard Hall 0 1 {pricing} Posts are staffed. EXHIBIT C {exhibit}')
    (tmp_path / "contracts" / "wages.pdf").write_text(
        "APPENDIX A WAGE SCHEDULE Classification Effective 01/01/2028 Cleaner $31.00 "
        "RATE CARD Classification Hourly rate, 2028 Porter $19.35 "
        "LABOR BURDEN 30% for bargaining unit employees and 18% for non-union employees.")
    (tmp_path / "hr" / "hr_roster.csv").write_text(
        "employee_id,last_name,first_name,job_class,union_member,home_location,department,shift,employment_type,"
        "hire_date,status,sick_days_remaining_2028_02_01,clinic_day_used_2028\n"
        "E71,Reed,Ada,Cleaner,Y,LOC-Q,790,NIGHT,PERMANENT,2027-11-24,ACTIVE,1,N\n"
        "E82,Ives,Ben,Porter,N,FLOAT,790,FLEX,FLOATER,2025-04-01,ACTIVE,0,N\n")
    (tmp_path / "time_attendance" / "punches.csv").write_text(
        "badge_no,employee_name,site,punch_type,punch_time,device_id\n"
        "71,Ada Reed,Orchard Hall,IN,2028-02-01 16:00,T\n"
        "82,Ben Ives,Orchard Hall,IN,2028-02-21 15:58,T\n"
        "82,Ben Ives,Orchard Hall,IN,2028-02-22 16:02,T\n"
        "82,Ben Ives,Orchard Hall,OUT,2028-02-23 00:05,T\n")
    message = "Ada Reed is sick for tonight's Orchard Hall shift."
    book = Workbook()
    book.active.append(["Date", "Time", "Caller", "Channel", "Message"])
    book.active.append(["02/22/2028", "12:03", "Ada Reed", "Phone", message])
    book.save(tmp_path / "callouts" / "reception.xlsx")
    (tmp_path / "callouts" / "chat.txt").write_text("".join(
        f"[02/{day}/28, {hour}] Manager: {message}\n"
        for day, hour in [(29, "12:00"), (23, "12:01"), (22, "12:00"), (21, "12:00")]))

    def transcribe(call):
        assert call.text == message
        return CalloutExtraction(is_absence_report=True, is_repeat_of_earlier_report=False, not_absence_reason=None,
                                 absent_worker_name="Ada Reed", absence_type="SICK", building_text="Orchard Hall",
                                 shift="NIGHT", days=[DayReference(kind="TODAY", words="tonight", weekday=None, date=None)],
                                 stated_contact_time=None, english_summary=message, confidence=1.0)

    postings = [dict(posting_id=f"P-{day}", shift_date=f"2028-02-{day}", shift="N", site_id="S9",
                     absent_employee_text="Ada Reed", reason="CALLOUT", status=status,
                     events=[dict(type="ASSIGNED", worker_id="W4", fill_type="OT")] if status == "FILLED" else [])
                for day, status in [(21, "FILLED"), (22, "FILLED"), (23, "EXPIRED"), (29, "CANCELLED")]]
    entities = [{"entity_code": c, "name": n} for c, n in [("ALP", "Alpine"), ("BCH", "Beech"), ("CED", "Cedar")]]
    snap = ApiSnapshot(period="2028-02", payroll_employees=[
        {"employee_id": 71, "name": "Reed, Ada", "status": "ACTIVE"},
        {"employee_id": 82, "name": "Ives, Ben", "status": "ACTIVE"}],
        payroll_codes=[{"code": c} for c in ("LTN", "SKP", "SKU")],
        dispatch_sites=[{"site_id": "S9", "name": "Orchard Hall"}],
        dispatch_workers=[{"hr_employee_no": "E82", "display_name": "Ben Ives", "worker_id": "W4"}],
        postings=postings, entities=entities, customers=[
            {"entity_code": e["entity_code"], "customer_no": "C1", "customer_name": "Aster", "status": "ACTIVE"}
            for e in entities], finance_sites=[{"site_name": "Orchard Hall", "department": "790"}],
        reports=finance_snapshot())
    out = tmp_path / "out"
    settings = Settings(data_dir=tmp_path, output_dir=out, period="2028-02", payroll_mode="live")
    payroll = FakePayroll([])
    process(settings, snap, SimpleNamespace(callout=transcribe), payroll)
    return out, payroll


def csv_rows(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def test_one_building_three_issuers_at_leap_month_end(tmp_path, monkeypatch):
    out, payroll = run_portfolio(tmp_path, monkeypatch)
    # Article 14.2/.3/.9: Feb 21 is day 89; Feb 22 is day 90 with exactly 4 hours' notice
    # and the last sick day. The later phone duplicate cannot erase the earlier notice.
    # Feb 23 is one minute late (notice precedes balance); Feb 29 is timely with zero left.
    assert sorted((p["date"], p["code"], p["employee_id"]) for p in payroll.live()) == [
        ("2028-02-21", "SKU", 71), ("2028-02-22", "SKP", 71),
        ("2028-02-23", "LTN", 71), ("2028-02-29", "SKU", 71)]
    # 21 scheduled weekdays; 4 distinct call-outs; 2 fills / 3 noncancelled postings.
    # OT wages = 16 x 19.35. Each unbilled shift = 8 x 19.35 x 1.5 x 1.18 x 1.125
    # = 308.2455, so the sum of rounded shifts is 616.50. Revenue = 110+19-9+4.
    assert csv_rows(out / "kpis_by_building.csv") == [{
        "building": "Orchard Hall", "contracted_headcount": "1", "active_headcount": "1", "headcount_variance": "0",
        "scheduled_shifts": "21", "callout_shifts": "4", "callout_rate": "0.1905", "fill_rate": "0.6667",
        "overtime_hours": "16.00", "overtime_dollars": "464.40", "revenue": "124.00", "labor_cost": "48.00",
        "gross_margin": "76.00", "gross_margin_pct": "0.6129",
        "unbilled_coverage_count": "2", "unbilled_coverage_dollars": "616.50"}]
    # ALP 110-40 is due today; BCH is 30 days overdue; CED credit is 31 days old.
    assert {r["bucket"]: r["open_amount"] for r in csv_rows(out / "ar_aging.csv")} == {
        "current": "70.00", "1_30": "19.00", "31_60": "-9.00", "61_90": "0.00", "over_90": "0.00"}
    notes = {p.stem: p.read_text() for p in (out / "backup_notes").glob("*.txt")}
    assert set(notes) == {"P-21", "P-22"}
    for key, on_site in [("P-21", "15:58 to Not recorded"), ("P-22", "16:02 to 00:05")]:
        assert f"On site:           {on_site}" in notes[key]
        assert "Replacement:       Ben Ives" in notes[key] and "Billable amount:   $308.25" in notes[key]
        assert "Ada" not in notes[key] and "Reed" not in notes[key] and "sick" not in notes[key].lower()
    assert any(r["record_ref"] == "P-21" and "clock-out missing" in r["issue"]
               for r in csv_rows(out / "exceptions.csv"))


@pytest.mark.parametrize("pricing, exhibit, count, amount, note_ids", [
    (FIXED, "", "0", "0.00", set()),
    (COST_PLUS, ANONYMOUS, "2", "616.50", {"P-21", "P-22"}),
    (COST_PLUS, "See the missing rider.", "2", "616.50", set()),
], ids=["fixed-fee", "no-personnel-names", "unknown-exhibit"])
def test_agreement_controls_coverage_billing_and_disclosure(tmp_path, monkeypatch, pricing, exhibit, count,
                                                           amount, note_ids):
    out, _ = run_portfolio(tmp_path, monkeypatch, pricing, exhibit)
    row, = csv_rows(out / "kpis_by_building.csv")
    assert (row["unbilled_coverage_count"], row["unbilled_coverage_dollars"]) == (count, amount)
    notes = {p.stem: p.read_text() for p in (out / "backup_notes").glob("*.txt")}
    assert set(notes) == note_ids
    for text in notes.values():
        assert "Coverage:          Replacement provided" in text
        assert all(s not in text for s in ["Ada", "Reed", "Ben", "Ives", "On site:", "Replacement:"])
    if pricing == COST_PLUS and not note_ids:
        assert any(r["record_ref"] == "Orchard Hall" and "Exhibit C" in r["issue"]
                   for r in csv_rows(out / "exceptions.csv"))
