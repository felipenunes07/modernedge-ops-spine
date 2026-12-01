"""Time is where this data breaks: formats, midnight, weekends, period and year ends, DST, effective dates."""

from datetime import date, datetime, time
from decimal import Decimal

import pytest

from app.attendance import on_site, shift_of
from app.callouts import after_midnight_reading, earliest_voicemail_time, resolve_days
from app.extraction import DayReference
from app.sources import Punch, _cell_date, _cell_time, _punch_time, _vm_time


def ref(kind, weekday=None, d=None):
    return DayReference(kind=kind, weekday=weekday, date=d, words="")


# ---------------------------------------------------------------- formats as they arrive

@pytest.mark.parametrize("cell, expected", [
    (time(9, 5), time(9, 5)),
    (datetime(2026, 10, 2, 9, 5), time(9, 5)),
    ("09:05 AM", time(9, 5)),
    ("9:05 AM", time(9, 5)),
    ("9:05AM", time(9, 5)),
    ("09:05", time(9, 5)),
    ("21:05", time(21, 5)),
    ("09:05:30", time(9, 5, 30)),
    ("9:05 a.m.", time(9, 5)),
    ("9:05 p.m.", time(21, 5)),
    ("12:10 AM", time(0, 10)),
    ("12:10 PM", time(12, 10)),
    (0.375, time(9, 0)),  # Excel stores a time of day as a fraction of a day
    ("9:05 AM", time(9, 5)),
])
def test_log_time_cells(cell, expected):
    assert _cell_time(cell) == expected


@pytest.mark.parametrize("cell, expected", [
    (datetime(2026, 10, 2, 0, 0), date(2026, 10, 2)),
    (date(2026, 10, 2), date(2026, 10, 2)),
    ("10/02/2026", date(2026, 10, 2)),
    ("10/2/2026", date(2026, 10, 2)),
    ("10/02/26", date(2026, 10, 2)),
    ("2026-10-02", date(2026, 10, 2)),
    (46297, date(2026, 10, 2)),  # Excel serial day number
])
def test_log_date_cells(cell, expected):
    assert _cell_date(cell) == expected


@pytest.mark.parametrize("cell, logged, expected", [
    ("10/05 22:00", datetime(2026, 10, 6, 8, 35), datetime(2026, 10, 5, 22, 0)),
    ("10/05/2026 22:00", datetime(2026, 10, 6, 8, 35), datetime(2026, 10, 5, 22, 0)),
    ("2026-10-05 22:00", datetime(2026, 10, 6, 8, 35), datetime(2026, 10, 5, 22, 0)),
    ("10/5 10:00 PM", datetime(2026, 10, 6, 8, 35), datetime(2026, 10, 5, 22, 0)),
    ("10/05 22:00:30", datetime(2026, 10, 6, 8, 35), datetime(2026, 10, 5, 22, 0, 30)),
    (datetime(2026, 10, 5, 22, 0), datetime(2026, 10, 6, 8, 35), datetime(2026, 10, 5, 22, 0)),
    ("12/31 23:10", datetime(2027, 1, 4, 8, 40), datetime(2026, 12, 31, 23, 10)),  # read after New Year
    ("", datetime(2026, 10, 6, 8, 35), None),
    (None, datetime(2026, 10, 6, 8, 35), None),
])
def test_voicemail_timestamps(cell, logged, expected):
    assert _vm_time(cell, logged) == expected


@pytest.mark.parametrize("text, expected", [
    ("10/01/2026 06:46", datetime(2026, 10, 1, 6, 46)),
    ("10/01/2026 06:46:10", datetime(2026, 10, 1, 6, 46, 10)),
    ("2026-10-19T06:46:00-04:00", datetime(2026, 10, 19, 6, 46)),
    ("2026-10-19T10:46:00Z", datetime(2026, 10, 19, 6, 46)),
    ("2026-10-19T10:46:00+00:00", datetime(2026, 10, 19, 6, 46)),
    # end of daylight saving: 01:30 happens twice; the offset says which, local wall time is 01:30 either way
    ("2026-11-01T01:30:00-04:00", datetime(2026, 11, 1, 1, 30)),
    ("2026-11-01T01:30:00-05:00", datetime(2026, 11, 1, 1, 30)),
    ("2026-11-02T12:00:00Z", datetime(2026, 11, 2, 7, 0)),  # after the change New York is UTC-5
    ("2026-03-09T11:00:00Z", datetime(2026, 3, 9, 7, 0)),  # after spring forward, UTC-4
])
def test_punch_timestamps(text, expected):
    assert _punch_time(text) == expected


