from datetime import date, datetime

from app.absence_rules import AbsenceRequest, Entitlement, code_absences


def ent(union=True, emp_type="PERMANENT", hired=date(2020, 1, 1), sick=5, clinic_used=False):
    return Entitlement(
        union_member=union,
        employment_type=emp_type,
        hire_date=hired,
        sick_days_remaining=sick,
        clinic_day_used=clinic_used,
    )


def req(kind, day, received, shift_start, ref="r1"):
    return AbsenceRequest(ref=ref, kind=kind, date=day, received_at=received, shift_start=shift_start)


NIGHT_14 = datetime(2026, 10, 14, 16, 0)


def codes(entitlement, requests):
    return [c.code for c in code_absences(entitlement, requests)]


def test_sick_with_notice_and_balance_is_paid():
    assert codes(ent(), [req("SICK", date(2026, 10, 14), datetime(2026, 10, 14, 11, 59), NIGHT_14)]) == ["SKP"]


def test_exactly_four_hours_is_enough_notice():
    assert codes(ent(), [req("SICK", date(2026, 10, 14), datetime(2026, 10, 14, 12, 0), NIGHT_14)]) == ["SKP"]


def test_sick_with_late_notice_is_ltn():
    assert codes(ent(), [req("SICK", date(2026, 10, 14), datetime(2026, 10, 14, 12, 1), NIGHT_14)]) == ["LTN"]


def test_sick_without_balance_is_unpaid():
    assert codes(ent(sick=0), [req("SICK", date(2026, 10, 14), datetime(2026, 10, 14, 9, 0), NIGHT_14)]) == ["SKU"]


def test_eligibility_comes_before_notice():
    temp = ent(union=False, emp_type="TEMP", sick=0)
    assert codes(temp, [req("SICK", date(2026, 10, 14), datetime(2026, 10, 14, 15, 0), NIGHT_14)]) == ["SKU"]


def test_probation_blocks_paid_sick():
    new_hire = ent(hired=date(2026, 10, 26), sick=0)
    day = date(2026, 10, 29)
    assert codes(new_hire, [req("SICK", day, datetime(2026, 10, 28, 12, 0), datetime(2026, 10, 29, 7, 0))]) == ["SKU"]


def test_ninety_days_completed_is_eligible():
    hired = date(2026, 7, 16)  # 90 days before 2026-10-14
    assert codes(ent(hired=hired), [req("SICK", date(2026, 10, 14), datetime(2026, 10, 14, 9, 0), NIGHT_14)]) == ["SKP"]


def test_balance_is_consumed_in_date_order():
    e = ent(sick=1)
    later = req("SICK", date(2026, 10, 20), datetime(2026, 10, 19, 20, 0), datetime(2026, 10, 20, 7, 0), ref="b")
    earlier = req("SICK", date(2026, 10, 9), datetime(2026, 10, 9, 1, 0), datetime(2026, 10, 9, 7, 0), ref="a")
    result = {c.ref: c.code for c in code_absences(e, [later, earlier])}
    assert result == {"a": "SKP", "b": "SKU"}


def test_late_notice_does_not_consume_balance():
    e = ent(sick=1)
    late = req("SICK", date(2026, 10, 9), datetime(2026, 10, 9, 14, 0), datetime(2026, 10, 9, 16, 0), ref="a")
    ok = req("SICK", date(2026, 10, 20), datetime(2026, 10, 20, 9, 0), datetime(2026, 10, 20, 16, 0), ref="b")
    result = {c.ref: c.code for c in code_absences(e, [late, ok])}
    assert result == {"a": "LTN", "b": "SKP"}


def test_clinic_day_paid_once():
    e = ent()
    first = req("CLINIC", date(2026, 10, 12), datetime(2026, 10, 12, 10, 0), datetime(2026, 10, 12, 16, 0), ref="a")
    second = req("CLINIC", date(2026, 10, 19), datetime(2026, 10, 19, 10, 0), datetime(2026, 10, 19, 16, 0), ref="b")
    result = {c.ref: c.code for c in code_absences(e, [first, second])}
    assert result == {"a": "CLN", "b": "PER"}


def test_clinic_already_used_before_october_is_personal():
    assert codes(ent(clinic_used=True), [req("CLINIC", date(2026, 10, 12), datetime(2026, 10, 12, 9, 0), datetime(2026, 10, 12, 16, 0))]) == ["PER"]


def test_clinic_late_notice_is_ltn():
    assert codes(ent(), [req("CLINIC", date(2026, 10, 13), datetime(2026, 10, 13, 12, 50), datetime(2026, 10, 13, 16, 0))]) == ["LTN"]


