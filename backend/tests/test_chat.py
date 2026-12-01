"""The chatbot's guardrails, against a real Postgres (skipped without DATABASE_URL)."""

import json
import os

import psycopg
import pytest

from app.chat import Citation, run_sql, verify_citations

URL = os.environ.get("DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="needs DATABASE_URL")


@pytest.fixture(scope="module")
def db():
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


def test_invented_citations_are_dropped(db):
    ok, bad = verify_citations(db, [Citation(source="chat_test", ref="R1"), Citation(source="invoice_line", ref="NOPE#9")])
    assert ok == [{"source": "chat_test", "ref": "R1"}]
    assert bad == [{"source": "invoice_line", "ref": "NOPE#9"}]


def test_model_sql_cannot_reach_server_files_or_audit_tables(db):
    out = json.loads(run_sql(db, "SELECT pg_read_file('postgresql.conf') AS f"))
    assert "error" in out and "permission denied" in out["error"]
    out = json.loads(run_sql(db, "SELECT count(*) FROM audit_log"))
    assert "error" in out and "permission denied" in out["error"]