def test_chat_lines_with_narrow_no_break_space_and_24_hour(tmp_path):
    from app.sources import read_chat
    (tmp_path / "callouts").mkdir()
    (tmp_path / "callouts" / "c.txt").write_text(
        "[10/07/26, 9:47:00 PM] Carmen Ortiz: Jelena out tonight\n"
        "[10/7/26, 21:48] Paul Brennan: ok\n"
        "[10/08/2026, 7:05 AM] Paul Brennan: morning\n", encoding="utf-8")
    assert [m.ref for m in read_chat(tmp_path)] == ["2026-10-07 21:47:00", "2026-10-07 21:48:00", "2026-10-08 07:05:00"]


# ---------------------------------------------------------------- which day a message means

def test_yesterday_and_weekday_references_across_weekends():
    fri, mon = date(2026, 10, 9), date(2026, 10, 12)
    assert resolve_days([ref("YESTERDAY")], mon) == [date(2026, 10, 11)]
    assert resolve_days([ref("TOMORROW")], fri) == [date(2026, 10, 10)]  # a Saturday: held later as a weekend
    assert resolve_days([ref("WEEKDAY", "MON")], fri) == [mon]
    assert resolve_days([ref("WEEKDAY", "FRI")], fri) == [fri]
    assert resolve_days([ref("TODAY"), ref("TOMORROW")], date(2026, 10, 30)) == [date(2026, 10, 30), date(2026, 10, 31)]
    assert resolve_days([ref("DATE", d="2026-11-02")], date(2026, 10, 30)) == [date(2026, 11, 2)]
    assert resolve_days([ref("TOMORROW")], date(2026, 12, 31)) == [date(2027, 1, 1)]


def test_after_midnight_reading_only_moves_tomorrow():
    base = date(2026, 10, 29)
    assert after_midnight_reading([ref("TOMORROW")], base) == [base]
    assert after_midnight_reading([ref("TODAY")], base) == [base]
    assert after_midnight_reading([ref("TOMORROW"), ref("WEEKDAY", "MON")], base) == [base, date(2026, 11, 2)]


def test_earliest_voicemail_time_over_weekends_and_month_ends():
    assert earliest_voicemail_time(datetime(2026, 11, 2, 8, 40)) == datetime(2026, 10, 30, 17, 30)  # Monday
    assert earliest_voicemail_time(datetime(2026, 10, 1, 8, 40)) == datetime(2026, 9, 30, 17, 30)


# ---------------------------------------------------------------- which shift a punch belongs to

@pytest.mark.parametrize("at, expected", [
    (datetime(2026, 10, 13, 3, 59), (date(2026, 10, 12), "NIGHT")),  # late arrival or the tail of last night
    (datetime(2026, 10, 13, 4, 0), (date(2026, 10, 13), "DAY")),
    (datetime(2026, 10, 13, 12, 59), (date(2026, 10, 13), "DAY")),
    (datetime(2026, 10, 13, 13, 0), (date(2026, 10, 13), "NIGHT")),
    (datetime(2026, 10, 13, 0, 0), (date(2026, 10, 12), "NIGHT")),
])
def test_shift_of_a_clock_in(at, expected):
    assert shift_of(at) == expected


def punch(kind, at, site="S"):
    return Punch("1", "x", site, kind, at, "", f"{kind}{at}")


def test_night_shift_on_site_across_midnight_and_window_edges():
    d = date(2026, 10, 30)  # a Friday night ending Saturday
    ps = [punch("IN", datetime(2026, 10, 30, 15, 50)), punch("OUT", datetime(2026, 10, 31, 0, 0))]
    pin, pout = on_site(ps, {"S"}, d, "NIGHT")
    assert (pin.at, pout.at) == (datetime(2026, 10, 30, 15, 50), datetime(2026, 10, 31, 0, 0))
    late_out = punch("OUT", datetime(2026, 10, 31, 4, 0))
    assert on_site(ps + [late_out], {"S"}, d, "NIGHT")[1].at == datetime(2026, 10, 31, 4, 0)
    too_late = punch("OUT", datetime(2026, 10, 31, 4, 1))
    assert on_site(ps[:1] + [too_late], {"S"}, d, "NIGHT")[1] is None
    other_site = [punch("IN", datetime(2026, 10, 30, 15, 50), site="T")]
    assert on_site(other_site, {"S"}, d, "NIGHT") == (None, None)


