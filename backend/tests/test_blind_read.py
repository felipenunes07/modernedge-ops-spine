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
REWRITTEN = Path(__file__).parent / "blind_read_rewritten"
TIME_WORDS = Path(__file__).parent / "blind_read_time"
needs_sample = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()), reason="no sample")


class BlindAnswers:
    def __init__(self, folder=ANSWERS):
        self.folder = folder
        self.missing = []

    def create(self, **req):
        k = hashlib.sha1(json.dumps([req["system"], req["messages"]], sort_keys=True, default=str).encode()).hexdigest()[:16]
        f = self.folder / f"{k}.json"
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


def rewritten_data(tmp_path, folder=REWRITTEN) -> Path:
    """The sample with every message replaced by the same facts reworded (slang, typos, Serbian, Polish, Spanish,
    Portuguese, Albanian), written by a separate agent; same rows and chat lines."""
    import re
    import shutil

    import openpyxl
    new = json.loads((folder / "_rewritten_messages.json.txt").read_text(encoding="utf-8"))
    out = tmp_path / "data"
    shutil.copytree(DATA, out)
    xlsx = next((out / "callouts").glob("*.xlsx"))
    wb = openpyxl.load_workbook(xlsx)
    ws = wb.worksheets[0]
    col = [str(c.value).strip() if c.value is not None else "" for c in ws[1]].index("Message") + 1
    for k, v in new.items():
        if k.startswith("log:"):
            ws.cell(row=int(k.split(":")[1]), column=col, value=v)
    wb.save(xlsx)
    chat = next((out / "callouts").glob("*.txt"))
    lines = chat.read_text(encoding="utf-8-sig").splitlines()
    for k, v in new.items():
        if k.startswith("chat:"):
            i = int(k.split(":")[1]) - 1
            lines[i] = re.match(r"^(.*?\]\s*[^:]+?: |.*? - [^:]+?: )", lines[i]).group(1) + v
    chat.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


@needs_sample
@pytest.mark.parametrize("which", ["as written", "reworded", "time words"])
def test_a_blind_independent_reading_of_every_message_gives_the_golden_decisions(tmp_path, which):
    folder = {"as written": ANSWERS, "reworded": REWRITTEN, "time words": TIME_WORDS}[which]
    data = DATA if which == "as written" else rewritten_data(tmp_path, folder)
    s = Settings(data_dir=data, output_dir=tmp_path / "blind", period="2026-10", payroll_mode="dry-run", anthropic_api_key="x")
    llm = Llm(s)
    llm.cache_dir = tmp_path / "cache"
    llm.cache_dir.mkdir()
    answers = BlindAnswers(folder)
    llm.client = SimpleNamespace(beta=SimpleNamespace(messages=answers))
    blind = process(s, ApiSnapshot.load(SNAP), LlmReader(llm), FakePayroll([]))
    if answers.missing:
        pytest.skip(f"{len(answers.missing)} requests changed since the blind answers were written; regenerate them")
    gold = process(Settings(data_dir=DATA, output_dir=tmp_path / "gold", period="2026-10", payroll_mode="dry-run"),
                   ApiSnapshot.load(SNAP), FixtureReader(), FakePayroll([]))
    assert decisions(blind) == decisions(gold) and len(decisions(gold)) == 52
    assert {n: k.row() for n, k in blind.kpis.items()} == {n: k.row() for n, k in gold.kpis.items()}
