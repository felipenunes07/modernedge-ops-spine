"""A model outage degrades the run instead of erasing it, and a review decision only applies to the message it read.

An outage holds every absence and writes nothing to payroll (balances depend on every absence of the employee, so
a partial write could spend a balance twice), but the files, KPIs, AR aging and backup notes are still published.
A review decision is bound to the message text, so a decision taken on one dataset never lands on another
dataset's absence that happens to share the source, row, date and employee.
"""

import csv
import json
from dataclasses import replace
from datetime import date

import pytest

from app.config import Settings
from app.llm import ModelServiceUnavailable
from app.pipeline import ApiSnapshot, apply_reviews, message_digest, process
from tests.fakes import FakePayroll
from tests.golden.extractions import FixtureReader
from tests.test_golden import DATA, SNAP
from tests.test_hunt_findings import emp, event
from tests.test_sdk_wire import ANSWER, Wire, llm_on, message, read

needs_sample = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()), reason="no sample")


def test_after_one_provider_failure_uncached_reads_fail_fast_and_cached_reads_still_work(tmp_path):
    from app.extraction import read_callout
    err = {"type": "error", "error": {"type": "authentication_error", "message": "bad key"}}
    wire = Wire((200, message(json.dumps(ANSWER))), (401, err))
    llm = llm_on(tmp_path, wire)
    read(llm)
    with pytest.raises(ModelServiceUnavailable):
        read_callout(llm, "log:8", "phone", "2026-10-15 16:05", "Bo", "Bo sick")
    with pytest.raises(ModelServiceUnavailable, match="earlier in this run"):
        read_callout(llm, "log:9", "phone", "2026-10-16 16:05", "Cy", "Cy sick")
    assert read(llm).absent_worker_name == "Ana Lopez"
    assert len(wire.requests) == 2


def run_with(tmp_path, reader, mode="live"):
    s = Settings(data_dir=DATA, output_dir=tmp_path, period="2026-10", payroll_mode=mode)
    payroll = FakePayroll([])
    return process(s, ApiSnapshot.load(SNAP), reader, payroll), payroll


def rows(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


@needs_sample
def test_a_provider_outage_on_a_call_out_holds_every_absence_and_still_publishes(tmp_path):
    class Reader(FixtureReader):
        def callout(self, msg):
            if msg.source == "reception_log" and msg.ref == "2":
                raise ModelServiceUnavailable("model API error: APIConnectionError")
            return super().callout(msg)

    res, payroll = run_with(tmp_path, Reader())
    assert not payroll.subs
    assert len(res.submissions) >= 52
    assert {x.decision for x in res.submissions} == {"held_for_review"}
    two = next(x for x in res.submissions if x.event.message.source == "reception_log" and x.event.message.ref == "2")
    assert "model service unavailable" in two.reason
    golden, _ = run_with(tmp_path / "golden", FixtureReader(), mode="dry-run")
    would_write = {(x.event.message.source, x.event.message.ref, x.event.date) for x in golden.submissions
                   if x.decision == "written"}
    for x in res.submissions:
        if x is not two and (x.event.message.source, x.event.message.ref, x.event.date) in would_write:
            assert "model service failed earlier in this run" in x.reason, x.reason
    for name in ("kpis_by_building.csv", "ar_aging.csv", "payroll_submissions.csv", "exceptions.csv",
                 "decisions_log.md"):
        assert (tmp_path / name).exists(), name
    assert len(rows(tmp_path / "kpis_by_building.csv")) == 6
    assert any(tmp_path.joinpath("backup_notes").iterdir())
    model_rows = [r for r in rows(tmp_path / "exceptions.csv") if r["source"] == "model"]
    assert model_rows and "no absence written to payroll" in model_rows[0]["action_taken"]


@needs_sample
@pytest.mark.parametrize("method", ["paf", "amendment"])
def test_a_provider_outage_on_a_form_or_amendment_still_publishes(tmp_path, method):
    class Reader(FixtureReader):
        pass

    def down(self, *a, **k):
        raise ModelServiceUnavailable("model API error: InternalServerError")
    setattr(Reader, method, down)

    res, payroll = run_with(tmp_path, Reader())
    assert not payroll.subs and {x.decision for x in res.submissions} == {"held_for_review"}
    assert (tmp_path / "kpis_by_building.csv").exists()
    assert any(r["source"] == "model" for r in rows(tmp_path / "exceptions.csv"))


def test_a_review_decision_applies_only_to_the_message_it_was_taken_on():
    e = emp()
    same = event(e, date(2026, 10, 19), ref="31", source="reception_log", held=True)
    other = event(e, date(2026, 10, 19), ref="31", source="reception_log", held=True)
    other.message = replace(other.message, text="a different call on another dataset")
    decision = {"action": "reject", "code": None, "note": "not an absence"}
    key = ("reception_log", "31", "2026-10-19", "E1", message_digest(same.message.text))
    apply_reviews([same, other], {key: decision}, {"SKP"})
    assert same.rejected and not other.rejected