def test_duplicate_and_unordered_punches():
    d = date(2026, 10, 13)
    ps = [punch("OUT", datetime(2026, 10, 13, 15, 2)), punch("IN", datetime(2026, 10, 13, 6, 58)),
          punch("IN", datetime(2026, 10, 13, 6, 58)), punch("OUT", datetime(2026, 10, 13, 15, 5))]
    pin, pout = on_site(ps, {"S"}, d, "DAY")
    assert (pin.at.time(), pout.at.time()) == (time(6, 58), time(15, 5))


# ---------------------------------------------------------------- employment and entitlement boundaries

def test_probation_and_employment_boundaries():
    from app.absence_rules import AbsenceRequest, Entitlement, code_absences

    def code(hired, day):
        e = Entitlement(True, "PERMANENT", hired, 5, False)
        return code_absences(e, [AbsenceRequest("r", "SICK", day, datetime(2026, 1, 1), datetime.combine(day, time(16)))])[0].code

    assert code(date(2026, 10, 14), date(2026, 10, 14)) == "SKU"  # hired that day
    assert code(date(2026, 7, 17), date(2026, 10, 14)) == "SKU"  # 89 days
    assert code(date(2026, 7, 16), date(2026, 10, 14)) == "SKP"  # 90 days
    assert code(date(2024, 2, 29), date(2026, 10, 14)) == "SKP"  # leap-day hire


def test_notice_is_elapsed_time_even_across_daylight_saving():
    """4 hours before a shift is measured on the clock the employee lives by. Shifts are Monday to Friday
    and the change happens at 02:00 on a Sunday, so no weekday shift's 4-hour window can contain it."""
    from app.absence_rules import AbsenceRequest, Entitlement, code_absences
    e = Entitlement(True, "PERMANENT", date(2020, 1, 1), 5, False)
    mon = date(2026, 11, 2)
    r = AbsenceRequest("r", "SICK", mon, datetime(2026, 11, 2, 3, 0), datetime(2026, 11, 2, 7, 0))
    assert code_absences(e, [r])[0].code == "SKP"
    for d in (date(2026, 3, 8), date(2026, 11, 1)):
        assert d.weekday() == 6


# ---------------------------------------------------------------- AR boundaries

def test_ar_bucket_edges_on_the_as_of_date():
    from app.exceptions import ExceptionLog
    from app.finance_reports import ArDoc
    from app.kpis import ar_aging
    as_of = date(2026, 10, 31)

    def inv(no, due, doc_d=date(2026, 9, 1)):
        return ArDoc("NBS", "C", "X", "INV", no, "", doc_d, due, Decimal("1.00"))

    docs = [inv("due-today", as_of), inv("1-late", date(2026, 10, 30)), inv("30-late", date(2026, 10, 1)),
            inv("31-late", date(2026, 9, 30)), inv("90-late", date(2026, 8, 2)), inv("91-late", date(2026, 8, 1)),
            inv("dated-today", date(2026, 11, 30), as_of), inv("tomorrow", date(2026, 12, 1), date(2026, 11, 1)),
            ArDoc("NBS", "C", "X", "CM", "cm-today", "", as_of, None, Decimal("-1.00"))]
    totals, items = ar_aging(docs, as_of, ExceptionLog())
    by = {i.doc.doc_no: i.bucket for i in items}
    assert by == {"due-today": "current", "1-late": "1_30", "30-late": "1_30", "31-late": "31_60",
                  "90-late": "61_90", "91-late": "over_90", "dated-today": "current", "cm-today": "current"}


# ---------------------------------------------------------------- wage rates take effect by payroll week

def test_wage_rate_changes_on_the_first_full_payroll_week():
    from app.contracts import WageSchedule
    w = WageSchedule(
        union_rates={"Cleaner": Decimal("24.10")}, nonunion_rates={"Cleaner": Decimal("21.00")},
        union_burden=Decimal("0.32"), nonunion_burden=Decimal("0.18"),
        union_rates_by_effective={date(2026, 1, 5): {"Cleaner": Decimal("24.10")},
                                  date(2027, 1, 4): {"Cleaner": Decimal("24.94")},
                                  date(2025, 1, 6): {"Cleaner": Decimal("23.26")}})
    assert w.base_rate("Cleaner", True, "PERMANENT", date(2027, 1, 1)) == Decimal("24.10")  # Friday before the full week
    assert w.base_rate("Cleaner", True, "PERMANENT", date(2027, 1, 4)) == Decimal("24.94")
    assert w.base_rate("Cleaner", True, "PERMANENT", date(2026, 1, 2)) == Decimal("23.26")


