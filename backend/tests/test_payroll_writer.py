"""The payroll writer against a fake payroll that behaves like the real one: a 503 can still write."""

import itertools
from datetime import date, datetime
from types import SimpleNamespace

from app.absence_rules import CodedAbsence
from app.callouts import AbsenceEvent, Message
from app.payroll_writer import Audit, PayrollWriter, Submission, event_key


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body
        self.text = str(body)

    def json(self):
        return self._body


class FakePayroll:
    def __init__(self, script):
        self.script = list(script)  # per POST: "ok", "503-written", "503-lost", "422"
        self.subs = {}
        self.ids = (f"SUB-{i}" for i in itertools.count(1))
        self.http = SimpleNamespace(delete=self.delete)

    def _new(self, body):
        sid = next(self.ids)
        self.subs[sid] = {**body, "submission_id": sid, "status": "RECEIVED"}
        return sid

    def post_absence(self, body):
        step = self.script.pop(0) if self.script else "ok"
        if step == "ok":
            return FakeResponse(202, {"submission_id": self._new(body), "status": "RECEIVED"})
        if step == "503-written":
            self._new(body)
            return FakeResponse(503, {"error": "unavailable"})
        if step == "503-lost":
            return FakeResponse(503, {"error": "unavailable"})
        return FakeResponse(422, {"detail": {"error": "INVALID_DATE"}})

    def absences(self, **f):
        return [s for s in self.subs.values()
                if all(str(s.get(k)) == str(v) for k, v in f.items())]

    def delete(self, path):
        sid = path.rsplit("/", 1)[-1]
        self.subs[sid]["status"] = "VOIDED"
        return FakeResponse(200, self.subs[sid])

    def get_absence(self, sid):
        s = self.subs[sid]
        if s["status"] == "RECEIVED":
            s["status"] = "POSTED"
        return s

    def live(self):
        return [s for s in self.subs.values() if s["status"] in ("RECEIVED", "POSTED")]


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
