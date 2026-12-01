"""Fill the production LLM cache with what a correct reader answers for every request of a generated world, so the
production command (`python -m app run`) can run it end to end with no API key. A cache miss later means the
cache key is not stable across runs. python prefill.py WORLD_DIR CACHE_DIR   (from backend/)."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, ".")
sys.path.insert(0, str(Path(__file__).parent))
sys.argv = [sys.argv[0], sys.argv[1], *sys.argv[2:]]

from app.config import Settings  # noqa: E402
from app.extraction import AmendmentChange, AmendmentExtraction, LlmReader  # noqa: E402
from app.llm import Llm  # noqa: E402
from app.pipeline import ApiSnapshot, process  # noqa: E402
from tests.fakes import FakePayroll  # noqa: E402

W, CACHE = Path(sys.argv[1]), Path(sys.argv[2])
import run as oracle_mod  # noqa: E402  (run.py builds the oracle reader; importing it runs its comparison too)

oracle = oracle_mod.NewWorldReader()
T, YEARS = oracle_mod.T, oracle_mod.YEARS


class Prefill(LlmReader):
    def _answer(self, x):
        self.llm.answer = x.model_dump_json()

    def callout(self, m):
        self._answer(oracle.callout(m))
        return super().callout(m)

    def paf(self, path):
        self._answer(oracle.paf(path))
        return super().paf(path)

    def amendment(self, path, text):
        self._answer(AmendmentExtraction(changes=[AmendmentChange(
            building=T("Corlett Building"), field="NIGHT_POSTS", old_value="7", new_value="8",
            effective_date=f"{2026 + YEARS}-09-01", clause=T("Effective September 1, 2026, the number of night posts at "
                                                              "Corlett Building stated in Schedule B is increased from 7 to 8"))]))
        return super().amendment(path, text)


s = Settings(data_dir=W / "data", output_dir=CACHE.parent / "_prefill_out", period=oracle_mod.PERIOD,
             payroll_mode="dry-run", anthropic_api_key="prefill")
llm = Llm(s)
llm.cache_dir = CACHE
CACHE.mkdir(parents=True, exist_ok=True)
llm._create = lambda schema, system, content: SimpleNamespace(
    stop_reason="end_turn", content=[SimpleNamespace(type="text", text=llm.answer)])
process(s, ApiSnapshot.load(W / "snap"), Prefill(llm), FakePayroll([]))
print("prefilled", len(list(CACHE.glob("*.json"))), "answers into", CACHE)
