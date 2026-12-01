"""Call-out situations the sample barely or never shows, decided on the real sample employees."""

from datetime import date, datetime

import pytest

from app.callouts import Message, PostingIndex, code_events, interpret
from tests.golden.extractions import absent, day
from tests.test_golden import DATA, SNAP, result  # noqa: F401  (module fixture)

pytestmark = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()),
                                reason="sample data not present")


def decide(result, text_caller, x, at, source="reception_log", postings=None):
    msg = Message(source, "t", "Phone", at, at, "call logged", text_caller, "")
    idx = PostingIndex(postings or [], {}, result.employees)
    ev = interpret(msg, x, result.employees, result.buildings, idx, 0.8)
    if ev is not None:
        code_events([ev], (date(2026, 10, 1), date(2026, 10, 31)))
    return ev


def test_a_floater_without_a_stated_shift_is_held(result):
    ev = decide(result, "Teuta Berisha", absent("Teuta Berisha", "SICK", None, None, [day("TODAY")]),
                datetime(2026, 10, 14, 9, 0))
    assert ev.employee.id == "E10054"
    assert any("shift unknown" in h for h in ev.hold_reasons)


def test_a_floater_assigned_that_day_is_coded(result):
    teuta = result.employees["E10054"]
    posting = {"posting_id": "P-X", "shift_date": "2026-10-14", "site_id": "S", "reason": "CALLOUT", "status": "FILLED",
               "absent_employee_text": "someone", "events": [{"type": "ASSIGNED", "at": "2026-10-14T12:00:00Z",
                                                               "worker_id": "W-T", "fill_type": "STANDARD"}]}
    msg = Message("reception_log", "t", "Phone", datetime(2026, 10, 14, 9, 0), datetime(2026, 10, 14, 9, 0), "call logged",
                  "Teuta Berisha", "")
    idx = PostingIndex([posting], {}, result.employees, {"W-T": teuta})
    ev = interpret(msg, absent("Teuta Berisha", "SICK", None, "NIGHT", [day("TODAY")]), result.employees,
                   result.buildings, idx, 0.8)
    code_events([ev], (date(2026, 10, 1), date(2026, 10, 31)))
    assert (ev.held, ev.coded.code) == (False, "SKP")


def test_reporting_yesterday_after_the_fact_is_late_notice(result):
    ev = decide(result, "Ilir Shala", absent("Ilir Shala", "SICK", "Corlett", "NIGHT", [day("YESTERDAY")]),
                datetime(2026, 10, 15, 9, 0))
    assert (ev.date, ev.coded.code) == (date(2026, 10, 14), "LTN")


def test_two_people_with_the_same_name_and_no_other_clue_are_held(result):
    ev = decide(result, "Maria Gonzalez", absent("Maria Gonzalez", "SICK", None, "NIGHT", [day("TODAY")]),
                datetime(2026, 10, 14, 9, 0))
    assert ev.employee is None and any("matches 2 employees" in h for h in ev.hold_reasons)


def test_an_unknown_name_is_held(result):
    ev = decide(result, "Zelda Quartermaine", absent("Zelda Quartermaine", "SICK", None, "NIGHT", [day("TODAY")]),
                datetime(2026, 10, 14, 9, 0))
    assert ev.employee is None and any("matches no employee" in h for h in ev.hold_reasons)


def test_a_weekend_day_is_held(result):
    ev = decide(result, "Ilir Shala", absent("Ilir Shala", "SICK", "Corlett", "NIGHT", [day("TOMORROW")]),
                datetime(2026, 10, 16, 9, 0))
    assert ev.date == date(2026, 10, 17) and any("weekend" in h for h in ev.hold_reasons)


def test_an_absence_after_termination_is_held(result):
    ev = decide(result, "Jennifer Moore", absent("Jennifer Moore", "SICK", "Halcyon", "NIGHT", [day("TODAY")]),
                datetime(2026, 10, 14, 9, 0))
    assert any("not employed" in h for h in ev.hold_reasons)


def test_an_absence_outside_the_period_is_held(result):
    ev = decide(result, "Ilir Shala", absent("Ilir Shala", "SICK", "Corlett", "NIGHT", [day("WEEKDAY", "MON")]),
                datetime(2026, 10, 30, 9, 0))
    assert ev.date == date(2026, 11, 2) and any("outside the open pay period" in h for h in ev.hold_reasons)


def test_a_stated_building_that_is_not_the_workers_lowers_confidence(result):
    ev = decide(result, "Ilir Shala", absent("Ilir Shala", "SICK", "Halcyon Tower", "NIGHT", [day("TODAY")]),
                datetime(2026, 10, 14, 9, 0))
    assert ev.employee.id == "E10037" and ev.held and ev.confidence <= 0.75


def test_a_stated_contact_time_after_the_chat_message_is_held(result):
    msg_at = datetime(2026, 10, 14, 9, 0)
    ev = decide(result, "Paul Brennan", absent("Ilir Shala", "SICK", "Corlett", "NIGHT", [day("TODAY")], stated="22:15"),
                msg_at, source="area_manager_chat")
    assert any("after it was posted" in h for h in ev.hold_reasons)


def test_low_model_confidence_is_held(result):
    ev = decide(result, "Ilir Shala", absent("Ilir Shala", "SICK", "Corlett", "NIGHT", [day("TODAY")], conf=0.5),
                datetime(2026, 10, 14, 9, 0))
    assert any("below review threshold" in h for h in ev.hold_reasons)