def test_first_full_payroll_week():
    from app.contracts import first_full_week_on_or_after
    assert first_full_week_on_or_after(date(2026, 1, 1)) == date(2026, 1, 5)  # Thursday -> next Monday
    assert first_full_week_on_or_after(date(2027, 1, 1)) == date(2027, 1, 4)
    assert first_full_week_on_or_after(date(2024, 1, 1)) == date(2024, 1, 1)  # already a Monday


# ---------------------------------------------------------------- dispatch history order

def test_assignment_history_is_read_in_time_order():
    from app.coverage import final_assignment
    events = [
        {"type": "ASSIGNED", "at": "2026-10-09T15:00:00Z", "worker_id": "W-2", "fill_type": "OT"},
        {"type": "UNASSIGNED", "at": "2026-10-09T14:00:00Z", "worker_id": "W-1"},
        {"type": "ASSIGNED", "at": "2026-10-09T13:00:00Z", "worker_id": "W-1", "fill_type": "STANDARD"},
    ]
    assert final_assignment(events) == ("W-2", "OT")


def test_offset_punches_take_their_buildings_time_zone():
    from types import SimpleNamespace

    from app.attendance import localize_punches
    from app.sources import Punch, _punch_aware
    chicago = SimpleNamespace(name="Lakeside", ta_sites={"LAKE"}, timezone="America/Chicago")
    ny = SimpleNamespace(name="Halcyon Tower", ta_sites={"HAL"}, timezone="America/New_York")
    stamp = "2026-10-19T12:00:00Z"
    ps = [Punch("1", "x", "LAKE", "IN", _punch_time(stamp), "", "a", _punch_aware(stamp)),
          Punch("1", "x", "HAL", "IN", _punch_time(stamp), "", "b", _punch_aware(stamp)),
          Punch("1", "x", "LAKE", "IN", datetime(2026, 10, 1, 6, 50), "", "c", None)]  # local, no offset: kept
    localize_punches(ps, {"Lakeside": chicago, "Halcyon Tower": ny})
    assert [p.at for p in ps] == [datetime(2026, 10, 19, 7, 0), datetime(2026, 10, 19, 8, 0), datetime(2026, 10, 1, 6, 50)]


def test_a_punch_without_a_year_takes_it_from_the_export_not_from_the_machine_clock(tmp_path):
    """Read on 2026-11-30 or a year later, '12/30 06:00' next to '2026-12-29 22:00' is 2026-12-30."""
    from app.sources import read_punches
    ta = tmp_path / "time_attendance"
    ta.mkdir()
    (ta / "punches.csv").write_text(
        "badge_no,employee_name,site,punch_type,punch_time,device_id\n"
        "1,A B,S,IN,2026-12-29 22:00,D\n"
        "1,A B,S,OUT,12/30 06:00,D\n", encoding="utf-8")
    punches, _ = read_punches(tmp_path)
    assert [p.at for p in punches] == [datetime(2026, 12, 29, 22, 0), datetime(2026, 12, 30, 6, 0)]


@pytest.mark.parametrize("day", [date(2026, 3, 8), date(2026, 11, 1), date(2027, 3, 14), date(2027, 11, 7)])
@pytest.mark.parametrize("shift", ["DAY", "NIGHT"])
def test_daylight_saving_never_changes_a_notice_decision(day, shift):
    """Four hours of notice are four real hours: every call minute in the 24 hours before the shift, including
    the hour a spring-forward night skips and the hour a fall-back night repeats, is judged on elapsed time."""
    from datetime import timedelta, timezone
    from zoneinfo import ZoneInfo

    from app.absence_rules import NOTICE_REQUIRED, AbsenceRequest, has_notice
    from app.attendance import SHIFT_TIMES
    ny = ZoneInfo("America/New_York")
    start = datetime.combine(day, SHIFT_TIMES[shift][0])
    t = start - timedelta(hours=24)
    while t < start:
        real = (start.replace(tzinfo=ny).astimezone(timezone.utc) - t.replace(tzinfo=ny).astimezone(timezone.utc))
        assert has_notice(AbsenceRequest("r", "SICK", day, t, start, "America/New_York")) == (real >= NOTICE_REQUIRED), t
        t += timedelta(minutes=1)


def test_notice_across_the_spring_forward_night_is_counted_in_real_hours():
    from app.absence_rules import AbsenceRequest, has_notice
    start = datetime(2026, 3, 8, 7, 0)
    assert has_notice(AbsenceRequest("r", "SICK", start.date(), datetime(2026, 3, 8, 2, 30), start)) is False  # 3.5 real hours
    assert has_notice(AbsenceRequest("r", "SICK", start.date(), datetime(2026, 3, 8, 1, 59), start)) is True   # 4h01
    # the same wall times on an ordinary Sunday
    plain = datetime(2026, 3, 15, 7, 0)
    assert has_notice(AbsenceRequest("r", "SICK", plain.date(), datetime(2026, 3, 15, 2, 59), plain)) is True


