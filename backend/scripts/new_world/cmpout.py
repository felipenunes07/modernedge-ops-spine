"""Compare the production command's output files on a generated world with the golden run's, renamed.
python cmpout.py WORLD_DIR E2E_OUTPUT_DIR   (from backend/)."""
import csv
import io
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, str(Path(__file__).parent))
W, OUT = Path(sys.argv[1]), Path(sys.argv[2])
from tmap import make_T  # noqa: E402

from app.config import Settings  # noqa: E402
from app.pipeline import ApiSnapshot, process  # noqa: E402
from tests.fakes import FakePayroll  # noqa: E402
from tests.golden.extractions import FixtureReader  # noqa: E402
from tests.test_golden import DATA, SNAP  # noqa: E402

maps = json.loads((W / "maps.json").read_text(encoding="utf-8"))
T = make_T(maps)
G = Path(tempfile.mkdtemp())
process(Settings(data_dir=DATA, output_dir=G, period="2026-10", payroll_mode="dry-run"), ApiSnapshot.load(SNAP),
        FixtureReader(), FakePayroll([]))


def rows(p: Path, f=lambda s: s):
    return Counter(tuple(f(c) for c in r) for r in csv.reader(io.StringIO(p.read_text(encoding="utf-8"))))


ok = True
for name in ("kpis_by_building.csv", "ar_aging.csv", "exceptions.csv"):
    want, got = rows(G / name, T), rows(OUT / name)
    print(f"{name:22s} golden {sum(want.values()):3d} rows  new {sum(got.values()):3d}  identical: {want == got}")
    if want != got:
        ok = False
        for r in (want - got):
            print("   only golden:", r)
        for r in (got - want):
            print("   only new:   ", r)
notes_g = sorted(T(p.name) for p in (G / "backup_notes").glob("*"))
notes_n = sorted(p.name for p in (OUT / "backup_notes").glob("*"))
print("backup notes", len(notes_g), len(notes_n), "same names:", notes_g == notes_n)
expected_notes = {T(p.name): T(p.read_text(encoding="utf-8")) for p in (G / "backup_notes").glob("*")}
diff = [n for n in notes_n if (OUT / "backup_notes" / n).read_text(encoding="utf-8") != expected_notes.get(n)]
ok = ok and notes_g == notes_n and not diff
print("backup notes with different text:", diff[:5])
sub = list(csv.DictReader(io.StringIO((OUT / "payroll_submissions.csv").read_text(encoding="utf-8"))))
print("payroll_submissions.csv rows:", len(sub), "decisions:", Counter(r.get("decision") for r in sub))

if not ok:
    raise SystemExit(1)
