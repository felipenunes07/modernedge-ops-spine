"""Model answers the schema accepts but that are wrong: the record is held or reported, never a crash or a silent change."""

import tempfile
from datetime import date, datetime
from pathlib import Path

import pytest

from app.callouts import resolve_day, stated_time
from app.config import Settings
from app.extraction import CalloutExtraction, DayReference, PafExtraction
from app.pipeline import ApiSnapshot, process
from tests.fakes import FakePayroll
from tests.golden.extractions import FixtureReader
from tests.test_golden import DATA, SNAP

needs_sample = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()), reason="no sample")


@pytest.mark.parametrize("text", ["10/05/2026", "2026-02-30", "next Friday", ""])
def test_a_date_the_model_wrote_wrongly_resolves_to_no_day(text):
    assert resolve_day(DayReference(kind="DATE", weekday=None, date=text, words=""), date(2026, 10, 5)) is None


@pytest.mark.parametrize("text", ["25:00", "12:75", "noon", "7"])
def test_an_impossible_contact_time_is_not_a_time(text):
    assert stated_time(datetime(2026, 10, 5, 9, 0), text) is None


class Mutating(FixtureReader):
    def __init__(self, callout=None, paf=None):
        self.c, self.p = callout, paf

    def callout(self, msg):
        x = super().callout(msg)
        return self.c(x.model_copy(deep=True)) if self.c and x.is_absence_report else x

    def paf(self, path):
        x = super().paf(path)
        return self.p(x.model_copy(deep=True)) if self.p else x


def run(reader):
    s = Settings(data_dir=DATA, output_dir=Path(tempfile.mkdtemp()), period="2026-10", payroll_mode="live")
    return process(s, ApiSnapshot.load(SNAP), reader, FakePayroll([]))


def with_bad_extra_day(x):
    x.days = x.days + [DayReference(kind="DATE", weekday=None, date="10/05/2026", words="the 5th")]
    return x


@needs_sample
def test_an_unreadable_day_next_to_readable_ones_holds_the_report_instead_of_dropping_the_day():
    res = run(Mutating(callout=with_bad_extra_day))
    assert not [s for s in res.submissions if s.decision == "written"]
    assert all(any("could not be read" in r for r in s.event.hold_reasons) for s in res.submissions)


def paf_set(**kw):
    def f(x):
        for k, v in kw.items():
            setattr(x, k, v)
        return x
    return f


def paf_rows(res):
    return [r for r in res.exceptions.rows if "personnel_action_forms/" in r.source]


@needs_sample
def test_an_approved_form_without_an_effective_date_is_reported_not_dropped():
    rows = paf_rows(run(Mutating(paf=paf_set(effective_date=None))))
    assert sum("effective date missing" in r.issue for r in rows) >= 3


@needs_sample
def test_a_form_whose_employee_id_is_not_on_the_roster_says_it_was_matched_by_name():
    rows = paf_rows(run(Mutating(paf=paf_set(employee_id="99999"))))
    assert any("not on the HR roster; matched on name" in r.issue for r in rows)


@needs_sample
def test_a_barely_legible_form_is_not_applied():
    res = run(Mutating(paf=paf_set(legibility=0.2)))
    rows = paf_rows(res)
    assert any("not applied" in r.action_taken and "legibility" in r.issue for r in rows)
    assert not any(r.action_taken == "applied, please verify" for r in rows)


@needs_sample
def test_a_form_with_no_approval_rows_names_the_three_it_needs():
    rows = paf_rows(run(Mutating(paf=paf_set(approvals=[]))))
    assert any("Human Resources, Operations, Payroll" in r.issue for r in rows)


def _answer_with(field, value, model):
    import json as _json
    from tests.test_sdk_wire import ANSWER
    if model is CalloutExtraction:
        return CalloutExtraction.model_validate_json(_json.dumps(ANSWER).replace('"confidence": 0.93', f'"{field}": {value}'))
    paf = {"union_member": None, "employee_name": "A B", "employee_id": "1", "action": "TRANSFER",
           "effective_date": "2026-10-01", "from_location": None, "to_location": None, "location": None,
           "job_class": None, "pay_rate": None, "other_fields": [], "remarks": None, "approvals": []}
    return PafExtraction.model_validate_json(_json.dumps(paf)[:-1] + f', "{field}": {value}}}')


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1.5", "-0.2"])
def test_a_confidence_the_model_cannot_mean_is_read_as_no_confidence(value):
    assert _answer_with("confidence", value, CalloutExtraction).confidence == 0.0


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1.5", "-0.2"])
def test_a_legibility_the_model_cannot_mean_is_read_as_illegible(value):
    assert _answer_with("legibility", value, PafExtraction).legibility == 0.0


@pytest.mark.parametrize("value", ["0", "0.5", "1"])
def test_a_confidence_inside_zero_to_one_is_kept(value):
    assert _answer_with("confidence", value, CalloutExtraction).confidence == float(value)


@needs_sample
def test_a_nan_confidence_that_reaches_the_rules_is_held_not_written():
    res = run(Mutating(callout=paf_set(confidence=float("nan"))))
    assert not [s for s in res.submissions if s.decision == "written"]
