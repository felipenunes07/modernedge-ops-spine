from datetime import date
from types import SimpleNamespace

import pytest

from app.exceptions import ExceptionLog
from app.resolve import build_employees
from tests.golden.extractions import paf
from tests.test_input_edges import roster


@pytest.mark.parametrize("action", ["RATE_CHANGE", "LEAVE_OF_ABSENCE", "UNKNOWN"])
def test_approved_form_requiring_manual_interpretation_keeps_roster_and_names_source(tmp_path, action):
    people = roster(tmp_path, "E19,Nguyen,Lan,,Cleaner,Y,L19,H17,710,DAY,PERMANENT,2030-03-01,ACTIVE,,3,N,Vietnamese")
    buildings = {"Cedar Hall": SimpleNamespace(name="Cedar Hall", hr_codes={"H17"})}
    form = paf(action, "E19", "Lan Nguyen", "2034-05-12", loc="H17 (Cedar Hall)")
    log = ExceptionLog()

    employees = build_employees(people, buildings, [("may-action.pdf", form)],
                                date(2034, 5, 1), date(2034, 5, 31), log)

    assert list(employees) == ["E19"]
    employee = employees["E19"]
    assert employee.hire_date == date(2030, 3, 1) and employee.termination_date is None
    assert employee.home_building(date(2034, 5, 13)) == "Cedar Hall"
    review, = log.rows
    assert (review.source, review.record_ref) == ("personnel_action_forms/may-action.pdf", "E19")
    assert action in review.issue and "review" in review.action_taken


@pytest.mark.parametrize("legibility,added", [(0.2, False), (0.499, False), (0.5, True), (0.95, True)])
def test_new_hire_missing_from_roster_needs_a_legible_form(legibility, added):
    form = paf("NEW_HIRE", "E23", "Lan Nguyen", "2034-05-12", loc="H17 (Cedar Hall), Day")
    form.job_class = "Cleaner"
    form.legibility = legibility
    buildings = {"Cedar Hall": SimpleNamespace(name="Cedar Hall", hr_codes={"H17"})}
    log = ExceptionLog()

    employees = build_employees([], buildings, [("hire.pdf", form)], date(2034, 5, 1), date(2034, 5, 31), log)

    if added:
        assert employees["E23"].hire_date == date(2034, 5, 12)
        assert any("added from the form" in row.action_taken for row in log.rows)
        assert any("please verify" in row.action_taken for row in log.rows) == (legibility < 0.8)
    else:
        assert employees == {}
        review, = log.rows
        assert (review.source, review.record_ref) == ("personnel_action_forms/hire.pdf", "E23")
        assert "legibility" in review.issue and "not applied" in review.action_taken


@pytest.mark.parametrize("legibility,hire_day", [(0.2, 1), (0.95, 12)])
def test_existing_employee_hire_date_requires_a_legible_correction(tmp_path, legibility, hire_day):
    people = roster(tmp_path, "E23,Nguyen,Lan,,Cleaner,Y,L23,H17,710,DAY,PERMANENT,2034-05-01,ACTIVE,,3,N,Vietnamese")
    form = paf("NEW_HIRE", "E23", "Lan Nguyen", "2034-05-12")
    form.legibility = legibility

    employees = build_employees(people, {}, [("correction.pdf", form)],
                                date(2034, 5, 1), date(2034, 5, 31), ExceptionLog())
    assert employees["E23"].hire_date == date(2034, 5, hire_day)
