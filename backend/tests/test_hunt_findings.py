"""Failures found by an adversarial hunt, each reproduced as a test before the fix."""

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.absence_rules import CodedAbsence
from app.callouts import AbsenceEvent, Message, PostingIndex, code_events, interpret, message_digest, resolve_days
from app.exceptions import ExceptionLog
from app.extraction import DayReference
from app.payroll_writer import Audit, PayrollWriter, Submission, event_key
from tests.fakes import FakePayroll
from tests.golden.extractions import absent, day
from tests.test_golden import DATA, SNAP, result  # noqa: F401

needs_sample = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()), reason="no sample")


def emp(eid="E1", pid=10001, sick=1, shift="NIGHT", etype="PERMANENT"):
    hr = SimpleNamespace(union_member=True, employment_type=etype, sick_days_remaining=sick, clinic_day_used=False,
                         shift=shift, first_name="A", last_name="B", job_class="Cleaner", hire_date=date(2020, 1, 1))
    return SimpleNamespace(id=eid, hr=hr, hire_date=date(2020, 1, 1), payroll_id=pid, payroll_status="ACTIVE",
                           employed_on=lambda d: True, is_permanent=etype == "PERMANENT", name="A B",
                           home_building=lambda d: "X")


def event(e, d, kind="SICK", ref="r", source="area_manager_chat", at=None, held=False, code="SKP"):
    at = at or datetime.combine(d, datetime.min.time()).replace(hour=8)
    m = Message(source, ref, "Chat", at, at, "chat message time", "x", "x")
    ev = AbsenceEvent(m, None, e, d, "NIGHT", kind, at, 0.95)
    if held:
        ev.hold_reasons.append("held for a person")
    ev.coded = CodedAbsence("x", d, code, "rule")
    return ev


# 1 and 2: the payroll keeps 40 characters of the note; the key must survive that and be unique per absence

def test_submission_key_fits_in_what_payroll_keeps_and_names_the_employee():
    a = event(emp("E1", 10001), date(2026, 10, 14), ref="2026-10-14 06:05:00")
    b = event(emp("E2", 10002), date(2026, 10, 14), ref="2026-10-14 06:05:00")
    assert len(event_key(a)) <= 20 and event_key(a) != event_key(b)


def run_once(fake, tmp_path, evs):
    w = PayrollWriter(fake, Audit(tmp_path / "a.jsonl"), dry_run=False, settle_timeout=1)
    subs = [Submission(e, event_key(e), "written") for e in evs]
    for s in subs:
        w.write(s)
    orphans = w.reconcile(subs)
    return subs, orphans


def test_truncated_notes_still_reconcile_and_same_minute_chat_messages_both_stay(tmp_path):
    fake = FakePayroll([])
    fake.note_limit = 40
    evs = [event(emp("E1", 10001), date(2026, 10, 14), ref="2026-10-14 06:05:00"),
           event(emp("E2", 10002), date(2026, 10, 14), ref="2026-10-14 06:05:00")]
    subs, orphans = run_once(fake, tmp_path, evs)
    assert orphans == [] and len(fake.live()) == 2
    subs2, orphans2 = run_once(fake, tmp_path, evs)
    assert orphans2 == [] and len(fake.live()) == 2 and {s.submission_id for s in subs2} == {s.submission_id for s in subs}


# 3: a review decision belongs to one absence, not to every message sharing its timestamp

def test_review_decisions_are_matched_per_employee():
    from app.pipeline import apply_reviews
    susan, andre = emp("E1", 10001), emp("E2", 10002)
    a = event(susan, date(2026, 10, 28), ref="2026-10-28 09:05:00", held=True)
    b = event(andre, date(2026, 10, 28), ref="2026-10-28 09:05:00", held=True)
    reviews = {("area_manager_chat", "2026-10-28 09:05:00", "2026-10-28", "E1", message_digest(a.message.text)):
               {"action": "approve", "code": "SKP", "note": "Susan"}}
    apply_reviews([a, b], reviews, {"SKP"})
    assert (a.held, b.held) == (False, True)


# 4: a pending earlier sick absence decides how much balance is left for later ones

def test_a_held_earlier_sick_absence_holds_later_ones_that_depend_on_the_balance():
    e = emp(sick=1)
    early = event(e, date(2026, 10, 5), held=True)
    early.hold_reasons = ["confidence 0.50 below review threshold 0.8"]
    late = event(e, date(2026, 10, 12))
    late.coded = None
    code_events([early, late], (date(2026, 10, 1), date(2026, 10, 31)))
    assert late.held and any("earlier" in h for h in late.hold_reasons)


# 5: a weekday named on that same weekday, and a weekday in the past

def ref(kind, weekday=None):
    return DayReference(kind=kind, weekday=weekday, date=None, words="")


