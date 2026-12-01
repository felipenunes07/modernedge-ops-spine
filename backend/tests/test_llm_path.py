"""The production model path (LlmReader -> Llm -> SDK) with a fake client in place of the API.

What this proves: the request is well formed (model, strict schema, refusal fallback, PDFs as documents),
answers are validated, cached and retried, failures hold records instead of crashing, and the whole
pipeline produces the golden decisions when the model answers as a correct reader would.
What it cannot prove: how well the real model reads the real messages (that needs an API key).
"""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx
import pytest

from app.config import Settings
from app.extraction import (AgreementExtraction, AmendmentExtraction, CalloutExtraction, LlmReader, PafExtraction)
from app.llm import Llm, LlmUnavailable, strict_schema


class FakeMessages:
    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = []

    def create(self, **kw):
        self.requests.append(kw)
        a = self.answers.pop(0) if self.answers else None
        if isinstance(a, Exception):
            raise a
        if callable(a):
            a = a(kw)
        if a == "REFUSAL":
            return SimpleNamespace(stop_reason="refusal", content=[])
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=a)])


def llm_with(tmp_path, answers) -> tuple[Llm, FakeMessages]:
    s = Settings(output_dir=tmp_path, anthropic_api_key="test-key")
    llm = Llm(s)
    llm.cache_dir = tmp_path / "cache"
    llm.cache_dir.mkdir()
    fake = FakeMessages(answers)
    llm.client = SimpleNamespace(beta=SimpleNamespace(messages=fake))
    return llm, fake


