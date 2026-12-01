"""Phase 2: run the pipeline through the production reader, answering each request with the blind reader's JSON,
and compare every absence decision with the golden run (hand-written extractions)."""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, ".")
from app.config import Settings  # noqa: E402
from app.extraction import LlmReader  # noqa: E402
from app.llm import Llm  # noqa: E402
from app.pipeline import ApiSnapshot, process  # noqa: E402
from tests.fakes import FakePayroll  # noqa: E402
from tests.golden.extractions import FixtureReader  # noqa: E402
from tests.test_golden import DATA, SNAP  # noqa: E402

B = Path(sys.argv[1])
missing = []


class Answers:
    def create(self, **req):
        k = hashlib.sha1(json.dumps([req["system"], req["messages"]], sort_keys=True, default=str).encode()).hexdigest()[:16]
        f = B / "ans" / f"{k}.json"
        if not f.exists():
            missing.append(k)
            import anthropic, httpx
            raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=f.read_text(encoding="utf-8"))])


def run(reader, out):
    s = Settings(data_dir=DATA, output_dir=out, period="2026-10", payroll_mode="dry-run", anthropic_api_key="x")
    return process(s, ApiSnapshot.load(SNAP), reader, FakePayroll([]))


s0 = Settings(data_dir=DATA, output_dir=B / "_o1", period="2026-10", anthropic_api_key="x")
llm = Llm(s0)
llm.cache_dir = B / "_replay_cache"
llm.cache_dir.mkdir(exist_ok=True)
for f in llm.cache_dir.glob("*"):
    f.unlink()
llm.client = SimpleNamespace(beta=SimpleNamespace(messages=Answers()))
blind = run(LlmReader(llm), B / "_o1")
gold = run(FixtureReader(), B / "_o2")


def table(r):
    out = {}
    for x in r.submissions:
        ev = x.event
        k = (ev.message.source, ev.message.ref, str(ev.date))
        out[k] = (ev.employee.id if ev.employee else None, ev.coded.code if ev.coded else None, x.decision,
                  "; ".join(ev.hold_reasons)[:90])
    return out


b, g = table(blind), table(gold)
same = [k for k in g if k in b and b[k][:3] == g[k][:3]]
print(f"missing answers: {len(missing)}")
print(f"golden absences: {len(g)}  blind absences: {len(b)}  identical (employee, code, decision): {len(same)}")
for k in sorted(set(g) | set(b)):
    if k in g and k in b and b[k][:3] == g[k][:3]:
        continue
    print("DIFF", k, "\n   golden:", g.get(k), "\n   blind: ", b.get(k))
kg = {n: v.row() for n, v in gold.kpis.items()}
kb = {n: v.row() for n, v in blind.kpis.items()}
print("KPIs identical:", kg == kb)
for n in kg:
    if kg[n] != kb.get(n):
        print("KPI DIFF", n, {c: (kg[n][c], kb.get(n, {}).get(c)) for c in kg[n] if kg[n][c] != kb.get(n, {}).get(c)})
