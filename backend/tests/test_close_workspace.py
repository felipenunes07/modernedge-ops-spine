from datetime import date

import psycopg
import pytest
from fastapi import HTTPException

from app import closeout, definitions
from app.callouts import code_events
from app.store import Store
from tests.test_hunt_findings import emp, event


def test_metric_document_follows_the_supplied_file(tmp_path, monkeypatch):
    monkeypatch.setenv("KPI_DOCS_DIR", str(tmp_path))
    assert not definitions.definitions()["metrics"]["fill_rate"]["official"]
    (tmp_path / "kpi_definitions.md").write_text("**Fill rate**\nDifferent client definition.\n", encoding="utf-8")
    metric = definitions.definitions()["metrics"]["fill_rate"]
    assert metric["official"] and metric["definition"] == "Different client definition."
    assert metric["decision_heading"] in definitions.decision_section(metric["decision_url"].split("/")[-1])


def test_notice_preview_replays_earlier_sick_balance_without_changing_the_decision():
    employee = emp(sick=1)
    first = event(employee, date(2037, 10, 5), ref="earlier")
    second = event(employee, date(2037, 10, 6), ref="later")
    code_events([first, second], (first.date, second.date))
    assert (first.coded.code, second.coded.code) == ("SKP", "SKU")
    assert first.notice_scenarios["on_time"]["code"] == "SKP"
    assert second.notice_scenarios["on_time"]["code"] == "SKU"
    assert second.notice_scenarios["late"]["code"] == "LTN"


def test_follow_up_survives_reload_and_preserves_client_record(scratch_db_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", scratch_db_url)
    Store(scratch_db_url)
    ref = "TEST-FOLLOWUP"
    with psycopg.connect(scratch_db_url) as db:
        run = db.execute("INSERT INTO run(period,summary) VALUES('2037-10','{}') RETURNING id").fetchone()[0]
        db.execute("INSERT INTO coverage(posting_id,building,status,billable,backup_note) "
                   "VALUES(%s,'Test site','FILLED',10.50,'Client <note>')", [ref])
    try:
        item = next(i for i in closeout.month_close()["items"] if i["refs"][0]["ref"] == ref)
        action = closeout.Followup(run_id=run, complete=True, note="Prepared note")
        with pytest.raises(HTTPException) as exc:
            closeout.follow_up(item["key"], action.model_copy(update={"run_id": -1}))
        assert exc.value.status_code == 409
        closeout.follow_up(item["key"], action)
        saved = next(i for i in closeout.month_close()["items"] if i["key"] == item["key"])
        assert saved["state"] == "complete" and saved["note"] == action.note
        assert b"Client &lt;note&gt;" in closeout.coverage_note(ref).body
        assert closeout.coverage_note(ref, download=True).body == b"Client <note>"
        with psycopg.connect(scratch_db_url) as db:
            assert db.execute("SELECT invoice_ref FROM coverage WHERE posting_id=%s", [ref]).fetchone() == (None,)
    finally:
        with psycopg.connect(scratch_db_url) as db:
            db.execute("DELETE FROM coverage WHERE posting_id=%s", [ref])
            db.execute("DELETE FROM close_action WHERE period='2037-10'")
            db.execute("DELETE FROM run WHERE id=%s", [run])