def test_clinic_for_non_union_is_personal():
    assert codes(ent(union=False, emp_type="TEMP"), [req("CLINIC", date(2026, 10, 13), datetime(2026, 10, 13, 9, 0), datetime(2026, 10, 13, 16, 0))]) == ["PER"]


def test_bereavement_applies_to_temps_and_needs_notice():
    temp = ent(union=False, emp_type="TEMP")
    assert codes(temp, [req("BEREAVEMENT", date(2026, 10, 22), datetime(2026, 10, 22, 8, 36), datetime(2026, 10, 22, 16, 0))]) == ["BRV"]
    assert codes(temp, [req("BEREAVEMENT", date(2026, 10, 22), datetime(2026, 10, 22, 13, 0), datetime(2026, 10, 22, 16, 0))]) == ["LTN"]


def test_bereavement_capped_at_three_days():
    days = [date(2026, 10, d) for d in (19, 20, 21, 22)]
    requests = [req("BEREAVEMENT", d, datetime(2026, 10, 18, 9, 0), datetime(d.year, d.month, d.day, 7, 0), ref=str(d)) for d in days]
    coded = code_absences(ent(), requests)
    assert [c.code for c in coded] == ["BRV", "BRV", "BRV", None]
    assert "three" in coded[3].review_reason


def test_jury_duty_ignores_notice():
    assert codes(ent(union=False, emp_type="TEMP"), [req("JURY", date(2026, 10, 12), datetime(2026, 10, 12, 15, 0), datetime(2026, 10, 12, 16, 0))]) == ["JRY"]


def test_family_emergency_and_personal_are_unpaid_whatever_the_notice():
    assert codes(ent(), [req("FAMILY_EMERGENCY", date(2026, 10, 6), datetime(2026, 10, 6, 4, 0), datetime(2026, 10, 6, 7, 0))]) == ["FEM"]
    assert codes(ent(), [req("PERSONAL", date(2026, 10, 14), datetime(2026, 10, 14, 15, 0), NIGHT_14)]) == ["PER"]


# ---------------------------------------------------------------- exact boundaries of Article 14
import pytest  # noqa: E402
from datetime import date as _d, datetime as _dt, timedelta as _td  # noqa: E402

from app.absence_rules import AbsenceRequest as _Req, Entitlement as _Ent, code_absences as _code  # noqa: E402

_DAY = _d(2026, 10, 20)


def _ent(**k):
    base = dict(union_member=True, employment_type="PERMANENT", hire_date=_DAY - _td(days=90),
                sick_days_remaining=1, clinic_day_used=False)
    return _Ent(**{**base, **k})


def _req(kind, on=_DAY, notice=_td(hours=4)):
    start = _dt.combine(on, _dt.min.time()).replace(hour=7)
    return _Req(f"{kind}{on}", kind, on, start - notice, start)


def _codes(ent, reqs):
    return [c.code for c in _code(ent, reqs)]


@pytest.mark.parametrize("ent, reqs, expected", [
    (_ent(), [_req("SICK")], ["SKP"]),                                              # day 90, exactly 4 hours
    (_ent(hire_date=_DAY - _td(days=89)), [_req("SICK")], ["SKU"]),                 # day 89 is still probation
    (_ent(), [_req("SICK", notice=_td(hours=4) - _td(minutes=1))], ["LTN"]),        # one minute short
    (_ent(), [_req("SICK"), _req("SICK", _DAY + _td(1))], ["SKP", "SKU"]),          # one day left
    (_ent(), [_req("SICK", _DAY + _td(1)), _req("SICK")], ["SKP", "SKU"]),          # given out of order
    (_ent(), [_req("SICK", notice=_td(hours=1)), _req("SICK", _DAY + _td(1))], ["LTN", "SKP"]),  # late keeps the day
    (_ent(sick_days_remaining=0), [_req("SICK")], ["SKU"]),
    (_ent(employment_type="TEMP"), [_req("SICK")], ["SKU"]),                        # 14.10
    (_ent(union_member=False), [_req("JURY", notice=_td(0))], ["JRY"]),             # 14.6 applies to all, no notice
    (_ent(union_member=False), [_req("BEREAVEMENT")], ["BRV"]),                     # 14.5 applies to all
    (_ent(clinic_day_used=True), [_req("CLINIC")], ["PER"]),
    (_ent(), [_req("BEREAVEMENT", _DAY + _td(i)) for i in range(4)], ["BRV", "BRV", "BRV", None]),  # 4th day: review
])
def test_article_14_at_its_exact_boundaries(ent, reqs, expected):
    assert _codes(ent, reqs) == expected