def walk(node, path="$"):
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from walk(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from walk(v, f"{path}[{i}]")


@pytest.mark.parametrize("model", [CalloutExtraction, PafExtraction, AmendmentExtraction, AgreementExtraction])
def test_every_extraction_schema_is_strict(model):
    schema = strict_schema(model)
    for path, node in walk(schema):
        if node.get("type") == "object" and "properties" in node:
            assert node["additionalProperties"] is False, path
            assert sorted(node["required"]) == sorted(node["properties"]), path
        assert "default" not in node, path


CALLOUT = CalloutExtraction(
    is_absence_report=True, not_absence_reason=None, is_repeat_of_earlier_report=False, absent_worker_name="Ilir Shala",
    absence_type="SICK", building_text="Corlett", shift="NIGHT",
    days=[{"kind": "TODAY", "weekday": None, "date": None, "words": "tonight"}], stated_contact_time=None,
    stated_contact_day=None, english_summary="sick tonight", confidence=0.95)


def message():
    from datetime import datetime

    from app.callouts import Message
    return Message("reception_log", "41", "Phone", datetime(2026, 10, 26, 11, 4), datetime(2026, 10, 26, 11, 4),
                   "call logged", "Ilir Shala", "Calling out sick for tonight, Corlett night shift")


def test_the_request_is_what_the_api_expects(tmp_path):
    llm, fake = llm_with(tmp_path, [CALLOUT.model_dump_json()])
    out = LlmReader(llm).callout(message())
    assert out.absent_worker_name == "Ilir Shala"
    req = fake.requests[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["output_config"]["format"]["type"] == "json_schema"
    assert req["output_config"]["format"]["schema"] == strict_schema(CalloutExtraction)
    assert req["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in req["betas"]
    text = req["messages"][0]["content"][0]["text"]
    assert "Mon 2026-10-26 11:04" in text and "Calling out sick for tonight" in text and "Ilir Shala" in text
    assert "temperature" not in req and "thinking" not in req  # both rejected by this model with explicit values


def test_answers_are_cached_so_a_rerun_makes_no_calls(tmp_path):
    llm, fake = llm_with(tmp_path, [CALLOUT.model_dump_json()])
    LlmReader(llm).callout(message())
    LlmReader(llm).callout(message())
    assert len(fake.requests) == 1


def test_an_answer_that_fails_validation_is_asked_again(tmp_path):
    bad = json.dumps({**json.loads(CALLOUT.model_dump_json()), "absence_type": "HOLIDAY"})
    llm, fake = llm_with(tmp_path, [bad, CALLOUT.model_dump_json()])
    assert LlmReader(llm).callout(message()).absence_type == "SICK"
    assert len(fake.requests) == 2


def test_three_invalid_answers_hold_the_record(tmp_path):
    llm, _ = llm_with(tmp_path, ["{}", "{}", "{}"])
    with pytest.raises(LlmUnavailable, match="validation"):
        LlmReader(llm).callout(message())


def test_a_refusal_or_an_api_error_holds_the_record_instead_of_crashing(tmp_path):
    llm, _ = llm_with(tmp_path, ["REFUSAL"])
    with pytest.raises(LlmUnavailable, match="declined"):
        LlmReader(llm).callout(message())
    err = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    llm, _ = llm_with(tmp_path / "b", [err]) if (tmp_path / "b").mkdir() is None else (None, None)
    with pytest.raises(LlmUnavailable, match="model API error"):
        LlmReader(llm).callout(message())


def test_no_key_means_every_record_is_held_with_a_reason(tmp_path):
    s = Settings(output_dir=tmp_path, anthropic_api_key="")
    llm = Llm(s)
    llm.cache_dir = tmp_path / "c"
    llm.cache_dir.mkdir()
    with pytest.raises(LlmUnavailable, match="ANTHROPIC_API_KEY"):
        LlmReader(llm).callout(message())


def test_a_scanned_form_is_sent_as_a_pdf_document(tmp_path):
    pdf = tmp_path / "PAF_scan_1.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    paf = {"action": "TRANSFER", "employee_name": "A B", "employee_id": "E1", "job_class": "Cleaner", "union_member": True,
           "effective_date": "2026-10-19", "from_location": None, "to_location": None, "location": None,
           "other_fields": [], "remarks": None, "approvals": [], "legibility": 0.9}
    llm, fake = llm_with(tmp_path, [json.dumps(paf)])
    LlmReader(llm).paf(pdf)
    doc = fake.requests[0]["messages"][0]["content"][0]
    assert doc["type"] == "document" and doc["source"]["media_type"] == "application/pdf"


# ---------------------------------------------------------------- the whole pipeline through the production reader

from tests.test_golden import DATA, SNAP  # noqa: E402

needs_sample = pytest.mark.skipif(not (DATA.exists() and (SNAP / "api_snapshot.json").exists()), reason="no sample")


@needs_sample
def test_the_pipeline_through_the_production_reader_reproduces_the_golden_decisions(tmp_path):
    """The fake model answers each request with the hand-written extraction for that message (found by caller,
    time and text in the prompt: two log rows share the same text, the scanned form's bytes, or 'no change' for amendments): if the request
    plumbing, caching or parsing were wrong anywhere, the decisions would differ from the golden run."""
    from app.callouts import build_messages
    from app.pipeline import ApiSnapshot, process
    from app.sources import read_callout_log, read_chat
    from tests.fakes import FakePayroll
    from tests.golden.extractions import CHAT, PAFS, RECEPTION, FixtureReader, other

    by_text = {}
    for m in build_messages(read_callout_log(DATA), read_chat(DATA)):
        table = RECEPTION if m.source == "reception_log" else CHAT
        by_text[(m.caller, f"{m.posted_at:%a %Y-%m-%d %H:%M}", m.text)] = table.get(m.ref) or other("chatter")
    pafs_by_size = {(DATA / "hr" / "personnel_action_forms" / n).stat().st_size: v for n, v in PAFS.items()}

    def answer(req):
        block = req["messages"][0]["content"][0]
        if block["type"] == "document":
            import base64
            return pafs_by_size[len(base64.b64decode(block["source"]["data"]))].model_dump_json()
        text = block["text"]
        if "AMENDMENT" in text.upper()[:400]:
            return AmendmentExtraction(changes=[]).model_dump_json()
        fields = dict(line.split(": ", 1) for line in text.splitlines() if ": " in line)
        return by_text[(fields["Caller / author"], fields["Message received/posted"], text.split("Message: ", 1)[1])].model_dump_json()

    llm, fake = llm_with(tmp_path, [answer] * 200)
    s = Settings(data_dir=DATA, output_dir=tmp_path / "out", period="2026-10", payroll_mode="dry-run")
    via_model = process(s, ApiSnapshot.load(SNAP), LlmReader(llm), FakePayroll([]))
    s2 = Settings(data_dir=DATA, output_dir=tmp_path / "out2", period="2026-10", payroll_mode="dry-run")
    via_fixture = process(s2, ApiSnapshot.load(SNAP), FixtureReader(), FakePayroll([]))

    def decisions(r):
        return sorted((x.event.message.source, x.event.message.ref, str(x.event.date),
                       x.event.employee.id if x.event.employee else None,
                       x.event.coded.code if x.event.coded else None, x.decision) for x in r.submissions)

    assert decisions(via_model) == decisions(via_fixture)
    assert {n: k.row() for n, k in via_model.kpis.items()} == {n: k.row() for n, k in via_fixture.kpis.items()}
    assert len(fake.requests) == 70 + 4 + 1  # every message, every scanned form, the one amendment
