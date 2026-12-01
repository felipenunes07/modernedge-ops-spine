"""The whole pipeline on the sample with one input missing or damaged: it finishes and says what it skipped."""

import shutil
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import ApiSnapshot, process
from tests.fakes import FakePayroll
from tests.golden.extractions import FixtureReader
from tests.test_golden import DATA, SNAP

needs_sample = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()), reason="no sample")


def run(tmp_path, damage):
    data = tmp_path / "data"
    shutil.copytree(DATA, data)
    damage(data)
    s = Settings(data_dir=data, output_dir=tmp_path / "out", period="2026-10", payroll_mode="dry-run")
    return process(s, ApiSnapshot.load(SNAP), FixtureReader(), FakePayroll([]))


def issues(res):
    return " | ".join(r.issue for r in res.exceptions.rows)


@needs_sample
def test_failed_snapshot_restores_published_files_and_notes(tmp_path):
    from unittest.mock import Mock
    from app.pipeline import publish_outputs
    from app.run_operations import OUTPUTS

    result = run(tmp_path, lambda data: None)
    out = result.settings.output_dir
    for name in OUTPUTS:
        (out / name).write_text("previous " + name, encoding="utf-8")
    note = out / "backup_notes" / "previous.txt"
    note.write_text("old note", encoding="utf-8")
    store = Mock()
    store.save.side_effect = RuntimeError("snapshot failed")
    with pytest.raises(RuntimeError, match="snapshot failed"):
        publish_outputs(result, store)
    for name in OUTPUTS:
        assert (out / name).read_text(encoding="utf-8") == "previous " + name
    assert note.read_text(encoding="utf-8") == "old note"


def remove(pattern):
    return lambda d: [p.unlink() for p in d.glob(pattern)]


def add_punch(line):
    return lambda d: (d / "time_attendance" / "ta_punches_2026-10-01_to_2026-10-18.csv").open("a").write(line)


@needs_sample
@pytest.mark.parametrize("damage, says", [
    (remove("callouts/*.txt"), "chat"),
    (remove("callouts/*.xlsx"), "call log"),
    (remove("contracts/CBA_Appendix_Wage_Schedule.pdf"), "wage schedule"),
    (add_punch("0010041,X,CORLETT BLDG,IN,not a time,D\n"), "punch"),
    (add_punch(",,,,,\n"), "punch"),
])
def test_a_missing_or_damaged_input_is_reported_and_the_run_finishes(tmp_path, damage, says):
    res = run(tmp_path, damage)
    assert says in issues(res).lower()


@needs_sample
@pytest.mark.parametrize("provider_down", [False, True])
def test_unreadable_message_is_held_or_provider_failure_stops_publication(tmp_path, provider_down):
    from app.llm import LlmUnavailable, ModelServiceUnavailable

    class Reader(FixtureReader):
        def callout(self, message):
            if message.source == "reception_log" and message.ref == "2":
                if provider_down:
                    raise ModelServiceUnavailable("provider offline")
                raise LlmUnavailable("invalid extraction")
            return super().callout(message)

    s = Settings(data_dir=DATA, output_dir=tmp_path, period="2026-10", payroll_mode="live")
    payroll = FakePayroll([])
    if provider_down:
        with pytest.raises(ModelServiceUnavailable):
            process(s, ApiSnapshot.load(SNAP), Reader(), payroll)
        assert not payroll.subs and not (tmp_path / "payroll_submissions.csv").exists()
    else:
        res = process(s, ApiSnapshot.load(SNAP), Reader(), payroll)
        held = next(x for x in res.submissions
                    if x.event.message.source == "reception_log" and x.event.message.ref == "2")
        assert held.decision == "held_for_review" and "invalid extraction" in held.reason
        assert held.event.employee is None and not held.submission_id


def run_with_snapshot(tmp_path, damage_snapshot):
    import json
    snap = tmp_path / "snap"
    shutil.copytree(SNAP, snap)
    f = snap / "api_snapshot.json"
    j = json.loads(f.read_text(encoding="utf-8"))
    damage_snapshot(j)
    f.write_text(json.dumps(j), encoding="utf-8")
    s = Settings(data_dir=DATA, output_dir=tmp_path / "out", period="2026-10", payroll_mode="dry-run")
    return process(s, ApiSnapshot.load(snap), FixtureReader(), FakePayroll([]))


@needs_sample
@pytest.mark.parametrize("report", ["AR_OPEN", "GL_LABOR", "INV_REG"])
def test_a_finance_report_the_api_did_not_return_is_reported_and_the_run_finishes(tmp_path, report):
    def drop(j):
        for k in [k for k in j["reports"] if k.startswith(report)]:
            j["reports"].pop(k)
    res = run_with_snapshot(tmp_path, drop)
    assert report in issues(res)


def corrupt(rel):
    return lambda d: (d / rel).write_bytes(b"not a pdf at all")


