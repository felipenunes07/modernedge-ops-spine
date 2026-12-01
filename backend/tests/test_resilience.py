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