@pytest.mark.parametrize("text, read_at, expected", [
    ("12/31 23:50", datetime(2027, 1, 1, 0, 10), datetime(2026, 12, 31, 23, 50)),  # left before midnight, read after
    ("12/31 06:00", datetime(2027, 1, 2, 9, 0), datetime(2026, 12, 31, 6, 0)),
    ("02/29 07:00", datetime(2028, 3, 1, 8, 0), datetime(2028, 2, 29, 7, 0)),
    ("02/29 07:00", datetime(2027, 3, 1, 8, 0), None),  # no such day in reach: unparsed, so the record is held
])
def test_yearless_stamps_across_new_year_and_leap_day(text, read_at, expected):
    from app.timeparse import parse_stamp
    assert parse_stamp(text, read_at) == expected


@pytest.mark.parametrize("kind, weekday, base, expected", [
    ("TOMORROW", None, date(2026, 12, 31), date(2027, 1, 1)),
    ("YESTERDAY", None, date(2027, 1, 1), date(2026, 12, 31)),
    ("TOMORROW", None, date(2028, 2, 28), date(2028, 2, 29)),
])
def test_day_references_across_year_end_and_leap_day(kind, weekday, base, expected):
    assert resolve_days([ref(kind, weekday)], base)[0] == expected


def _chat(tmp_path, body):
    (tmp_path / "callouts").mkdir()
    (tmp_path / "callouts" / "chat.txt").write_text(body, encoding="utf-8")
    from app.sources import read_chat_with_issues
    return read_chat_with_issues(tmp_path)


def test_a_day_first_chat_export_is_read_day_first_throughout(tmp_path):
    msgs, issues = _chat(tmp_path, "[13/10/26, 21:15] Carmen Ortiz: Jelena out tonight\n"
                                   "[05/10/26, 21:16] Carmen Ortiz: Andre out tonight\n")
    assert [m.at.date() for m in msgs] == [date(2026, 10, 13), date(2026, 10, 5)] and issues == []


def test_a_month_first_chat_export_stays_month_first(tmp_path):
    msgs, _ = _chat(tmp_path, "[10/13/26, 9:15 PM] Carmen Ortiz: a\n[10/05/26, 9:16 PM] Carmen Ortiz: b\n")
    assert [m.at.date() for m in msgs] == [date(2026, 10, 13), date(2026, 10, 5)]


def test_a_chat_export_whose_date_order_cannot_be_told_is_read_month_first(tmp_path):
    msgs, issues = _chat(tmp_path, "[10/05/26, 9:15 PM] Carmen Ortiz: a\n[10/06/26, 9:16 PM] Carmen Ortiz: b\n")
    assert [m.at.date() for m in msgs] == [date(2026, 10, 5), date(2026, 10, 6)]


def test_a_day_first_roster_reads_hire_dates_day_first(tmp_path):
    from app.sources import read_roster
    (tmp_path / "hr").mkdir()
    (tmp_path / "hr" / "hr_roster.csv").write_text(
        "employee_id,last_name,first_name,job_class,union_member,home_location,department,shift,employment_type,"
        "hire_date,status,termination_date,sick_days_remaining_2026_10_01,clinic_day_used_2026\n"
        "E1,A,B,Porter,Y,BLD-01,410,DAY,PERMANENT,25/03/2024,ACTIVE,,4,N\n"
        "E2,C,D,Porter,Y,BLD-01,410,DAY,PERMANENT,05/08/2026,ACTIVE,,4,N\n", encoding="utf-8")
    assert [r.hire_date for r in read_roster(tmp_path)] == [date(2024, 3, 25), date(2026, 8, 5)]


def test_day_first_punches_are_read_day_first(tmp_path):
    from app.sources import read_punches
    (tmp_path / "time_attendance").mkdir()
    (tmp_path / "time_attendance" / "punches.csv").write_text(
        "badge_no,employee_name,site,punch_type,punch_time,device_id\n"
        "1,A B,S,IN,13/10/2026 06:46,D\n1,A B,S,IN,05/10/2026 06:50,D\n", encoding="utf-8")
    assert [p.at for p in read_punches(tmp_path)[0]] == [datetime(2026, 10, 13, 6, 46), datetime(2026, 10, 5, 6, 50)]