def test_same_and_past_weekday_references():
    fri, tue = date(2026, 10, 16), date(2026, 10, 13)
    assert resolve_days([ref("WEEKDAY", "FRI")], fri) == [fri]
    assert resolve_days([ref("PAST_WEEKDAY", "MON")], tue) == [date(2026, 10, 12)]
    assert resolve_days([ref("PAST_WEEKDAY", "TUE")], tue) == [date(2026, 10, 6)]


# 6, 7, 8 on real sample employees

def decide(result, caller, x, at, source="reception_log", channel="Phone", received=None, basis="call logged"):
    msg = Message(source, "t", channel, at, received or at, basis, caller, "")
    ev = interpret(msg, x, result.employees, result.buildings, PostingIndex([], {}, result.employees), 0.8)
    code_events([ev], (date(2026, 10, 1), date(2026, 10, 31)))
    return ev


@needs_sample
def test_a_contact_time_stated_for_yesterday_is_dated_yesterday(result):
    x = absent("Kevin Harris", "SICK", "Bramwell Annex", "DAY", [day("TODAY")], stated="06:30")
    x.stated_contact_day = day("YESTERDAY")
    ev = decide(result, "Carmen Ortiz", x, datetime(2026, 10, 13, 8, 0), source="area_manager_chat", channel="Chat")
    assert ev.received_at == datetime(2026, 10, 12, 6, 30) and ev.coded.code == "SKP"


@needs_sample
def test_a_voicemail_stamp_after_its_transcription_is_not_trusted(result):
    from app.callouts import build_messages
    row = SimpleNamespace(ref="9", channel="Voicemail", vm_received=datetime(2026, 10, 20, 13, 0),
                          logged_at=datetime(2026, 10, 20, 8, 40), caller="Ilir Shala", message="")
    msg = build_messages([row], [])[0]
    assert msg.received_basis.startswith("log time")


@needs_sample
def test_a_shift_in_the_message_that_contradicts_the_roster_is_held(result):
    x = absent("Kevin Harris", "SICK", "Bramwell Annex", "NIGHT", [day("TODAY")])
    ev = decide(result, "Kevin Harris", x, datetime(2026, 10, 14, 10, 0))
    assert ev.held and any("roster says DAY" in h for h in ev.hold_reasons)


# 9: two approved transfers for one person

def test_home_building_before_the_first_of_two_transfers():
    from app.resolve import Employee, HomeChange
    e = Employee(SimpleNamespace(home_location="BLD-01"), {"BLD-01": "A"})
    e.home_changes = [HomeChange(date.min, "B", "paf2"), HomeChange(date(2026, 10, 20), "C", "paf2"),
                      HomeChange(date.min, "A", "paf1"), HomeChange(date(2026, 10, 10), "B", "paf1")]
    assert [e.home_building(date(2026, 10, d)) for d in (5, 15, 25)] == ["A", "B", "C"]


# 10: invoice descriptions with weekday names, and a night line dated the morning after

def test_invoice_shift_words_and_night_lines_dated_next_morning():
    from app.coverage import Coverage, match_invoices
    from app.finance_reports import InvoiceLine
    person = SimpleNamespace(hr=SimpleNamespace(first_name="Ilir", last_name="SHALA"), id="E10037")
    c = Coverage({"posting_id": "P-1"}, "Corlett Building", date(2026, 10, 20), "N", "CALLOUT", "FILLED", "", None,
                 "W", "OT", person, billable=Decimal("299.82"))
    d = Coverage({"posting_id": "P-2"}, "Corlett Building", date(2026, 10, 22), "N", "CALLOUT", "FILLED", "", None,
                 "W", "OT", person, billable=Decimal("299.82"))
    lines = [InvoiceLine("NFS", "I", date(2026, 10, 25), "C", "Corlett", "2026-10", "Corlett Bldg", 1, "COVERAGE",
                         date(2026, 10, 20), "Coverage labor Tuesday 10/20 - I. Shala", Decimal("299.82")),
             InvoiceLine("NFS", "I", date(2026, 10, 25), "C", "Corlett", "2026-10", "Corlett Bldg", 2, "COVERAGE",
                         date(2026, 10, 23), "Coverage night ending 10/23", Decimal("299.82"))]
    match_invoices([c, d], lines, {"Corlett Building": SimpleNamespace(name="Corlett Building")}, "2026-10", ExceptionLog())
    assert (c.invoice_line.line, d.invoice_line.line) == (1, 2)


# 11: the wage schedule from the real PDF, for a January period

