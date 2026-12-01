"""The real Anthropic SDK client, with only the network swapped for canned HTTP responses.

test_llm_path.py replaces the client object itself; here the production code talks to anthropic.Anthropic, so the
SDK builds the real HTTP request and decodes a real-shaped API response. This covers what a missing API key leaves
open: that the SDK accepts our arguments and sends a standard request with the json_schema format,
that the response decodes into our models, and that HTTP errors, overload retries, truncation and refusals hold
the record instead of crashing or writing a guess.
"""

import json

import anthropic
import httpx2 as httpx
import pytest

from app.config import Settings
from app.extraction import (AgreementExtraction, AmendmentExtraction, CalloutExtraction, PafExtraction,
                            read_callout)
from app.llm import Llm, LlmUnavailable, strict_schema

ANSWER = {
    "is_absence_report": True, "not_absence_reason": None, "is_repeat_of_earlier_report": False,
    "absent_worker_name": "Ana Lopez", "absence_type": "SICK", "building_text": "Corlett", "shift": "NIGHT",
    "days": [{"kind": "TODAY", "weekday": None, "date": None, "words": "tonight"}],
    "stated_contact_time": None, "stated_contact_day": None,
    "english_summary": "Ana is sick and will miss tonight's shift at Corlett", "confidence": 0.93,
}


def message(text: str | None, stop="end_turn", extra_blocks=()) -> dict:
    content = list(extra_blocks) + ([{"type": "text", "text": text}] if text is not None else [])
    return {"id": "msg_01", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": content, "stop_reason": stop, "stop_sequence": None,
            "usage": {"input_tokens": 812, "output_tokens": 140}}


class Wire:
    """An httpx transport that records each request and answers from a script."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body = self.script.pop(0)
        return httpx.Response(status, json=body, headers={"request-id": "req_test"})

    def body(self, i=0) -> dict:
        return json.loads(self.requests[i].content)


def llm_on(tmp_path, wire: Wire) -> Llm:
    s = Settings(data_dir=tmp_path, output_dir=tmp_path / "out", period="2026-10", anthropic_api_key="sk-test")
    llm = Llm(s)
    llm.cache_dir = tmp_path / "cache"
    llm.cache_dir.mkdir()
    llm.client = anthropic.Anthropic(api_key="sk-test", max_retries=2,
                                     http_client=httpx.Client(transport=httpx.MockTransport(wire)))
    return llm


def read(llm: Llm) -> CalloutExtraction:
    return read_callout(llm, "log:7", "phone", "2026-10-14 16:05", "Ana", "Ana sick tonite, wont make it Corlett")


def test_the_sdk_sends_a_well_formed_structured_output_request_and_decodes_the_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "configured-test-model")
    wire = Wire((200, message(json.dumps(ANSWER))))
    got = read(llm_on(tmp_path, wire))

    assert got.absent_worker_name == "Ana Lopez" and got.absence_type == "SICK" and got.days[0].kind == "TODAY"
    req = wire.requests[0]
    assert req.url.path == "/v1/messages"
    assert "anthropic-beta" not in req.headers
    assert "sk-test" in (req.headers.get("x-api-key", "") + req.headers.get("authorization", ""))
    body = wire.body()
    assert "fallbacks" not in body
    assert body["model"] == "configured-test-model"
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": strict_schema(CalloutExtraction)}
    assert body["messages"][0]["content"][0]["text"].endswith("Message: Ana sick tonite, wont make it Corlett")
    assert "thinking" not in body and "budget_tokens" not in json.dumps(body)


def test_a_second_read_of_the_same_message_comes_from_the_cache_with_no_request(tmp_path):
    wire = Wire((200, message(json.dumps(ANSWER))))
    llm = llm_on(tmp_path, wire)
    assert read(llm) == read(llm)
    assert len(wire.requests) == 1


def test_blocks_before_the_text_block_are_skipped(tmp_path):
    other = {"type": "thinking", "thinking": "reading the message", "signature": "sig"}
    wire = Wire((200, message(json.dumps(ANSWER), extra_blocks=[other])))
    assert read(llm_on(tmp_path, wire)).absent_worker_name == "Ana Lopez"


def test_an_overloaded_api_is_retried_by_the_sdk_and_then_answers(tmp_path):
    overloaded = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    wire = Wire((529, overloaded), (200, message(json.dumps(ANSWER))))
    assert read(llm_on(tmp_path, wire)).absence_type == "SICK"
    assert len(wire.requests) == 2


@pytest.mark.parametrize("status,kind", [(400, "invalid_request_error"), (401, "authentication_error"),
                                         (404, "not_found_error"), (529, "overloaded_error")])
def test_an_api_error_holds_the_record_instead_of_crashing(tmp_path, status, kind):
    err = {"type": "error", "error": {"type": kind, "message": "nope"}}
    wire = Wire(*[(status, err)] * 3)
    with pytest.raises(LlmUnavailable, match="model API error"):
        read(llm_on(tmp_path, wire))
    assert not list((tmp_path / "cache").iterdir())


def test_a_network_failure_holds_the_record(tmp_path):
    def down(request):
        raise httpx.ConnectError("connection refused", request=request)
    llm = llm_on(tmp_path, Wire())
    llm.client = anthropic.Anthropic(api_key="sk-test", max_retries=0,
                                     http_client=httpx.Client(transport=httpx.MockTransport(down)))
    with pytest.raises(LlmUnavailable):
        read(llm)


def test_a_truncated_answer_is_retried_and_then_held_never_guessed(tmp_path):
    cut = json.dumps(ANSWER)[:120]
    wire = Wire(*[(200, message(cut, stop="max_tokens"))] * 3)
    with pytest.raises(LlmUnavailable, match="failed validation 3 times"):
        read(llm_on(tmp_path, wire))
    assert len(wire.requests) == 3 and not list((tmp_path / "cache").iterdir())


def test_a_truncated_answer_followed_by_a_full_one_is_used(tmp_path):
    wire = Wire((200, message(json.dumps(ANSWER)[:50], stop="max_tokens")), (200, message(json.dumps(ANSWER))))
    assert read(llm_on(tmp_path, wire)).absent_worker_name == "Ana Lopez"


def test_a_refusal_holds_the_record(tmp_path):
    wire = Wire((200, message(None, stop="refusal")))
    with pytest.raises(LlmUnavailable, match="declined"):
        read(llm_on(tmp_path, wire))


def test_an_answer_with_a_value_outside_the_schema_is_not_accepted(tmp_path):
    bad = dict(ANSWER, absence_type="HANGOVER")
    wire = Wire(*[(200, message(json.dumps(bad)))] * 3)
    with pytest.raises(LlmUnavailable):
        read(llm_on(tmp_path, wire))


@pytest.mark.parametrize("model", [CalloutExtraction, PafExtraction, AmendmentExtraction, AgreementExtraction])
def test_every_schema_uses_only_keywords_structured_outputs_supports(model):
    allowed = {"$defs", "$ref", "additionalProperties", "anyOf", "description", "enum", "items", "properties",
               "required", "type"}
    seen = set()

    def walk(n):
        if isinstance(n, dict):
            seen.update(n)
            for k, v in n.items():
                walk(list(v.values()) if k in ("properties", "$defs") else v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(strict_schema(model))
    assert seen <= allowed, seen - allowed
