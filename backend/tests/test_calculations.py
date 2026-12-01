from datetime import date, datetime
from decimal import Decimal

from app.callouts import resolve_days, stated_time
from app.coverage import billable_amount, final_assignment
from app.exceptions import ExceptionLog
from app.extraction import DayReference
from app.finance_reports import ArDoc
from app.kpis import ar_aging, bucket


def ref(kind, weekday=None, d=None):
    return DayReference(kind=kind, weekday=weekday, date=d, words="")


def test_relative_days():
    thu = date(2026, 10, 22)
    assert resolve_days([ref("TODAY")], thu) == [thu]
    assert resolve_days([ref("TOMORROW")], thu) == [date(2026, 10, 23)]
    assert resolve_days([ref("TODAY"), ref("WEEKDAY", "FRI")], thu) == [thu, date(2026, 10, 23)]
    assert resolve_days([ref("WEEKDAY", "TUE")], thu) == [date(2026, 10, 27)]  # "jury duty on Tuesday"
    assert resolve_days([ref("WEEKDAY", "MON")], date(2026, 10, 9)) == [date(2026, 10, 12)]
    # the same weekday is today; the pipeline holds it unless dispatch confirms
    assert resolve_days([ref("WEEKDAY", "THU")], thu) == [thu]


def test_stated_contact_time_must_precede_the_message():
    posted = datetime(2026, 10, 15, 13, 20)
    assert stated_time(posted, "10:32") == datetime(2026, 10, 15, 10, 32)
    assert stated_time(posted, "14:00") is None
    assert stated_time(posted, None) is None


def test_billable_amount_matches_client_invoices():
    # figures the client actually billed, recomputed from the agreement formula
    assert billable_amount(Decimal("25.35"), True, Decimal("0.32"), Decimal("0.15")) == Decimal("461.78")
    assert billable_amount(Decimal("24.10"), False, Decimal("0.32"), Decimal("0.15")) == Decimal("292.67")
    assert billable_amount(Decimal("21.00"), False, Decimal("0.18"), Decimal("0.15")) == Decimal("227.98")
    assert billable_amount(Decimal("29.80"), True, Decimal("0.32"), Decimal("0.12")) == Decimal("528.68")
    assert billable_amount(Decimal("25.35"), False, Decimal("0.32"), Decimal("0.12")) == Decimal("299.82")


def test_final_assignment_follows_unassign():
    events = [
        {"type": "ASSIGNED", "worker_id": "W-1", "fill_type": "STANDARD"},
        {"type": "UNASSIGNED", "worker_id": "W-1"},
        {"type": "ASSIGNED", "worker_id": "W-2", "fill_type": "OT"},
    ]
    assert final_assignment(events) == ("W-2", "OT")
    assert final_assignment(events[:2]) == (None, None)


def test_aging_buckets():
    assert [bucket(d) for d in (-5, 0, 1, 30, 31, 60, 61, 90, 91)] == [
        "current", "current", "1_30", "1_30", "31_60", "31_60", "61_90", "61_90", "over_90"]


def doc(t, no, amt, doc_d, due=None, apply_to=""):
    return ArDoc("NBS", "C-1", "X", t, no, apply_to, doc_d, due, Decimal(amt))


def test_ar_aging_applies_payments_and_ages_credit_memos_from_their_date():
    as_of = date(2026, 10, 31)
    docs = [
        doc("INV", "A", "100.00", date(2026, 9, 30), date(2026, 10, 30)),
        doc("PMT", "P1", "-60.00", date(2026, 10, 27), apply_to="A"),
        doc("INV", "B", "50.00", date(2026, 8, 31), date(2026, 9, 30)),
        doc("PMT", "P2", "-50.00", date(2026, 9, 28), apply_to="B"),
        doc("CM", "C", "-10.00", date(2026, 10, 27)),
        doc("INV", "D", "70.00", date(2026, 11, 2), date(2026, 12, 2)),  # after the as-of date
    ]
    totals, items = ar_aging(docs, as_of, ExceptionLog())
    assert totals["1_30"] == Decimal("30.00")  # 40 open on A, 1 day late, plus the -10 credit memo, 4 days old
    assert sum(totals.values()) == Decimal("30.00")
    assert {i.doc.doc_no for i in items} == {"A", "C"}


def test_voicemail_timestamp_without_year_tolerates_clock_skew():
    from app.sources import _vm_time
    assert _vm_time("10/19 12:50", datetime(2026, 10, 19, 12, 45)) == datetime(2026, 10, 19, 12, 50)
    assert _vm_time("12/31 23:10", datetime(2027, 1, 2, 8, 40)) == datetime(2026, 12, 31, 23, 10)


def test_earliest_time_an_untimestamped_voicemail_could_have_been_left():
    from app.callouts import earliest_voicemail_time
    assert earliest_voicemail_time(datetime(2026, 10, 20, 8, 40)) == datetime(2026, 10, 19, 17, 30)
    assert earliest_voicemail_time(datetime(2026, 10, 19, 8, 40)) == datetime(2026, 10, 16, 17, 30)  # Monday


def test_bereavement_cap_counts_paid_days_only():
    from app.absence_rules import AbsenceRequest, Entitlement, code_absences
    e = Entitlement(True, "PERMANENT", date(2020, 1, 1), 5, False)
    days = [date(2026, 10, d) for d in (19, 20, 21, 22)]
    late = AbsenceRequest("a", "BEREAVEMENT", days[0], datetime(2026, 10, 19, 6, 0), datetime(2026, 10, 19, 7, 0))
    rest = [AbsenceRequest(str(d), "BEREAVEMENT", d, datetime(2026, 10, 18, 9, 0), datetime(d.year, d.month, d.day, 7, 0))
            for d in days[1:]]
    assert [c.code for c in code_absences(e, [late, *rest])] == ["LTN", "BRV", "BRV", "BRV"]


def test_on_site_ignores_the_coverers_own_earlier_shift():
    from types import SimpleNamespace

    from app.coverage import Coverage, attach_punches
    from app.sources import Punch
    emp = SimpleNamespace(id="E1")
    b = SimpleNamespace(ta_sites={"SITE"})
    c = Coverage({"posting_id": "P-1"}, "B", date(2026, 10, 2), "N", "CALLOUT", "FILLED", "", None, "W", "OT", emp)
    punches = [Punch("1", "x", "SITE", "OUT", datetime(2026, 10, 2, 14, 58), "", "a"),
               Punch("1", "x", "SITE", "IN", datetime(2026, 10, 2, 15, 47), "", "b")]
    attach_punches([c], punches, {"1": emp}, {"B": b})
    assert c.on_site == (datetime(2026, 10, 2, 15, 47), None)
    punches.append(Punch("1", "x", "SITE", "OUT", datetime(2026, 10, 3, 0, 12), "", "c"))
    attach_punches([c], punches, {"1": emp}, {"B": b})
    assert c.on_site == (datetime(2026, 10, 2, 15, 47), datetime(2026, 10, 3, 0, 12))


def test_duplicate_source_keys_are_all_kept():
    from app.store import unique_keys
    out = list(unique_keys([("chat", "t1", 1), ("chat", "t1", 2), ("chat", "t2", 3)]))
    assert out == [("chat", "t1", 1), ("chat", "t1#2", 2), ("chat", "t2", 3)]
