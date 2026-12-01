"""End-to-end check of the decision path against expectations derived by hand from the sample sources.

Runs process() on the real sample files and the API snapshot of a previous run, with the
hand-written extractions in golden/extractions.py instead of the model, and a fake payroll.
Skipped when the (confidential, git-ignored) sample data is not present.
"""

import csv
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import Settings
from app.pipeline import ApiSnapshot, process
from tests.fakes import FakePayroll
from tests.golden.extractions import FixtureReader

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
SNAP = ROOT / "backend" / ".cache" / "raw"
GOLDEN = Path(__file__).parent / "golden"

pytestmark = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()),
                                reason="sample data or API snapshot not present")


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    out = tmp_path_factory.mktemp("out")
    s = Settings(data_dir=DATA, output_dir=out, period="2026-10", payroll_mode="live")
    fake = FakePayroll([])
    res = process(s, ApiSnapshot.load(SNAP), FixtureReader(), fake)
    res.fake = fake
    return res


def expected():
    with (GOLDEN / "expected_absences.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_every_expected_absence_is_decided_as_derived_by_hand(result):
    got = {(s.event.message.source, s.event.message.ref, s.event.date.isoformat() if s.event.date else ""): s
           for s in result.submissions}
    mismatches = []
    for e in expected():
        s = got.get((e["source"], e["source_ref"], e["date"]))
        if s is None:
            mismatches.append(f"missing {e['source']} {e['source_ref']} {e['date']}")
            continue
        actual = (s.event.employee.id if s.event.employee else None, s.event.coded.code if s.event.coded else None,
                  s.decision)
        if actual != (e["hr_id"], e["code"], e["decision"]):
            mismatches.append(f"{e['source']} {e['source_ref']} {e['date']}: expected {e['hr_id']} {e['code']} "
                              f"{e['decision']}, got {actual} ({s.reason})")
    assert mismatches == []


def test_no_absence_is_decided_that_was_not_expected(result):
    keys = {(e["source"], e["source_ref"], e["date"]) for e in expected()}
    extra = [(s.event.message.source, s.event.message.ref, str(s.event.date), s.reason) for s in result.submissions
             if (s.event.message.source, s.event.message.ref, s.event.date.isoformat() if s.event.date else "") not in keys]
    assert extra == []


def test_payroll_holds_exactly_one_submission_per_written_absence(result):
    written = [s for s in result.submissions if s.decision == "written"]
    live = result.fake.live()
    assert len(written) == 50
    assert len(live) == 50
    assert {(x["employee_id"], x["date"]) for x in live} == {(s.event.employee.payroll_id, s.event.date.isoformat())
                                                             for s in written}
    assert {s.final_status for s in written} == {"POSTED"}


KPI_EXPECTED = {
    # building: contracted, active, scheduled, callouts, fill rate, OT hours, OT dollars, unbilled count, unbilled $
    "Bramwell Annex": (6, 6, 132, 10, "0.7000", "8.00", "304.20", 0, "0.00"),
    "Bramwell House": (7, 8, 159, 9, "0.5556", "0.00", "0.00", 0, "0.00"),
    "Corlett Building": (11, 10, 220, 12, "0.9167", "48.00", "1937.40", 2, "858.66"),
    "Halcyon Tower": (11, 10, 227, 10, "0.9000", "24.00", "951.00", 0, "0.00"),
    "Meridian One": (12, 12, 252, 8, "1.0000", "24.00", "912.60", 2, "520.65"),
    "Meridian Plaza": (8, 7, 166, 3, "0.9231", "0.00", "0.00", 0, "0.00"),
}


def test_kpis_match_hand_counts(result):
    for name, exp in KPI_EXPECTED.items():
        row = result.kpis[name].row()
        got = (row["contracted_headcount"], row["active_headcount"], row["scheduled_shifts"], row["callout_shifts"],
               row["fill_rate"], row["overtime_hours"], row["overtime_dollars"], row["unbilled_coverage_count"],
               row["unbilled_coverage_dollars"])
        assert got == exp, name


def test_revenue_and_labor_tie_to_the_reports(result):
    assert sum(k.revenue for k in result.kpis.values()) == Decimal("287300.15") + Decimal("67035.88")
    assert sum(k.labor_cost for k in result.kpis.values()) == Decimal("258477.22") + Decimal("60722.85")
    assert result.kpis["Halcyon Tower"].revenue == Decimal("72812.80")
    assert result.kpis["Corlett Building"].labor_cost == Decimal("60722.85")


def test_ar_aging_buckets(result):
    got = {b: f"{v:.2f}" for b, v in result.ar_totals.items()}
    assert got == {"current": "354779.14", "1_30": "114659.92", "31_60": "87156.18", "61_90": "0.00",
                   "over_90": "12048.49"}


def test_backup_notes_follow_the_client_template_and_never_name_the_absent(result):
    notes = {c.id: c for c in result.coverage if c.filled and c.billable is not None}
    out = result.settings.output_dir / "backup_notes"
    files = {p.stem: p.read_text(encoding="utf-8") for p in out.glob("*.txt")}
    assert set(files) == set(notes)
    for pid, text in files.items():
        c = notes[pid]
        if c.absent:
            assert c.absent.hr.last_name.title() not in text, pid
        for word in ("sick", "clinic", "jury", "vacation", "bereave", "personal"):
            assert word not in text.lower(), (pid, word)
        if c.building == "Corlett Building":
            assert "Replacement:" not in text and "Coverage:          Replacement provided" in text
        else:
            assert "Replacement:" in text and "On site:" in text
    assert "Billable amount:   $461.78" in files["P-1002-001"]
    assert "Replacement:       Jose Hernandez" in files["P-1002-001"]
    assert "Billable amount:   $299.82" in files["P-1029-058"]


def test_a_dataset_with_different_location_codes_gives_the_same_kpis(tmp_path, result):
    """The unseen dataset may not use BLD-nn codes. Rename every code and expect identical figures."""
    import re
    import shutil

    from tests.golden import extractions

    data = tmp_path / "data"
    shutil.copytree(DATA, data)
    roster = data / "hr" / "hr_roster.csv"
    roster.write_text(re.sub(r"BLD-0(\d)", r"LOC 1\1", roster.read_text(encoding="utf-8")), encoding="utf-8")

    class RenamedReader(FixtureReader):
        def paf(self, path):
            p = extractions.PAFS[path.name].model_copy()
            for f in ("from_location", "to_location", "location"):
                if getattr(p, f):
                    setattr(p, f, re.sub(r"BLD-0(\d)", r"LOC 1\1", getattr(p, f)))
            return p

    s = Settings(data_dir=data, output_dir=tmp_path / "out", period="2026-10", payroll_mode="dry-run")
    variant = process(s, ApiSnapshot.load(SNAP), RenamedReader(), FakePayroll([]))
    assert {n: k.row() for n, k in variant.kpis.items()} == {n: k.row() for n, k in result.kpis.items()}
