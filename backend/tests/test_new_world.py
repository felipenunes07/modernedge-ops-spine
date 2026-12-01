"""Unseen data: the sample rebuilt as another world and run through the whole pipeline.

scripts/new_world/gen.py moves everything to 2037 (its calendar is identical to 2026: same weekdays, DST change and
holidays), renames every person, building, company and ID with same-length names (the GL report is fixed width),
renames files, writes the roster with ';' and day-first dates, reorders the punch columns, rewrites the contract
PDFs, and renames the API snapshot the same way. No business fact changes, so the right answer is the golden run
renamed: the same 52 decisions, KPIs and exception rows. The control world rewrites every file with no renaming,
which proves the rewriting itself (PDFs included) changes nothing.

scripts/new_world/fakeapis.py, prefill.py and cmpout.py run the same world through `python -m app run` over HTTP
(see docs/decisions.md, "Unseen data").
"""

import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_golden import DATA, SNAP

BACKEND = Path(__file__).parents[1]
SCRIPTS = BACKEND / "scripts" / "new_world"
needs_sample = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()), reason="no sample")


def build_and_compare(world: Path, *flags: str) -> str:
    subprocess.run([sys.executable, str(SCRIPTS / "gen.py"), str(world), *flags], cwd=BACKEND, check=True,
                   capture_output=True)
    out = subprocess.run([sys.executable, str(SCRIPTS / "run.py"), str(world)], cwd=BACKEND, check=True,
                         capture_output=True, text=True)
    return out.stdout


@needs_sample
@pytest.mark.parametrize("flags", [("--identity",), ()], ids=["control: files rewritten, nothing renamed",
                                                              "new world: 2037, new names, new formats"])
def test_a_renamed_world_gives_the_golden_answer_renamed(tmp_path, flags):
    report = build_and_compare(tmp_path / "world", *flags)
    assert "RESULT: IDENTICAL" in report, report
    assert "decisions   golden  52  new  52" in report
    assert "AR aging" in report and "backup notes" in report