@pytest.mark.skipif(not DATA.exists(), reason="no sample")
def test_january_shifts_before_the_first_full_week_use_last_years_rate():
    from app.contracts import parse_wage_schedule, pdf_text
    path = DATA / "contracts" / "CBA_Appendix_Wage_Schedule.pdf"
    w = parse_wage_schedule(path, pdf_text(path), 2027)
    assert w.base_rate("Cleaner", True, "PERMANENT", date(2027, 1, 1)) == Decimal("24.10")
    assert w.base_rate("Cleaner", True, "PERMANENT", date(2027, 1, 4)) == Decimal("24.94")
    assert parse_wage_schedule(path, pdf_text(path), 2031).base_rate("Cleaner", True, "PERMANENT") == Decimal("24.94")


# 12: rejected in review is not a call-out

def test_an_absence_rejected_in_review_is_not_counted_as_a_call_out():
    from app.pipeline import apply_reviews
    a = event(emp(), date(2026, 10, 19), ref="31", source="reception_log", held=True)
    apply_reviews([a], {("reception_log", "31", "2026-10-19", "E1", message_digest(a.message.text)):
                        {"action": "reject", "code": None, "note": "not an absence"}}, {"SKP"})
    assert a.rejected and a.held


# 13 and 16: chat headers, and message text left as written

def test_chat_header_variants_and_untouched_message_text(tmp_path):
    from app.sources import read_chat_with_issues
    (tmp_path / "callouts").mkdir()
    (tmp_path / "callouts" / "c.txt").write_text(
        "[10/23/26 10:40:00 AM] Carmen Ortiz: Miguel R sick tonight\n"
        "[2026-10-07, 21:47:00] Paul Brennan: ok\n"
        "[23/10/2026, 09:00] Paul Brennan: dd/mm export\n"
        "[10/07/26 at 9:47] Paul Brennan: unreadable header\n"
        "[10/08/26, 9:05 AM] Paul Brennan: I am sick, Amanda and Pam pm shift\n", encoding="utf-8")
    msgs, issues = read_chat_with_issues(tmp_path)
    assert [m.ref for m in msgs] == ["2026-10-23 10:40:00", "2026-10-07 21:47:00", "2026-10-23 09:00:00", "2026-10-08 09:05:00"]
    assert msgs[-1].text == "I am sick, Amanda and Pam pm shift"
    assert len(issues) == 1 and "10/07/26 at 9:47" in issues[0][1]


# 14: a payment received before the as-of date for an invoice issued after it

def test_payment_received_before_the_as_of_date_for_a_later_invoice_is_open_credit():
    from app.finance_reports import ArDoc
    from app.kpis import ar_aging
    docs = [ArDoc("NBS", "C", "X", "INV", "I-9", "", date(2026, 11, 2), date(2026, 12, 2), Decimal("500")),
            ArDoc("NBS", "C", "X", "PMT", "P-9", "I-9", date(2026, 10, 30), None, Decimal("-500"))]
    totals, _ = ar_aging(docs, date(2026, 10, 31), ExceptionLog())
    assert sum(totals.values()) == Decimal("-500")


# 15: a floater's absence needs evidence they were working that day

@needs_sample
def test_a_floater_absence_without_any_assignment_that_day_is_held(result):
    x = absent("Teuta Berisha", "SICK", None, "NIGHT", [day("TODAY")])
    ev = decide(result, "Teuta Berisha", x, datetime(2026, 10, 14, 9, 0))
    assert ev.held and any("not assigned" in h for h in ev.hold_reasons)


# 17: blank and unusual cells do not crash the run

def test_unusual_cells_do_not_crash():
    from app.sources import _cell_time_or_none, _punch_time, _vm_time
    from app.timeparse import parse_date
    assert _cell_time_or_none(None) is None
    assert _punch_time("10/05 07:02").month == 10
    assert parse_date("Oct 5, 2026") == date(2026, 10, 5)
    assert _vm_time(46314.25, datetime(2026, 10, 20, 8, 40)) == datetime(2026, 10, 19, 6, 0)
    assert _vm_time("22:15", datetime(2026, 10, 20, 8, 40)) == datetime(2026, 10, 19, 22, 15)
    assert _vm_time("07:15", datetime(2026, 10, 20, 8, 40)) == datetime(2026, 10, 20, 7, 15)


def test_a_code_payroll_does_not_accept_is_held_before_it_can_use_a_balance():
    e = emp(sick=5)
    first = event(e, date(2026, 10, 5), kind="CLINIC")
    second = event(e, date(2026, 10, 20), kind="CLINIC")
    first.coded = second.coded = None
    code_events([first, second], (date(2026, 10, 1), date(2026, 10, 31)), accepted_codes={"SKP", "SKU", "LTN", "PER"})
    assert first.held and any("not accepted by payroll" in h for h in first.hold_reasons)
    assert second.held  # the clinic day was never used, so the second visit is not a plain PER
    assert second.coded.code != "PER" or any("earlier" in h for h in second.hold_reasons)