def restyle_call_log_headers(d):
    import openpyxl
    p = next((d / "callouts").glob("*.xlsx"))
    wb = openpyxl.load_workbook(p)
    for c in wb.worksheets[0][1]:
        if c.value:
            c.value = str(c.value).upper().replace(" ", "_")
    wb.save(p)


def edit(rel, fn):
    def damage(d):
        p = d / rel
        p.write_text(fn(p.read_text(encoding="utf-8-sig")), encoding="utf-8")
    return damage


@needs_sample
@pytest.mark.parametrize("damage, says", [
    (corrupt("contracts/MSA_Halcyon_Properties.pdf"), "PDF could not be opened"),
    (corrupt("contracts/CBA_Appendix_Wage_Schedule.pdf"), "wage schedule"),
])
def test_a_corrupt_pdf_is_reported_and_the_run_finishes(tmp_path, damage, says):
    assert says.lower() in issues(run(tmp_path, damage)).lower()


@needs_sample
@pytest.mark.parametrize("damage", [
    restyle_call_log_headers,
    edit("hr/hr_roster.csv", lambda t: t.replace(",", ";")),
])
def test_restyled_headers_and_separators_read_the_same(tmp_path, damage):
    assert len(run(tmp_path, damage).submissions) == 52


@needs_sample
@pytest.mark.parametrize("damage, says", [
    (edit("hr/hr_roster.csv", lambda t: t.replace("hire_date", "date_of_hire")), "hire_date"),
    (edit("time_attendance/ta_punches_2026-10-01_to_2026-10-18.csv", lambda t: t.replace("punch_type", "direction")), "punch_type"),
])
def test_a_missing_required_column_is_reported_and_the_run_finishes(tmp_path, damage, says):
    assert says in issues(run(tmp_path, damage))


def rename_budget_header(d):
    import openpyxl
    p = next((d / "labor_budget").glob("*.xlsx"))
    wb = openpyxl.load_workbook(p)
    for row in wb.worksheets[0].iter_rows():
        for c in row:
            if c.value == "Building":
                c.value = "Site"
    wb.save(p)


@needs_sample
def test_a_labor_budget_without_its_header_is_reported_and_the_run_finishes(tmp_path):
    assert "labor budget" in issues(run(tmp_path, rename_budget_header))


@needs_sample
def test_a_roster_without_a_sick_balance_holds_sick_absences_instead_of_coding_them_unpaid(tmp_path):
    import re
    res = run(tmp_path, edit("hr/hr_roster.csv",
                             lambda t: re.sub(r",sick_days_remaining_\w+", "", t.split("\n", 1)[0]) + "\n" +
                             "\n".join(",".join(l.split(",")[:14] + l.split(",")[15:]) for l in t.split("\n", 1)[1].splitlines())))
    sick = [x for x in res.submissions if x.event.kind == "SICK"]
    assert any(x.event.held and x.event.coded and x.event.coded.code is None for x in sick)
    assert all(x.event.held or x.event.coded.code == "LTN" or
               x.event.coded.rule.startswith(("14.10:", "14.3: under 90")) for x in sick)
    assert "sick_days_remaining" in issues(res)


def _postings(fn):
    def damage(j):
        for p in j["postings"]:
            fn(p)
    return damage


@needs_sample
def test_a_posting_the_api_returns_twice_is_covered_and_billed_once(tmp_path):
    import copy
    base = run_with_snapshot(tmp_path / "a", lambda j: None)
    doubled = run_with_snapshot(tmp_path / "b", lambda j: j.__setitem__("postings", j["postings"] + copy.deepcopy(j["postings"])))
    assert len(doubled.coverage) == len(base.coverage) == 63
    assert sum(c.billable or 0 for c in doubled.coverage) == sum(c.billable or 0 for c in base.coverage)


@needs_sample
@pytest.mark.parametrize("damage", [
    _postings(lambda p: p.__setitem__("shift", {"D": "day", "N": "Night"}[p["shift"]])),
    _postings(lambda p: p.__setitem__("shift_date", p["shift_date"] + "T00:00:00Z")),
])
def test_posting_fields_written_differently_read_the_same(tmp_path, damage):
    res = run_with_snapshot(tmp_path, damage)
    assert (len(res.submissions), len(res.coverage)) == (52, 63)


@needs_sample
def test_payroll_codes_in_another_case_are_still_accepted(tmp_path):
    res = run_with_snapshot(tmp_path, lambda j: [c.__setitem__("code", c["code"].lower()) for c in j["payroll_codes"]])
    assert "not accepted by payroll" not in issues(res)


@needs_sample
def test_a_dispatch_site_time_zone_that_is_not_a_zone_name_is_reported_and_the_run_finishes(tmp_path):
    res = run_with_snapshot(tmp_path, lambda j: [s.__setitem__("timezone", "Eastern") for s in j["dispatch_sites"]])
    assert "Eastern" in issues(res) and len(res.submissions) == 52
