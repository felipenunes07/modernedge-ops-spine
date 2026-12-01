"""An independent reading of every real message, made blind.

tests/blind_read/ holds 75 answers written by a separate Claude Opus 5.5 agent that saw only what the production
reader sends the API for each request (system prompt, message or scanned form, JSON schema) and never saw the golden
extractions. Run through the production reader and the whole pipeline, those answers must give the same 52 absence
decisions and the same KPIs as the hand-written golden run. The answers are keyed by a hash of the request, so a change
to a prompt makes this test skip until they are regenerated (scripts in docs/decisions.md, "Model reading").
"""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.extraction import LlmReader
from app.llm import Llm
from app.pipeline import ApiSnapshot, process
from tests.fakes import FakePayroll
from tests.golden.extractions import FixtureReader
from tests.test_golden import DATA, SNAP

ANSWERS = Path(__file__).parent / "blind_read"
needs_sample = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()), reason="no sample")


class BlindAnswers:
    def __init__(self):
        self.missing = []

    def create(self, **req):
        k = hashlib.sha1(json.dumps([req["system"], req["messages"]], sort_keys=True, default=str).encode()).hexdigest()[:16]
        f = ANSWERS / f"{k}.json"
        if not f.exists():
            self.missing.append(k)
            import anthropic
            import httpx
            raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=f.read_text(encoding="utf-8"))])


def decisions(r):
    return sorted((x.event.message.source, x.event.message.ref, str(x.event.date),
                   x.event.employee.id if x.event.employee else None,
                   x.event.coded.code if x.event.coded else None, x.decision) for x in r.submissions)


@needs_sample
def test_a_blind_independent_reading_of_every_message_gives_the_golden_decisions(tmp_path):
    s = Settings(data_dir=DATA, output_dir=tmp_path / "blind", period="2026-10", payroll_mode="dry-run", anthropic_api_key="x")
    llm = Llm(s)
    llm.cache_dir = tmp_path / "cache"
    llm.cache_dir.mkdir()
    answers = BlindAnswers()
    llm.client = SimpleNamespace(beta=SimpleNamespace(messages=answers))
    blind = process(s, ApiSnapshot.load(SNAP), LlmReader(llm), FakePayroll([]))
    if answers.missing:
        pytest.skip(f"{len(answers.missing)} requests changed since the blind answers were written; regenerate them")
    gold = process(Settings(data_dir=DATA, output_dir=tmp_path / "gold", period="2026-10", payroll_mode="dry-run"),
                   ApiSnapshot.load(SNAP), FixtureReader(), FakePayroll([]))
    assert decisions(blind) == decisions(gold) and len(decisions(gold)) == 52
    assert {n: k.row() for n, k in blind.kpis.items()} == {n: k.row() for n, k in gold.kpis.items()}
