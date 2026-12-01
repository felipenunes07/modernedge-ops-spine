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


@pytest.mark.parametrize("refs,answerable,expected", [
    ([], True, False), (["R1", "missing"], True, False), ([], False, False), (["R1"], True, True),
])
def test_chat_only_displays_verified_drafts(db, monkeypatch, refs, answerable, expected):
    from app import chat
    from app.config import Settings

    query = SimpleNamespace(type="tool_use", id="read", input={"query": "SELECT ref FROM source_record LIMIT 1"})
    draft = "Model draft under test"
    answer = json.dumps({"answerable": answerable, "answer": draft,
                         "citations": [{"source": "chat_test", "ref": ref} for ref in refs]})
    client = Mock()
    client.beta.messages.create.side_effect = [
        SimpleNamespace(stop_reason="tool_use", content=[query]),
        SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=answer)]),
    ]
    monkeypatch.setattr(chat.anthropic, "Anthropic", lambda **kwargs: client)
    response = chat.ask(Settings(database_url=db, anthropic_api_key="test"), "Show the record")
    assert response["answerable"] is expected
    assert (draft in response["answer"]) is expected


def test_invented_citations_are_dropped(db):
    ok, bad = verify_citations(db, [Citation(source="chat_test", ref="R1"), Citation(source="invoice_line", ref="NOPE#9")])
    assert ok == [{"source": "chat_test", "ref": "R1"}]
    assert bad == [{"source": "invoice_line", "ref": "NOPE#9"}]


@pytest.mark.parametrize("draft,projection,expected", [
    ("QA/INV-72#1 totals $72,500.", "amount", False),
    ("O valor faturado foi 72500.", "amount", False),
    ("O valor foi setenta e dois mil e quinhentos dólares.", "amount", False),
    ("QA/INV-72#1 totals $72,400.", "amount", True),
    ("QA/INV-72#1 totals US$ 72.400,00.", "amount", True),
    ("QA/INV-72#1 totals $72,500.", "amount + 100 AS amount", False),
    ("QA/INV-73#1 totals $72,400.", "amount", False),
    ("The total is $72,408.65.", "sum", True),
    ("The total is $72,409.65.", "sum", False),
])
def test_model_money_is_bound_to_the_queried_records(db, monkeypatch, draft, projection, expected):
    from app import chat
    from app.config import Settings

    refs = [{"source": "invoice_line", "ref": ref} for ref in ("QA/INV-72#1", "QA/INV-73#1")]
    with psycopg.connect(db) as conn:
        for ref, amount in zip(refs, ("72400.00", "8.65")):
            conn.execute("INSERT INTO source_record VALUES ('invoice_line', %s, '{}') ON CONFLICT DO NOTHING", [ref["ref"]])
            conn.execute("INSERT INTO invoice_line(ref,entity,amount) VALUES (%s,'QA',%s) ON CONFLICT DO NOTHING", [ref["ref"], amount])
    if projection == "sum":
        query = """SELECT sum(amount) AS total_amount, json_agg(json_build_object('source','invoice_line','ref',ref)) AS refs
                   FROM invoice_line WHERE entity='QA'"""
    else:
        query = f"SELECT 'invoice_line' AS source, ref, {projection} FROM invoice_line WHERE entity='QA'"
    model = Mock()
    model.beta.messages.create.side_effect = [
        SimpleNamespace(stop_reason="tool_use", content=[SimpleNamespace(type="tool_use", id="invoice", input={"query":query})]),
        SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(
            {"answerable":True, "answer":draft, "citations":refs}))])]
    monkeypatch.setattr(chat.anthropic, "Anthropic", lambda **kwargs: model)
    res = chat.ask(Settings(database_url=db, anthropic_api_key="test"), "Quanto foi faturado?")
    assert res["answerable"] is expected
    if expected:
        links = res["verified_values"]
        assert len(links) == 1 and links[0]["refs"] == (refs if projection == "sum" else refs[:1])
    else:
        assert draft not in res["answer"] and not res["citations"]


def test_question_keeps_its_screen_scope_and_still_requires_verified_records(db, monkeypatch):
    from app import chat
    from app.config import Settings

    screen=chat.ScreenContext(page="Coverage billing",period="2037-10",scope={"billing":{"building":"Test site","status":"unbilled"}})
    client=Mock()
    draft={"answerable":True,"answer":"Unverified view value","citations":[]}
    client.beta.messages.create.return_value=SimpleNamespace(stop_reason="end_turn",content=[SimpleNamespace(type="text",text=json.dumps(draft))])
    monkeypatch.setattr(chat.anthropic,"Anthropic",lambda **kwargs:client)
    result=chat.ask(Settings(database_url=db,anthropic_api_key="test"),"O que explica este saldo?",screen)
    sent=client.beta.messages.create.call_args.kwargs
    assert json.loads(sent["messages"][0]["content"])=={"question":"O que explica este saldo?","current_view":screen.model_dump()}
    assert not result["answerable"] and not result["citations"]


def test_model_sql_cannot_reach_server_files_or_audit_tables(db):
    out = json.loads(run_sql(db, "SELECT pg_read_file('postgresql.conf') AS f"))
    assert "error" in out and "permission denied" in out["error"]
    out = json.loads(run_sql(db, "SELECT count(*) FROM audit_log"))
    assert "error" in out and "permission denied" in out["error"]
