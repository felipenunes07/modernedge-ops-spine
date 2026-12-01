"""The payroll writer against a fake payroll that behaves like the real one: a 503 can still write."""

from datetime import date, datetime
from types import SimpleNamespace

from app.absence_rules import CodedAbsence
from app.callouts import AbsenceEvent, Message
from app.payroll_writer import Audit, PayrollWriter, Submission, event_key
from tests.fakes import FakePayroll


def event(code="SKP", ref="7", d=date(2026, 10, 14)):
    msg = Message("reception_log", ref, "Phone", datetime(2026, 10, 14, 9), datetime(2026, 10, 14, 9), "call", "x", "x")
    emp = SimpleNamespace(payroll_id=10023, id="E10023")
    ev = AbsenceEvent(msg, None, emp, d, "NIGHT", "SICK", datetime(2026, 10, 14, 9), 0.95)
    ev.coded = CodedAbsence("r", d, code, "rule")
    return ev


def writer(fake, tmp_path, dry=False):
    return PayrollWriter(fake, Audit(tmp_path / "audit.jsonl"), dry_run=dry, settle_timeout=1)


def run_once(fake, tmp_path, ev, dry=False):
    w = writer(fake, tmp_path, dry)
    sub = Submission(ev, event_key(ev), "written")
    w.write(sub)
    if not dry:
        w.reconcile([sub])
        w.settle([sub])
    return sub


def test_503_that_wrote_is_not_written_twice(tmp_path):
    fake = FakePayroll(["503-written", "ok"])
    sub = run_once(fake, tmp_path, event())
    assert len(fake.live()) == 1
    assert sub.submission_id == fake.live()[0]["submission_id"]
    assert sub.final_status == "POSTED"


def test_503_that_did_not_write_is_retried(tmp_path):
    fake = FakePayroll(["503-lost", "503-lost", "ok"])
    sub = run_once(fake, tmp_path, event())
    assert len(fake.live()) == 1 and sub.decision == "written"


def test_rerun_is_idempotent(tmp_path):
    fake = FakePayroll([])
    ev = event()
    first = run_once(fake, tmp_path, ev)
    second = run_once(fake, tmp_path, ev)
    assert len(fake.live()) == 1
    assert first.submission_id == second.submission_id


def test_rerun_with_a_corrected_code_voids_the_old_one(tmp_path):
    fake = FakePayroll([])
    run_once(fake, tmp_path, event("SKP"))
    run_once(fake, tmp_path, event("LTN"))
    assert [s["code"] for s in fake.live()] == ["LTN"]


def test_validation_error_is_held_not_retried(tmp_path):
    fake = FakePayroll(["422"])
    sub = run_once(fake, tmp_path, event())
    assert sub.decision == "held_for_review" and not fake.live()


def test_dry_run_writes_nothing(tmp_path):
    fake = FakePayroll([])
    sub = run_once(fake, tmp_path, event(), dry=True)
    assert not fake.subs and sub.submission_id == "DRY-RUN"


def test_an_existing_entry_by_someone_else_is_adopted_not_duplicated(tmp_path):
    fake = FakePayroll([])
    fake.subs["SUB-X"] = {"submission_id": "SUB-X", "employee_id": 10023, "date": "2026-10-14", "code": "SKP",
                          "hours": 8, "note": "entered by payroll clerk", "status": "POSTED"}
    sub = run_once(fake, tmp_path, event("SKP"))
    assert [s["submission_id"] for s in fake.live()] == ["SUB-X"]
    assert sub.submission_id == "SUB-X" and sub.decision == "written"


def test_a_partial_shift_entered_by_payroll_is_held(tmp_path):
    fake = FakePayroll([])
    sid = fake._new({"employee_id": 10023, "date": "2026-10-14", "code": "SKP", "hours": 4, "note": "clerk"})
    sub = run_once(fake, tmp_path, event())
    assert sub.decision == "held_for_review" and "8 hours" in sub.reason
    assert [(row["submission_id"], row["hours"]) for row in fake.live()] == [(sid, 4)]


def test_a_partial_external_shift_that_appears_after_a_timeout_is_held(tmp_path, monkeypatch):
    import httpx

    fake = FakePayroll([])
    def timeout(body):
        fake._new({**body, "hours": 4, "note": "clerk"})
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(fake, "post_absence", timeout)
    sub = run_once(fake, tmp_path, event())
    assert sub.decision == "held_for_review" and not sub.submission_id
    assert [row["hours"] for row in fake.live()] == [4]


def test_a_conflicting_entry_by_someone_else_is_held_not_overwritten(tmp_path):
    fake = FakePayroll([])
    fake.subs["SUB-X"] = {"submission_id": "SUB-X", "employee_id": 10023, "date": "2026-10-14", "code": "PER",
                          "hours": 8, "note": "entered by payroll clerk", "status": "POSTED"}
    sub = run_once(fake, tmp_path, event("SKP"))
    assert [s["code"] for s in fake.live()] == ["PER"]
    assert sub.decision == "held_for_review" and "PER" in sub.reason


def test_a_failed_void_blocks_the_replacement_write(tmp_path):
    fake = FakePayroll([])
    run_once(fake, tmp_path, event("SKP"))
    fake.void_fails = True
    sub = run_once(fake, tmp_path, event("LTN"))
    assert [s["code"] for s in fake.live()] == ["SKP"]
    assert sub.decision == "held_for_review"


def test_payroll_down_during_lookup_holds_instead_of_crashing(tmp_path):
    fake = FakePayroll(["503-lost"])
    fake.lookup_fails_after_first = True
    sub = run_once(fake, tmp_path, event())
    assert sub.decision == "held_for_review" and "unavailable" in sub.reason


def test_two_outside_entries_for_one_absence_are_held_not_adopted(tmp_path):
    fake = FakePayroll([])
    for sid, code in (("SUB-X", "SKP"), ("SUB-Y", "PER")):
        fake.subs[sid] = {"submission_id": sid, "employee_id": 10023, "date": "2026-10-14", "code": code,
                          "hours": 8, "note": "entered by payroll clerk", "status": "POSTED"}
    sub = run_once(fake, tmp_path, event("SKP"))
    assert sub.decision == "held_for_review" and "SKP, PER" in sub.reason
    assert sorted(s["submission_id"] for s in fake.live()) == ["SUB-X", "SUB-Y"]


def test_a_run_that_could_not_read_a_message_does_not_void_its_earlier_submission(tmp_path):
    fake = FakePayroll([])
    run_once(fake, tmp_path, event("SKP", ref="7"))
    w = writer(fake, tmp_path)
    orphans = w.reconcile([])  # this run decided nothing (e.g. the model was unavailable)
    assert [s["code"] for s in fake.live()] == ["SKP"]
    assert orphans == [fake.live()[0]["submission_id"]]


def test_reconcile_still_voids_a_duplicate_of_an_absence_decided_this_run(tmp_path):
    fake = FakePayroll(["503-written", "ok"])
    ev = event("SKP")
    w = writer(fake, tmp_path)
    sub = Submission(ev, event_key(ev), "written")
    w.write(sub)
    fake._new({"employee_id": 10023, "date": "2026-10-14", "code": "SKP", "hours": 8, "note": sub.key + " | late copy"})
    w.reconcile([sub])
    assert len(fake.live()) == 1 and fake.live()[0]["submission_id"] == sub.submission_id
