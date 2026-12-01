"""Run the pipeline on a generated world and compare it with the golden run renamed the same way.
python run.py WORLD_DIR   (from backend/, after gen.py)."""
import importlib.util
import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")
from app.config import Settings  # noqa: E402
from app.pipeline import ApiSnapshot, process  # noqa: E402
from tests.fakes import FakePayroll  # noqa: E402
from tests.golden.extractions import FixtureReader  # noqa: E402
from tests.test_golden import DATA, SNAP  # noqa: E402

W = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("gen_maps", Path(__file__).with_name("tmap.py"))
tm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tm)
T = tm.make_T(json.loads((W / "maps.json").read_text(encoding="utf-8")))
YEARS = json.loads((W / "maps.json").read_text(encoding="utf-8"))["years"]
PERIOD = f"{2026 + YEARS}-10"


class NewWorldReader(FixtureReader):
    """What a correct reader would extract from the renamed messages and forms."""

    def callout(self, msg):
        orig = msg.ref if msg.source == "reception_log" else re.sub(r"^\d{4}", lambda m: str(int(m.group(0)) - YEARS), msg.ref)
        table = __import__("tests.golden.extractions", fromlist=["x"])
        x = (table.RECEPTION if msg.source == "reception_log" else table.CHAT).get(orig)
        if x is None:
            return super().callout(msg)
        return x.model_copy(update={
            "absent_worker_name": T(x.absent_worker_name), "building_text": T(x.building_text),
            "days": [d.model_copy(update={"date": T(d.date)}) for d in x.days]})

    def paf(self, path):
        x = super().paf(path)
        return x.model_copy(update={k: T(getattr(x, k)) for k in
                                    ("employee_id", "employee_name", "effective_date", "from_location", "to_location", "location")})


def decisions(r, f=lambda v: v):
    return sorted((f(x.event.message.source), f(x.event.message.ref), f(str(x.event.date)),
                   f(x.event.employee.id if x.event.employee else None),
                   x.event.coded.code if x.event.coded else None, x.decision) for x in r.submissions)


def kpis(r, f=lambda v: v):
    return {f(n): {c: f(v) if isinstance(v, str) else v for c, v in k.row().items()} for n, k in r.kpis.items()}


def issues(r, f=lambda v: v):
    def ref(x):  # payroll refs are integer employee ids, renamed by +60000 like the snapshot
        if f is not T or x.source != "payroll/employees" or not str(x.record_ref).isdigit():
            return f(str(x.record_ref))
        return str(int(x.record_ref) + (60000 if YEARS else 0))
    return sorted((f(x.source), ref(x), f(x.issue), f(x.action_taken)) for x in r.exceptions.rows)


tmp = Path(tempfile.mkdtemp())
gold = process(Settings(data_dir=DATA, output_dir=tmp / "g", period="2026-10", payroll_mode="dry-run"),
               ApiSnapshot.load(SNAP), FixtureReader(), FakePayroll([]))
new = process(Settings(data_dir=W / "data", output_dir=tmp / "n", period=PERIOD, payroll_mode="dry-run"),
              ApiSnapshot.load(W / "snap"), NewWorldReader(), FakePayroll([]))

def notes(result, transform=lambda value: value):
    return {transform(path.name): transform(path.read_text(encoding="utf-8"))
            for path in (result.settings.output_dir / "backup_notes").glob("*.txt")}

ok = True
for name, a, b in (("decisions", decisions(gold, T), decisions(new)), ("kpis", kpis(gold, T), kpis(new)),
                   ("exceptions", issues(gold, T), issues(new)), ("AR aging", gold.ar_totals, new.ar_totals),
                   ("backup notes", notes(gold, T), notes(new))):
    same = a == b
    ok &= same
    print(f"{name:11s} golden {len(a):3d}  new {len(b):3d}  identical: {same}")
    if not same:
        if isinstance(a, dict):
            for k in sorted(set(a) | set(b)):
                if a.get(k) != b.get(k):
                    print("   KPI", k, "\n     want", a.get(k), "\n     got ", b.get(k))
        else:
            for x in sorted(set(a) - set(b))[:25]:
                print("   only golden:", x)
            for x in sorted(set(b) - set(a))[:25]:
                print("   only new:   ", x)
print("written golden", sum(s.decision == "written" for s in gold.submissions),
      "new", sum(s.decision == "written" for s in new.submissions))
print("RESULT:", "IDENTICAL" if ok else "DIFFERENT")
