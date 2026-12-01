"""The chatbot's guardrails, against a real Postgres (skipped without DATABASE_URL)."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import psycopg
import pytest

from app.chat import Citation, run_sql, verify_citations



@pytest.fixture(scope="module")
def db(scratch_db_url):
    URL = scratch_db_url
    from app.store import Store
    Store(URL)
    with psycopg.connect(URL) as c:
        c.execute("INSERT INTO source_record VALUES ('chat_test', 'R1', '{}') ON CONFLICT DO NOTHING")
        c.execute("""INSERT INTO source_record VALUES
                  ('qa_notice','SHIFT-ALPHA','{"reason":"illness","employee_name":"Ana","date":"2037-10-05"}'),
                  ('qa_notice','SHIFT-BETA','{"reason":"childcare","employee_name":"Bea","date":"2037-10-06"}')""")
    yield URL
    with psycopg.connect(URL) as c:
        c.execute("DELETE FROM source_record WHERE source = 'chat_test'")


def test_writes_are_refused_before_reaching_the_database(db):
    for q in ["DELETE FROM source_record", "UPDATE employee SET name = 'x'", "SELECT 1; DROP TABLE kpi",
              "INSERT INTO run (period) VALUES ('x')"]:
        assert "error" in json.loads(run_sql(db, q)), q
    assert json.loads(run_sql(db, "SELECT ref FROM source_record WHERE source = 'chat_test'"))["rows"] == [{"ref": "R1"}]


def test_a_select_that_writes_is_stopped_by_the_read_only_transaction(db):
    out = json.loads(run_sql(db, "WITH d AS (DELETE FROM source_record WHERE source = 'chat_test' RETURNING 1) SELECT * FROM d"))
    assert "read-only" in out["error"]
    assert json.loads(run_sql(db, "SELECT count(*) AS n FROM source_record WHERE source = 'chat_test'"))["rows"] == [{"n": 1}]


def ask_with_model(db, monkeypatch, queries, plan, question="Which reason did the record report?", screen=None):
    from app import chat
    from app.config import Settings
    client = Mock()
    calls = [SimpleNamespace(stop_reason="tool_use", content=[SimpleNamespace(type="tool_use", id=str(n),
             input={"query":query})]) for n, query in enumerate(queries)]
    client.messages.create.side_effect = calls + [SimpleNamespace(stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=json.dumps(plan))])]
    monkeypatch.setattr(chat.anthropic, "Anthropic", lambda **kwargs: client)
    response = chat.ask(Settings(database_url=db, anthropic_api_key="test"), question, screen)
    return response, client.messages.create.call_args.kwargs


def plan(facts, language="en"):
    return {"answerable":bool(facts), "language":language,
            "facts":[{"row":row,"field":field,"value":value} for row,field,value in facts]}


ALPHA = "SELECT source, ref, data->>'reason' AS reason FROM source_record WHERE source='qa_notice' AND ref='SHIFT-ALPHA'"
BETA = "SELECT source, ref, data FROM source_record WHERE source='qa_notice' AND ref='SHIFT-BETA'"


@pytest.mark.parametrize("query,choice,ok", [
    (ALPHA, (1,"reason","illness"), True),
    (ALPHA, (1,"reason","transport disruption"), False),
    (ALPHA, (2,"reason","childcare"), False),
    (ALPHA, (1,"employee_name","Ana"), False),  # exists in storage but was never retrieved
    (ALPHA.replace("data->>'reason'","'transport disruption'"), (1,"reason","transport disruption"), False),
    (ALPHA.replace("source, ref,", "source, 'SHIFT-BETA' AS ref,"), (1,"reason","illness"), False),
    (ALPHA.replace("source, ref, ", ""), (1,"reason","illness"), False),
    (BETA, (1,"data.employee_name","Bea"), True),
    (BETA, (1,"data.date","2037-10-05"), False),
])
def test_chat_uses_the_field_and_record_that_were_read(db, monkeypatch, query, choice, ok):
    response,_ = ask_with_model(db, monkeypatch, [query], plan([choice]))
    assert response["answerable"] is ok
    if ok:
        assert choice[2] in response["answer"]
        assert response["citations"] == [{"source":"qa_notice","ref":"SHIFT-BETA" if query == BETA else "SHIFT-ALPHA"}]
        assert response["verified_values"][0]["refs"] == response["citations"]
    else:
        assert not response["citations"] and choice[2] not in response["answer"]


def test_model_cannot_add_an_unread_citation_or_free_prose(db, monkeypatch):
    draft = {**plan([(1,"reason","illness")]), "answer":"The client agreed to pay.",
             "citations":[{"source":"qa_notice","ref":"SHIFT-BETA"}]}
    response,_ = ask_with_model(db, monkeypatch, [ALPHA], draft)
    assert not response["answerable"] and not response["citations"] and draft["answer"] not in response["answer"]


def test_one_wrong_fact_withholds_the_whole_answer(db, monkeypatch):
    choices = [(1,"reason","illness"),(2,"data.reason","illness")]
    response,_ = ask_with_model(db, monkeypatch, [ALPHA, BETA], plan(choices))
    assert not response["answerable"] and not response["citations"] and "illness" not in response["answer"]


def test_tool_result_numbers_survive_separate_queries(db, monkeypatch):
    choices = [(1,"reason","illness"),(2,"data.reason","childcare")]
    response, sent = ask_with_model(db, monkeypatch, [ALPHA, BETA], plan(choices))
    tool_results = [m["content"][0]["content"] for m in sent["messages"]
                    if m["role"] == "user" and isinstance(m["content"], list)]
    assert [json.loads(result)["rows"][0]["row"] for result in tool_results] == [1,2]
    assert response["answerable"] and [r["ref"] for r in response["citations"]] == ["SHIFT-ALPHA","SHIFT-BETA"]


def test_http_chat_reads_and_links_the_same_record(db, monkeypatch):
    """Exercise the real SDK tool message exchange, API route and evidence drawer with an offline transport."""
    from dataclasses import replace
    import httpx2
    from fastapi.testclient import TestClient
    from app import api, chat

    requests = []
    def model(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            assert "anthropic-beta" not in request.headers and "fallbacks" not in body
            assert body["tools"][0]["name"] == "run_sql"
            assert "facts" in body["output_config"]["format"]["schema"]["required"]
            blocks = [{"type":"tool_use","id":"tool1","name":"run_sql","input":{"query":ALPHA}}]
            stop = "tool_use"
        else:
            result = json.loads(body["messages"][-1]["content"][0]["content"])
            entry, = result["rows"]
            blocks = [{"type":"text","text":json.dumps(plan([(entry["row"],"reason",entry["values"]["reason"])], "pt"))}]
            stop = "end_turn"
        return httpx2.Response(200, json={"id":"msg1","type":"message","role":"assistant","model":"offline",
            "content":blocks,"stop_reason":stop,"stop_sequence":None,"usage":{"input_tokens":1,"output_tokens":1}})

    monkeypatch.setattr(api, "settings", replace(api.settings, database_url=db, anthropic_api_key="local-test-only"))
    with httpx2.Client(transport=httpx2.MockTransport(model)) as transport:
        client = chat.anthropic.Anthropic(api_key="local-test-only", base_url="http://model.test", http_client=transport)
        monkeypatch.setattr(chat.anthropic, "Anthropic", lambda **kwargs: client)
        with TestClient(api.app) as web:
            result = web.post("/api/chat", json={"question":"Qual foi o motivo registrado?"})
            assert result.status_code == 200
            answer = result.json()
            assert len(requests) == 2 and answer["answerable"]
            assert "Motivo" in answer["answer"] and "illness" in answer["answer"]
            record, = web.post("/api/sources/batch", json={"refs":answer["verified_values"][0]["refs"]}).json()
            assert (record["ref"],record["data"]["reason"]) == ("SHIFT-ALPHA","illness")


def test_invented_citations_are_dropped(db):
    ok, bad = verify_citations(db, [Citation(source="chat_test", ref="R1"), Citation(source="invoice_line", ref="NOPE#9")])
    assert ok == [{"source": "chat_test", "ref": "R1"}]
    assert bad == [{"source": "invoice_line", "ref": "NOPE#9"}]


@pytest.mark.parametrize("choice,projection,language,display", [
    ((1,"amount","72500.00"), "amount", "en", None),
    ((1,"amount","72500"), "amount", "pt", None),
    ((1,"amount","setenta e dois mil"), "amount", "pt", None),
    ((1,"amount","72400.00"), "amount", "en", "$72,400.00"),
    ((1,"amount","72400.00"), "amount", "pt", "US$ 72.400,00"),
    ((1,"amount","72500.00"), "amount + 100 AS amount", "en", None),
    ((2,"amount","72400.00"), "amount", "en", None),
    ((1,"total_amount","72408.65"), "sum", "en", "$72,408.65"),
    ((1,"total_amount","72409.65"), "sum", "en", None),
])
def test_model_money_is_bound_to_the_queried_records(db, monkeypatch, choice, projection, language, display):
    refs = [{"source": "invoice_line", "ref": ref} for ref in ("QA/INV-72#1", "QA/INV-73#1")]
    with psycopg.connect(db) as conn:
        for ref, amount in zip(refs, ("72400.00", "8.65")):
            conn.execute("INSERT INTO source_record VALUES ('invoice_line', %s, '{}') ON CONFLICT DO NOTHING", [ref["ref"]])
            conn.execute("INSERT INTO invoice_line(ref,entity,amount) VALUES (%s,'QA',%s) ON CONFLICT DO NOTHING", [ref["ref"], amount])
    if projection == "sum":
        query = """SELECT sum(amount) AS total_amount, json_agg(json_build_object('source','invoice_line','ref',ref)) AS refs
                   FROM invoice_line WHERE entity='QA'"""
    else:
        query = f"SELECT 'invoice_line' AS source, ref, {projection} FROM invoice_line WHERE entity='QA' ORDER BY ref"
    res,_ = ask_with_model(db, monkeypatch, [query], plan([choice], language), "Quanto foi faturado?")
    assert res["answerable"] is bool(display)
    if display:
        assert display in res["answer"]
        links = res["verified_values"]
        assert len(links) == 1 and links[0]["refs"] == (refs if projection == "sum" else refs[:1])
    else:
        assert not res["citations"]


def test_question_keeps_its_screen_scope_and_still_requires_verified_records(db, monkeypatch):
    from app import chat
    from app.config import Settings

    screen=chat.ScreenContext(page="Coverage billing",period="2037-10",scope={"billing":{"building":"Test site","status":"unbilled"}})
    client=Mock()
    draft=plan([(1,"building","Unverified view value")])
    client.messages.create.return_value=SimpleNamespace(stop_reason="end_turn",content=[SimpleNamespace(type="text",text=json.dumps(draft))])
    monkeypatch.setattr(chat.anthropic,"Anthropic",lambda **kwargs:client)
    result=chat.ask(Settings(database_url=db,anthropic_api_key="test"),"O que explica este saldo?",screen)
    sent=client.messages.create.call_args.kwargs
    assert json.loads(sent["messages"][0]["content"])=={"question":"O que explica este saldo?","current_view":screen.model_dump()}
    assert not result["answerable"] and not result["citations"]


def test_model_sql_cannot_reach_server_files_or_audit_tables(db):
    out = json.loads(run_sql(db, "SELECT pg_read_file('postgresql.conf') AS f"))
    assert "error" in out and "permission denied" in out["error"]
    out = json.loads(run_sql(db, "SELECT count(*) FROM audit_log"))
    assert "error" in out and "permission denied" in out["error"]
